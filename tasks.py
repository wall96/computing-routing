"""M3 任务生成器:4类业务到达、高峰包络和端点模式。

endpoint_mode:
  terminal  源/目的均为地面随机终端坐标;每片按卫星覆盖接入(上星计算后下行到目的终端)。
            目的在源周围 dst_max_km[biz] 大圆距离内均匀抽取(未配置则全球均匀)。
  satellite 源和目的均为卫星;LL/HR取当前快照较近卫星,HC/MC可取全局卫星。
  ground    源和目的为固定 ACCESS 地面站(旧模式)。
"""
from __future__ import annotations
from heapq import heappop, heappush
import math
import random
from typing import List, Dict, Tuple
import numpy as np
from models import Task, BizType, NodeType, Snapshot
from topology import R_EARTH_M


def _rate_mbps(rng, cfg) -> float:
    if "rate_mbps" in cfg:
        lo, hi = cfg["rate_mbps"]; return rng.uniform(lo, hi)
    if "rate_kbps" in cfg:
        lo, hi = cfg["rate_kbps"]; return rng.uniform(lo, hi) / 1000.0
    raise ValueError("缺少 rate_mbps / rate_kbps")


def _pick_distinct(rng, pool, k, excludes):
    cand = [x for x in pool if x not in excludes]
    if k >= len(cand):
        return list(cand)
    return rng.sample(cand, k)


def _haversine_km(a, b) -> float:
    (la1, lo1), (la2, lo2) = a, b
    r = 6371.0
    p1, p2 = math.radians(la1), math.radians(la2)
    dp = math.radians(la2 - la1); dl = math.radians(lo2 - lo1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def _offset_point(lat, lon, dist_km, bearing_rad) -> Tuple[float, float]:
    """从 (lat, lon) 沿 bearing 走大圆距离 dist_km 后的坐标。"""
    d = dist_km / 6371.0
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(bearing_rad))
    l2 = l1 + math.atan2(math.sin(bearing_rad) * math.sin(d) * math.cos(p1),
                         math.cos(d) - math.sin(p1) * math.sin(p2))
    lon2 = (math.degrees(l2) + 180.0) % 360.0 - 180.0
    return math.degrees(p2), lon2


