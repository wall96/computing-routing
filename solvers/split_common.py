"""拆分卸载(S6/S7)共用:按接入卫星分组的候选算力节点 + 线性完成时间系数。

拆分只能在星上:终端无算力,整包先上行到接入卫星 A,A 收齐后拆分,各子包再经星间链路
送往不同算力节点计算,最后各自下行到目的终端汇合。对一颗接入卫星 A,经候选 k 的子包
(比例 x)到达时间近似为
    t_k(x) = d_k + a_k · x
  d_k = 上行传播 + 整包上行传输 + 拆分开销 + 星间传播 + 固定处理 + max_j 后段传播   (与 x 无关)
  a_k = 整包星间传输 + 整包计算 + max_j 整包后段传输                               (与 x 成正比)
传输按直通转发取路径瓶颈速率:比特 / min_e 速率_e。

三种策略(同一套候选、拆分规则和精确校验,只是"每份分多少"的标准不同):
  latency  min 最晚子包到达时间
  energy   min 总能耗 = 上行能耗(拆分无关) + Σ x_k · e_var_k,  s.t. 每份到达 ≤ 时延预算
  balance  min 加上本任务后各算力节点利用率的最大值 max_k (util_k + du_k · x_k),  s.t. 同上
energy/balance 下时延是约束:d_k + a_k · x_k ≤ 预算 → x_k ≤ (预算 − d_k) / a_k。
"""
from __future__ import annotations
from dataclasses import dataclass
from heapq import heappush, heappop
from typing import Dict, List, Optional, Tuple

from models import Node, NodeType, Snapshot, Task
from energy import compute_ms_per_share, compute_power_W, compute_energy_J, path_tx_energy_J
from solvers import base
from solvers.base import INF


@dataclass
class Cand:
    node: Node
    pre: List[str]            # 完整前段路径:源 → (接入卫星 →) 算力节点
    posts: List[List[str]]
    access: str               # 接入卫星(拆分点)
    head: float               # 拆分点之前的时间 ms:上行传播 + 整包上行传输 + 拆分开销
    prop_isl: float           # 接入卫星 → 算力节点 传播 ms
    prop_posts: List[float]
    fixed: float              # 固定处理时延 ms
    comp: float               # 整包计算时延(比例部分) ms
    tx_isl: float             # 整包星间传输 ms
    tx_posts: List[float]
    node_cap: float           # 算力/功率允许的最大比例
    bw_cap: float             # 带宽允许的最大比例(单独使用该路径时)
    branch: str               # 拆分后的第一跳(接入卫星本身计算时为 access)
    # energy / balance 策略用
    e_up: float = 0.0         # 上行整包传输能耗 J(同一拆分点下各候选相同,与拆分无关)
    e_var: float = 0.0        # 比例部分能耗 J/单位比例:计算 + 星间 + 后段传输
    util: float = 0.0         # 算力节点当前利用率
    du: float = 0.0           # 整个任务放在该节点时增加的利用率

    @property
    def isl(self) -> List[str]:
        return self.pre[self.pre.index(self.access):]

    @property
    def d(self) -> float:
        return self.head + self.prop_isl + self.fixed + max(self.prop_posts, default=0.0)

    @property
    def a(self) -> float:
        return self.tx_isl + self.comp + max(self.tx_posts, default=0.0)

    @property
    def cap(self) -> float:
        return min(1.0, self.node_cap, self.bw_cap)


def _edges(path):
    return [base._ekey(u, v) for u, v in zip(path[:-1], path[1:])]


def tx_dijkstra(snapshot: Snapshot, source: str, task: Task, bits: float, budget: float = None):
    """边权 = 传播时延 + bits/物理速率 的单源最短路(终端不中转,超预算剪枝)。"""
    budget = task.delay_budget_ms if budget is None else budget
    dist: Dict[str, float] = {source: 0.0}
    prev: Dict[str, str] = {}
    adj = snapshot.adj()
    pq = [(0.0, source)]
    while pq:
        d, u = heappop(pq)
        if d > dist.get(u, INF):
            continue
        if not snapshot.can_relay(u, source):
            continue
        for v in adj.get(u, []):
            lk = snapshot.get_link(u, v)
            if lk is None or not lk.alive or lk.bw_remain_mbps <= 1e-6:
                continue
            nd = d + lk.delay_ms + (bits / (lk.bw_total_mbps * 1e6) * 1000.0 if bits > 0 else 0.0)
            if nd > budget or nd >= dist.get(v, INF):
                continue
            dist[v] = nd; prev[v] = u
            heappush(pq, (nd, v))
    return dist, prev


