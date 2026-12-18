"""数据结构:Node / Link / Task / Allocation / Snapshot。

对应《项目总体设计文档.md》§8 问题形式化 与 §12 参数。
单位约定:
  - 节点算力 capacity_*  以等效 op/s 存储(= 等效 TFLOPS × 1e12)
  - 任务 compute_rate    以等效 op/s 存储（字段名保留 cycle 仅为兼容旧CSV）
  - 能耗 eta             J/op;链路 beta J/bit
  - 功率 power_*         W
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple, Dict


class NodeType(str, Enum):
    LEO = "LEO"
    GEO = "GEO"
    EDGE = "EDGE"
    DC = "DC"
    ACCESS = "ACCESS"
    TERMINAL = "TERMINAL"   # 地面随机终端:仅作业务源/目的,不计算、不转发


class LinkType(str, Enum):
    ISL_LEO_LEO = "ISL_LEO_LEO"
    ISL_LEO_GEO = "ISL_LEO_GEO"
    SGL_LEO = "SGL_LEO"
    SGL_GEO = "SGL_GEO"
    TER = "TER"


class BizType(str, Enum):
    LL = "LL"   # 低时延
    HR = "HR"   # 高可靠
    HC = "HC"   # 大容量
    MC = "MC"   # 多连接


@dataclass
class Node:
    id: str
    type: NodeType
    capacity_total: float        # cycle/s
    capacity_remain: float       # equivalent op/s
    eta: float                   # η_v (J/op)
    power_budget_W: float        # P_v^max
    power_remain_W: float        # 剩余功率预算
    cpu_freq: float = 0.0        # f_v (Hz)，仅记录
    cap_coef: float = 0.0        # κ_v，仅记录
    # 几何
    lat: Optional[float] = None
    lon: Optional[float] = None
    # 轨道参数(卫星)
    orbit_a_km: Optional[float] = None
    orbit_inc_rad: Optional[float] = None
    orbit_raan_rad: Optional[float] = None
    orbit_M0_rad: Optional[float] = None
    orbit_n_rad_s: Optional[float] = None
    shell: Optional[str] = None
    plane_idx: Optional[int] = None
    sat_in_plane_idx: Optional[int] = None

    def reset_resources(self):
        self.capacity_remain = self.capacity_total
        self.power_remain_W = self.power_budget_W


@dataclass
class Link:
    u: str
    v: str
    type: LinkType
    bw_total_mbps: float
    bw_remain_mbps: float
    delay_ms: float
    loss: float
    jitter_ms: float
    beta: float                  # J/bit(时变时按当片速率计算)
    alive: bool = True

    def reset_bw(self):
        self.bw_remain_mbps = self.bw_total_mbps


@dataclass
class Task:
    id: str
    src: str
    dst_set: List[str]           # 目的节点(MC 多个)
    biz: BizType
    priority: int
    mode: str                    # 'burst' | 'persist'
    rate_mbps: float             # r0 原始输入速率
    delay_budget_ms: float
    loss_budget: float
    cycles_per_bit: float        # 基础 ω (等效 operation/bit，旧字段名保持兼容)
    Lref_bits: float             # 处理块/帧大小(bit)
    arrival_t: float
    duration_s: float
    compression_rho: float = 1.0
    processing_logic: str = ""
    cycles_per_bit_per_dst: float = 0.0
    fixed_processing_ms: float = 0.0
    fixed_processing_ms_per_dst: float = 0.0
    # 衍生
    cycles_total: float = 0.0    # c_τ = D0·ω
    data_volume_bits: float = 0.0  # D0
    compute_rate: float = 0.0    # equivalent op/s = r0_bps·ω
    # terminal 端点模式:源/目的终端地理坐标 (lat, lon),每片据此重算卫星覆盖
    src_coord: Optional[Tuple[float, float]] = None
    dst_coords: Optional[List[Tuple[float, float]]] = None
    # 包模型(方案B):一个业务数据包大小 D(bit)。>0 时时延 = 传播 + 传输(D/速率) + 计算(∝D);
    # 0 表示旧的流式模型(只算传播 + 单块 Lref 计算)
    packet_bits: float = 0.0
    # 大规模成簇 MC 业务(如 1 源→1000~2000 目的,或 1000~2000 源→1 目的):
    #   mc_direction: ""(常规) | "one_to_many"(1→N) | "many_to_one"(N→1)
    #   mc_terminal_count: 多端侧真实终端数量 N (1000~2000)
    #   mc_cluster_center: 多端侧簇中心 (lat, lon),半径由配置给定
    #   mc_cluster_ecef:   多端侧全部 N 个终端的 ECEF 坐标矩阵 (N, 3),用于按片真实覆盖聚合到若干覆盖卫星
    #   mc_group_weights:  本片聚合后每个逻辑接入点(dst_set 或源侧)承载的真实终端数 {node_id: count}
    mc_direction: str = ""
    mc_terminal_count: int = 0
    mc_cluster_center: Optional[Tuple[float, float]] = None
    mc_cluster_ecef: Optional[object] = field(default=None, repr=False, compare=False)
    mc_group_weights: Dict[str, int] = field(default_factory=dict)

    @property
    def rate_bps(self) -> float:
        return self.rate_mbps * 1e6

    @property
    def effective_cycles_per_bit(self) -> float:
        """实际每bit计算量；MC等业务可为每个目的地(或成簇多端数量)增加处理。"""
        n_multi = self.mc_terminal_count if self.mc_terminal_count > 0 else len(self.dst_set)
        return self.cycles_per_bit + n_multi * self.cycles_per_bit_per_dst

    @property
    def fixed_processing_total_ms(self) -> float:
        n_multi = self.mc_terminal_count if self.mc_terminal_count > 0 else len(self.dst_set)
        return self.fixed_processing_ms + n_multi * self.fixed_processing_ms_per_dst

    @property
    def t_end(self) -> float:
        return self.arrival_t + self.duration_s


@dataclass
class SubAlloc:
    """拆分后的一个子包:比例 share 的数据走 path_pre 到 node 计算,再经 path_post 到各目的。"""
    node: str
    share: float
    path_pre: List[str]
    path_post: List[List[str]]
    compute_rate_used: float = 0.0
    power_used_W: float = 0.0
    compute_latency_ms: float = 0.0
    finish_ms: float = 0.0                # 该子包到达最远目的的时刻(相对发出)


@dataclass
class Allocation:
    task: Task
    compute_node: str                     # v*(拆分时为份额最大的节点)
    path_pre: List[str]                   # src → v*  (载 D0)
    path_post: List[List[str]]            # v* → 各 dst (载 D0ρ)
    bw_per_link: Dict[Tuple[str, str], float]
    compute_node_type: str = ""            # LEO/GEO/EDGE/DC
    compute_latency_ms: float = 0.0       # t_compute(v*)
    delivered_data_bits: float = 0.0      # D0·ρ
    energy_compute_J: float = 0.0
    energy_tx_J: float = 0.0
    compute_rate_used: float = 0.0        # cycle/s 占用
    power_used_W: float = 0.0             # W 占用
    # 元数据
    accepted: bool = True
    strategy: str = ""
    solver: str = ""
    reject_reason: Optional[str] = None
    t_alloc: float = 0.0
    max_delay_ms: float = 0.0             # 实际端到端时延(含 t_compute)
    max_loss: float = 0.0                 # 实际累乘丢包
    allocation_id: str = ""                # 本次分配唯一 ID（迁移后生成新 ID）
    splits: List[SubAlloc] = field(default_factory=list)   # 空 = 不拆分(单节点)
    _preempted: bool = False

    @property
    def paths(self) -> List[List[str]]:
        if self.splits:
            return [p for s in self.splits for p in [s.path_pre] + s.path_post]
        return [self.path_pre] + self.path_post

    def node_loads(self) -> Dict[str, Tuple[float, float]]:
        """各算力节点占用 {node: (算力 op/s, 功率 W)}。"""
        if not self.splits:
            return {self.compute_node: (self.compute_rate_used, self.power_used_W)}
        out: Dict[str, Tuple[float, float]] = {}
        for s in self.splits:
            c, p = out.get(s.node, (0.0, 0.0))
            out[s.node] = (c + s.compute_rate_used, p + s.power_used_W)
        return out

    @property
    def energy_total_J(self) -> float:
        return self.energy_compute_J + self.energy_tx_J


@dataclass
class Snapshot:
    """30 s 时间片内的网络视图。"""
    t: float
    nodes: Dict[str, Node]
    links: Dict[Tuple[str, str], Link]
    compute_eligible: set = field(default_factory=set)   # 本场景可作算力节点的 type 集合(字符串)
    endpoint_only: set = field(default_factory=set)      # 只能作路径首/尾、不能中转的节点ID(终端)
    coverage: Dict[str, List[str]] = field(default_factory=dict)  # 终端ID → 当前可见卫星ID
    _adj: Optional[Dict[str, List[str]]] = None
    _relay_adj: Optional[Dict[str, List[str]]] = None

    def can_relay(self, node_id: str, source: str) -> bool:
        """node_id 能否继续向外扩展:终端只允许作为本段路径的起点。"""
        return node_id == source or node_id not in self.endpoint_only

    def link_key(self, u: str, v: str) -> Tuple[str, str]:
        return (u, v) if u < v else (v, u)

    def get_link(self, u: str, v: str) -> Optional[Link]:
        return self.links.get(self.link_key(u, v))

    def adj(self) -> Dict[str, List[str]]:
        if self._adj is None:
            a: Dict[str, List[str]] = {nid: [] for nid in self.nodes}
            for (u, v) in self.links:
                a.setdefault(u, []).append(v)
                a.setdefault(v, []).append(u)
            self._adj = a
        return self._adj

    def relay_adj(self) -> Dict[str, List[str]]:
        """只含非终端(可中转/可计算)邻居的邻接表;终端条目保留其覆盖卫星。"""
        if self._relay_adj is None:
            ep = self.endpoint_only
            self._relay_adj = {
                u: [v for v in vs if v not in ep]
                for u, vs in self.adj().items()
            }
        return self._relay_adj