class TaskGenerator:
    def __init__(self, traffic_cfg: dict, access_nodes, slot_sec: float, seed: int = 42,
                 end_time_sec: float = None):
        """access_nodes仅供兼容ground端点模式，格式为List[(id,lat,lon)]。"""
        self.cfg = traffic_cfg
        self.endpoint_mode = str(traffic_cfg.get("endpoint_mode", "satellite")).lower()
        self.access = [a[0] for a in access_nodes]
        self.coord = {a[0]: (a[1], a[2]) for a in access_nodes}
        self.slot = slot_sec
        self.rng = random.Random(seed)
        self.end_time_sec = end_time_sec
        self.duration_adjustments = []
        self._counter = 0
        self.peak = traffic_cfg.get("peak_profile", [])
        # 预计算每个 access 的“由近到远”邻居列表(不含自己)
        self.nearest: Dict[str, List[str]] = {}
        for a in self.access:
            others = [x for x in self.access if x != a]
            others.sort(key=lambda x: _haversine_km(self.coord[a], self.coord[x]))
            self.nearest[a] = others
        self._snapshot_t = None
        self._sat_nearest_cache: Dict[str, List[str]] = {}

    def _endpoint_pool(self, snapshot: Snapshot = None, biz: str = None) -> List[str]:
        if self.endpoint_mode not in ("satellite", "ground", "terminal"):
            raise ValueError(f"未知 endpoint_mode: {self.endpoint_mode}")
        if self.endpoint_mode == "satellite":
            if snapshot is None:
                return []
            allowed = set(self.cfg.get("endpoint_types_by_biz", {}).get(
                biz, ["LEO", "GEO"]))
            return [nid for nid, node in snapshot.nodes.items()
                    if node.type.value in allowed]
        return list(self.access)

    def _nearest_satellites(self, snapshot: Snapshot, src: str,
                            endpoints: List[str]) -> List[str]:
        """按当前静态快照的最短传播时延排列可达卫星。"""
        if self._snapshot_t != snapshot.t:
            self._snapshot_t = snapshot.t
            self._sat_nearest_cache.clear()
        if src in self._sat_nearest_cache:
            return self._sat_nearest_cache[src]
        dist = {src: 0.0}
        heap = [(0.0, src)]
        adj = snapshot.adj()
        while heap:
            d, u = heappop(heap)
            if d != dist.get(u):
                continue
            for v in adj.get(u, []):
                link = snapshot.get_link(u, v)
                if link is None or not link.alive:
                    continue
                nd = d + link.delay_ms
                if nd < dist.get(v, float("inf")):
                    dist[v] = nd
                    heappush(heap, (nd, v))
        ordered = sorted((x for x in endpoints if x != src and x in dist),
                         key=lambda x: (dist[x], x))
        self._sat_nearest_cache[src] = ordered
        return ordered

    # ---------- terminal 模式:地面随机终端 ----------
    def _lat_band(self):
        tcfg = self.cfg.get("terminal", {})
        lo, hi = tcfg.get("lat_range_deg", [-60.0, 60.0])
        return float(lo), float(hi)

    def _random_ground_point(self) -> Tuple[float, float]:
        """经纬度框内按球面面积均匀取点。"""
        tcfg = self.cfg.get("terminal", {})
        lat_lo, lat_hi = self._lat_band()
        lon_lo, lon_hi = tcfg.get("lon_range_deg", [-180.0, 180.0])
        s = self.rng.uniform(math.sin(math.radians(lat_lo)), math.sin(math.radians(lat_hi)))
        return math.degrees(math.asin(s)), self.rng.uniform(float(lon_lo), float(lon_hi))

    def _random_point_near(self, src: Tuple[float, float], max_km: float) -> Tuple[float, float]:
        """以 src 为中心、半径 max_km 的球冠内按面积均匀取点,并落在纬度带内。"""
        lat_lo, lat_hi = self._lat_band()
        cos_max = math.cos(min(math.pi, max_km / 6371.0))
        for _ in range(50):
            ang = math.acos(self.rng.uniform(cos_max, 1.0))
            p = _offset_point(src[0], src[1], ang * 6371.0, self.rng.uniform(0, 2 * math.pi))
            if lat_lo <= p[0] <= lat_hi:
                return p
        return src   # 极端情况(源贴着纬度带边界):退化为与源同址

    def _cluster_ecef(self, center: Tuple[float, float], radius_km: float, k: int) -> np.ndarray:
        """在以 center 为圆心、半径 radius_km 的球冠内向量化均匀采样 k 个终端的 ECEF 坐标 (k, 3)。"""
        if not hasattr(self, "_cluster_rng"):
            self._cluster_rng = np.random.default_rng(self.cfg.get("cluster_seed", 3042))
        rng = self._cluster_rng
        lat_lo, lat_hi = self._lat_band()
        p1, l1 = math.radians(center[0]), math.radians(center[1])
        cos_max = math.cos(min(math.pi, radius_km / 6371.0))
        sin_p1, cos_p1 = math.sin(p1), math.cos(p1)
        n = int(k * 1.15) + 32
        ang = np.arccos(rng.uniform(cos_max, 1.0, size=n))
        brg = rng.uniform(0.0, 2.0 * math.pi, size=n)
        sin_d, cos_d = np.sin(ang), np.cos(ang)
        p2 = np.arcsin(np.clip(sin_p1 * cos_d + cos_p1 * sin_d * np.cos(brg), -1.0, 1.0))
        lat2 = np.degrees(p2)
        ok = (lat2 >= lat_lo) & (lat2 <= lat_hi)
        idx = np.nonzero(ok)[0]
        if len(idx) >= k:
            idx = idx[:k]
            p2 = p2[idx]
            l2 = l1 + np.arctan2(np.sin(brg[idx]) * sin_d[idx] * cos_p1,
                                 cos_d[idx] - sin_p1 * np.sin(p2))
        else:
            p2_ok = p2[idx]
            l2_ok = l1 + np.arctan2(np.sin(brg[idx]) * sin_d[idx] * cos_p1,
                                    cos_d[idx] - sin_p1 * np.sin(p2_ok))
            pad = k - len(idx)
            p2 = np.concatenate([p2_ok, np.full(pad, p1)])
            l2 = np.concatenate([l2_ok, np.full(pad, l1)])
        cp = np.cos(p2)
        return np.stack([R_EARTH_M * cp * np.cos(l2), R_EARTH_M * cp * np.sin(l2),
                         R_EARTH_M * np.sin(p2)], axis=1)

    def _terminal_endpoints(self, biz: str, bc: dict):
        src = self._random_ground_point()
        tcfg = self.cfg.get("terminal", {})
        k_cfg = bc.get("k_dst", 3) if biz == "MC" else 1
        max_km = tcfg.get("dst_max_km", {}).get(biz)
        # 大规模成簇 MC: k_dst 为 [lo, hi] 区间时(如 [1000, 2000]),生成全量 N 个终端的 ECEF 矩阵,
        # 运行时由 network.attach_mc_clusters 按当前快照覆盖聚合到若干接入卫星
        if biz == "MC" and isinstance(k_cfg, (list, tuple)):
            k = self.rng.randint(int(k_cfg[0]), int(k_cfg[1]))
            radius_km = float(tcfg.get("mc_cluster_radius_km", 300.0))
            dirs = bc.get("mc_directions", ["one_to_many", "many_to_one"])
            direction = self.rng.choice(dirs) if isinstance(dirs, (list, tuple)) else str(dirs)
            center = (self._random_point_near(src, float(max_km)) if max_km
                      else self._random_ground_point())
            ecef = self._cluster_ecef(center, radius_km, k)
            if direction == "many_to_one":
                # N 源 → 1 目的: center 为源簇中心, src 作为唯一目的坐标
                return center, [src], {"mc_direction": direction, "mc_terminal_count": k,
                                       "mc_cluster_center": center, "mc_cluster_ecef": ecef}
            return src, [center], {"mc_direction": direction, "mc_terminal_count": k,
                                   "mc_cluster_center": center, "mc_cluster_ecef": ecef}
        k = int(k_cfg)
        cluster_km = tcfg.get("mc_cluster_radius_km") if k > 1 else None
        if cluster_km:
            # 多目的成簇:先取簇中心,再在簇半径内撒 k 个目的终端
            center = (self._random_point_near(src, float(max_km)) if max_km
                      else self._random_ground_point())
            dsts = [self._random_point_near(center, float(cluster_km)) for _ in range(k)]
        else:
            dsts = [self._random_point_near(src, float(max_km)) if max_km
                    else self._random_ground_point() for _ in range(k)]
        return src, dsts, None

    def _packet_bits(self, bc: dict) -> float:
        """包模型的业务包大小 D(bit);未配置 packet_bits 时为 0(流式模型)。独立随机流。"""
        rng_cfg = bc.get("packet_bits")
        if not rng_cfg:
            return 0.0
        if not hasattr(self, "_pkt_rng"):
            self._pkt_rng = random.Random(self.cfg.get("packet_seed", 2042))
        lo, hi = rng_cfg
        return self._pkt_rng.uniform(float(lo), float(hi))

    def _new_id(self, biz):
        self._counter += 1
        return f"T-{biz}-{self._counter:06d}"

    def _peak_mult(self, slot_idx: int) -> float:
        for seg in self.peak:
            if seg["from"] <= slot_idx < seg["to"]:
                return float(seg["mult"])
        return 1.0

    def _poisson(self, lam):
        if lam <= 0:
            return 0
        L = pow(2.718281828, -lam); k = 0; p = 1.0
        while p > L:
            k += 1; p *= self.rng.random()
        return k - 1

    def gen_for_slot(self, t_now: float, slot_idx: int,
                     snapshot: Snapshot = None) -> List[Task]:
        out: List[Task] = []
        rates = self.cfg.get("arrival_rate_per_slot", {})
        fixed = self.cfg.get("fixed_arrivals_per_slot", {})
        overrides = self.cfg.get("fixed_arrival_overrides", {})
        slot_override = overrides.get(slot_idx, overrides.get(str(slot_idx), {}))
        qos: Dict[str, dict] = self.cfg["qos"]
        mult = self._peak_mult(slot_idx)
        for biz_str, lam in rates.items():
            if biz_str in fixed:
                n = int(slot_override.get(biz_str, fixed[biz_str]))
            else:
                n = self._poisson(lam * mult)
            bc = qos[biz_str]
            terminal = self.endpoint_mode == "terminal"
            endpoints = [] if terminal else self._endpoint_pool(snapshot, biz_str)
            for _ in range(n):
                src_coord = dst_coords = mc_meta = None
                if terminal:
                    # 先抽坐标;终端 ID 依赖 task_id,在下方生成
                    src_coord, dst_coords, mc_meta = self._terminal_endpoints(biz_str, bc)
                else:
                    if len(endpoints) < 2:
                        continue
                    src = self.rng.choice(endpoints)
                    dst_knn = bc.get("dst_knn")
                    if self.endpoint_mode == "satellite" and dst_knn:
                        pool = self._nearest_satellites(snapshot, src, endpoints)[:int(dst_knn)]
                    elif self.endpoint_mode == "ground" and dst_knn:
                        pool = self.nearest[src][:int(dst_knn)]
                    else:
                        pool = [x for x in endpoints if x != src]
                    if biz_str == "MC":
                        k_cfg = bc.get("k_dst", 3)
                        k_val = (self.rng.randint(int(k_cfg[0]), int(k_cfg[1]))
                                 if isinstance(k_cfg, (list, tuple)) else int(k_cfg))
                        dst_set = _pick_distinct(self.rng, pool, k_val, [])
                        if not dst_set:
                            continue
                    else:
                        if not pool:
                            continue
                        dst_set = [self.rng.choice(pool)]
                rate = _rate_mbps(self.rng, bc)
                dur = self.rng.uniform(*bc["duration_s"])
                # 时间片模型只在边界做一次联合路由。任务统一在片首进入，避免
                # “记录为片内到达、实际却在片首提前占资源”的时间口径错误。
                at_slot_start = self.cfg.get("arrival_at_slot_start", True)
                random_all = self.cfg.get("random_arrivals_all_businesses", False)
                independent_time = self.cfg.get("independent_time_rng", False)
                if independent_time:
                    # Keep endpoints/rates paired when duration/arrival settings change.
                    if not hasattr(self, "_time_rng"):
                        self._time_rng = random.Random(self.cfg.get("time_seed", 1042))
                    dur = self._time_rng.uniform(*bc["duration_s"])
                    intra_slot_offset = self._time_rng.uniform(0, self.slot)
                else:
                    intra_slot_offset = self.rng.uniform(0, self.slot) if random_all or bc["mode"] == "burst" else 0.0
                # 即使启用片首到达也保留一次随机采样，使其他任务属性和旧实验
                # 使用完全相同的随机数序列，便于严格对照。
                arrival = t_now if at_slot_start else t_now + intra_slot_offset
                sampled_duration = dur
                if self.end_time_sec is not None:
                    dur = min(dur, max(0.0, self.end_time_sec - arrival))
                    if dur <= 0:
                        continue
                task_id = self._new_id(biz_str)
                if terminal:
                    src = f"UT-{task_id}-S"
                    dst_set = [f"UT-{task_id}-D{i}" for i in range(len(dst_coords))]
                omega_base = float(bc.get("cycles_per_bit_base", bc.get("cycles_per_bit", 0.0)))
                omega_per_dst = float(bc.get("cycles_per_bit_per_dst", 0.0))
                n_multi = mc_meta["mc_terminal_count"] if mc_meta else len(dst_set)
                omega_eff = omega_base + n_multi * omega_per_dst
                data_bits = rate * 1e6 * dur
                rho = max(1e-3, min(1.0, float(bc.get("compression_rho", 1.0))))
                tk_kwargs = dict(mc_meta) if mc_meta else {}
                out.append(Task(
                    id=task_id, src=src, dst_set=dst_set,
                    biz=BizType(biz_str), priority=int(bc["priority"]), mode=bc["mode"],
                    rate_mbps=rate, delay_budget_ms=float(bc["delay_ms"]),
                    loss_budget=float(bc["loss"]), cycles_per_bit=omega_base,
                    Lref_bits=float(bc["Lref_bits"]), arrival_t=arrival, duration_s=dur,
                    compression_rho=rho,
                    processing_logic=str(bc.get("processing_logic", "")),
                    cycles_per_bit_per_dst=omega_per_dst,
                    fixed_processing_ms=float(bc.get("fixed_processing_ms", 0.0)),
                    fixed_processing_ms_per_dst=float(bc.get("fixed_processing_ms_per_dst", 0.0)),
                    cycles_total=data_bits * omega_eff, data_volume_bits=data_bits,
                    compute_rate=rate * 1e6 * omega_eff,   # equivalent op/s
                    src_coord=src_coord, dst_coords=dst_coords,
                    packet_bits=self._packet_bits(bc),
                    **tk_kwargs,
                ))
                self.duration_adjustments.append(dict(task_id=task_id,biz=biz_str,
                    arrival_t=arrival,sampled_duration_s=sampled_duration,
                    sampled_t_end=arrival+sampled_duration,duration_s=dur,t_end=arrival+dur,
                    duration_clipped=int(dur<sampled_duration),hard_end_sec=self.end_time_sec))
        out.sort(key=lambda x: (x.priority, x.arrival_t))
        return out