def _bottleneck_tx_ms(snapshot: Snapshot, path: List[str], bits: float) -> float:
    if bits <= 0 or len(path) < 2:
        return 0.0
    rate = min(snapshot.get_link(u, v).bw_total_mbps for u, v in zip(path[:-1], path[1:]))
    return bits / (rate * 1e6) * 1000.0


def _eligible(snapshot: Snapshot, n: Node) -> bool:
    return (n.type.value in snapshot.compute_eligible
            and n.type not in (NodeType.ACCESS, NodeType.TERMINAL) and n.capacity_remain > 0)


def build_groups(snapshot: Snapshot, task: Task, enforce_energy: bool = True,
                 split_coef: float = 0.0, max_access: int = 3,
                 per_access: int = 40) -> Dict[str, List[Cand]]:
    """{接入卫星: 候选列表(按 d 升序)}。

    源为终端:取上行最快的 max_access 颗覆盖卫星作为拆分点;源为卫星:源自身即拆分点。
    每个拆分点保留综合距离最小的 per_access 个算力节点。
    """
    if task.src not in snapshot.nodes:
        return {}
    D, rho = task.packet_bits, task.compression_rho
    post = {dst: tx_dijkstra(snapshot, dst, task, D * rho) for dst in set(task.dst_set)}
    ok_dst = lambda nid: all(nid in post[d][0] for d in task.dst_set)
    over = base.split_overhead_ms(task, split_coef)

    if task.src in snapshot.endpoint_only:
        ups = []
        for a in snapshot.adj().get(task.src, []):
            lk = snapshot.get_link(task.src, a)
            if lk is None or not lk.alive or lk.bw_remain_mbps <= 1e-6:
                continue
            ups.append((lk.delay_ms + _bottleneck_tx_ms(snapshot, [task.src, a], D), a))
        ups.sort()
        accesses = [(a, t) for t, a in ups[:max_access]]
    else:
        accesses = [(task.src, 0.0)]

    groups: Dict[str, List[Cand]] = {}
    for a, up_ms in accesses:
        head = up_ms + over
        dist, prev = tx_dijkstra(snapshot, a, task, D, budget=task.delay_budget_ms - head)
        prefix = [task.src] if a != task.src else []
        reach = [n for n in snapshot.nodes.values()
                 if _eligible(snapshot, n) and n.id in dist and ok_dst(n.id)]
        reach.sort(key=lambda n: (dist[n.id] + max(post[d][0][n.id] for d in task.dst_set), n.id))
        out = []
        for n in reach[:per_access]:
            isl = base.reconstruct(prev, a, n.id)
            c = _make_cand(snapshot, task, n, prefix + isl, a, head, post, enforce_energy)
            if c is not None:
                out.append(c)
        out.sort(key=lambda c: (c.d, c.a, c.node.id))
        if out:
            groups[a] = out
    return groups


def _make_cand(snapshot, task, n, pre, access, head, post, enforce_energy) -> Optional[Cand]:
    D, rho = task.packet_bits, task.compression_rho
    posts = [base.reconstruct(post[d][1], d, n.id) for d in task.dst_set]
    if any(p is None for p in posts):
        return None
    posts = [list(reversed(p)) for p in posts]
    isl = pre[pre.index(access):]
    node_cap = n.capacity_remain / task.compute_rate if task.compute_rate > 0 else 1.0
    power = compute_power_W(n, task)
    if enforce_energy and power > 0:
        node_cap = min(node_cap, n.power_remain_W / power)
    bw_cap = INF
    for (u, v), need in base.compute_bw_per_link(task, isl, posts).items():
        if need > 0:
            bw_cap = min(bw_cap, snapshot.get_link(u, v).bw_remain_mbps / need)
    D0 = task.data_volume_bits
    up = pre[:pre.index(access) + 1]
    e_var = (compute_energy_J(n, task.cycles_total) + path_tx_energy_J(snapshot, isl, D0)
             + sum(path_tx_energy_J(snapshot, p, D0 * rho) for p in posts))
    c = Cand(node=n, pre=pre, posts=posts, access=access, head=head,
             prop_isl=base.path_delay(snapshot, isl),
             prop_posts=[base.path_delay(snapshot, p) for p in posts],
             fixed=task.fixed_processing_total_ms, comp=compute_ms_per_share(n, task),
             tx_isl=_bottleneck_tx_ms(snapshot, isl, D),
             tx_posts=[_bottleneck_tx_ms(snapshot, p, D * rho) for p in posts],
             node_cap=node_cap, bw_cap=bw_cap,
             branch=isl[1] if len(isl) > 1 else access,
             e_up=path_tx_energy_J(snapshot, up, D0), e_var=e_var,
             util=max(0.0, 1.0 - n.capacity_remain / n.capacity_total),
             du=task.compute_rate / n.capacity_total)
    if c.d < task.delay_budget_ms and c.cap > 1e-9:
        return c
    return None


def try_build(snapshot, task, cands: List[Cand], shares, strategy, solver_name, enforce_energy,
              split_coef: float = 0.0):
    parts = [(c.node, x, c.pre, c.posts) for c, x in zip(cands, shares) if x > 1e-6]
    total = sum(p[1] for p in parts)
    if total <= 0:
        return None
    parts = [(n, x / total, pre, posts) for n, x, pre, posts in parts]
    return base.build_split_allocation(snapshot, task, parts, strategy, solver_name,
                                       enforce_energy, split_coef)


def delay_cap(c: Cand, budget: float) -> float:
    """时延预算允许该候选分到的最大比例:d + a·x ≤ 预算。"""
    if c.d >= budget:
        return 0.0
    return INF if c.a <= 0 else (budget - c.d) / c.a


def objective(snapshot: Snapshot, alloc, strategy: str) -> float:
    """按策略的精确目标值(越小越好),用于比较拆分与不拆分。"""
    if strategy == "latency":
        return alloc.max_delay_ms
    if strategy == "energy":
        return alloc.energy_total_J
    # balance:加上本任务后,本任务用到的算力节点中利用率的最大值
    worst = 0.0
    for nid, (rate, _) in alloc.node_loads().items():
        n = snapshot.nodes[nid]
        worst = max(worst, (n.capacity_total - n.capacity_remain + rate) / n.capacity_total)
    return worst


def better(snapshot, a, b, strategy: str = "latency", min_gain_ms: float = 0.0) -> bool:
    """a(拆分)是否比 b(不拆分)更好。latency 下要好出 min_gain_ms 以上。"""
    if a is None:
        return False
    if b is None:
        return True
    if strategy == "latency":
        return a.max_delay_ms < b.max_delay_ms - min_gain_ms
    oa, ob = objective(snapshot, a, strategy), objective(snapshot, b, strategy)
    return oa < ob * (1 - 1e-9) - 1e-12


def best_single(snapshot, task, groups: Dict[str, List[Cand]], strategy, solver_name,
                enforce_energy, tries: int = 30):
    """不拆分的最优单节点:直通转发。

    latency:按精确单路径时延升序;energy:按总能耗升序;balance:按放入后的利用率升序。
    energy/balance 先剔除超出时延预算的候选。逐个精确校验,返回第一个可行的。
    """
    seen, ranked = set(), []
    for cands in groups.values():
        for c in cands:
            if c.cap < 1.0 - 1e-9:
                continue
            if strategy == "latency":
                if c.node.id in seen:
                    continue
                seen.add(c.node.id)
            delay = base.evaluate_splits(snapshot, task, [(c.node, 1.0, c.pre, c.posts)])[0]
            if strategy == "latency":
                key = (delay, c.node.id)
            elif delay > task.delay_budget_ms:
                continue
            elif strategy == "energy":
                key = (c.e_up + c.e_var, delay, c.node.id)
            else:
                key = (c.util + c.du, delay, c.node.id)
            ranked.append((key, c))
    ranked.sort(key=lambda r: r[0])
    for _, c in ranked[:tries]:
        alloc = try_build(snapshot, task, [c], [1.0], strategy, solver_name, enforce_energy)
        if alloc is not None:
            return alloc
    return None


def split_settings(acfg: dict):
    s = acfg.get("split", {})
    return (int(s.get("max_splits", 0)), float(s.get("overhead_s_per_Tbit", 0.01)),
            float(s.get("min_gain_ms", 0.0)), int(s.get("max_access", 3)))


STRATEGIES = ("latency", "energy", "balance")


def check_strategy(strategy: str, name: str):
    if strategy not in STRATEGIES:
        raise ValueError(f"{name} 支持的策略为 {STRATEGIES},收到 {strategy}")
