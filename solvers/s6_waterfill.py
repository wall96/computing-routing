"""S6 星上拆分卸载的闭式/贪心解(三种策略)。

终端无算力不能拆:整包上行到接入卫星 A,A 上拆分(开销 ∝ 包大小),子包经星间链路送到
多个算力节点并行计算,再各自下行到目的终端汇合。

为使子包相互独立,A 的每条出星间链路只保留一个候选(子包不共用星间链路);
解出后精确核算(含共用下行),最后与该策略下的最优单节点比较,拆分更好才拆。

  latency  等完成时间注水:t_k = d_k + a_k·x_k,所有被用子包同时到达 τ,
           x_k = clip((τ − d_k)/a_k, 0, cap_k),Σx_k = 1。
  energy   能耗对比例线性(Σ x_k·e_var_k),最优解是"按单位能耗从低到高逐个填满",
           每个候选最多填到 min(资源上限, 时延预算允许的比例)。
  balance  对利用率注水:让各节点加上本任务后的利用率 util_k + du_k·x_k 相等(min max),
           每个候选同样受资源和时延预算限制。
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional

from models import Snapshot, Task, Allocation
from solvers.base import Solver, INF
from solvers.split_common import (Cand, build_groups, try_build, best_single, better,
                                  split_settings, check_strategy, delay_cap)


def waterfill(cands):
    """返回 (τ, shares);总容量不足 1 时返回 (INF, None)。

    cands 需有属性 d(起始水位)、a(每单位比例抬高的水位)、cap(最大比例)。
    """
    if sum(c.cap for c in cands) < 1.0 - 1e-9:
        return INF, None

    def total(tau):
        return sum(min(c.cap, max(0.0, (tau - c.d) / c.a)) for c in cands)

    bps = sorted({c.d for c in cands} | {c.d + c.a * c.cap for c in cands})
    lo = bps[0]
    for hi in bps[1:]:
        s_hi = total(hi)
        if s_hi >= 1.0 - 1e-12:
            s_lo = total(lo)
            tau = lo + (1.0 - s_lo) * (hi - lo) / (s_hi - s_lo) if s_hi > s_lo else hi
            break
        lo = hi
    else:
        return INF, None
    return tau, [min(c.cap, max(0.0, (tau - c.d) / c.a)) for c in cands]


@dataclass
class _Level:
    """注水用的"水位"视图:balance 下 d=当前利用率,a=整个任务带来的利用率增量。"""
    d: float
    a: float
    cap: float


def greedy_fill(caps: List[float]) -> Optional[List[float]]:
    """按给定顺序逐个填满到各自上限,直到总和为 1;不够返回 None。"""
    shares, left = [], 1.0
    for cap in caps:
        x = min(cap, left)
        shares.append(x)
        left -= x
        if left <= 1e-12:
            return shares + [0.0] * (len(caps) - len(shares))
    return None


class S6WaterFill(Solver):
    name = "S6"

    def solve(self, snapshot: Snapshot, task: Task, strategy: str) -> Optional[Allocation]:
        check_strategy(strategy, self.name)
        max_splits, coef, min_gain, max_access = split_settings(self.acfg)
        groups = build_groups(snapshot, task, self.enforce_energy, coef, max_access)
        if not groups:
            return None
        best = best_single(snapshot, task, groups, strategy, self.name, self.enforce_energy)
        if max_splits == 1:
            return best
        for cands in groups.values():
            if strategy == "latency":
                if best is not None and cands[0].d >= best.max_delay_ms:
                    continue                  # 拆分点的固定时延已不比不拆分更快
                alloc = self._latency(snapshot, task, cands, max_splits, coef)
            else:
                alloc = self._linear(snapshot, task, cands, strategy, max_splits, coef)
            if better(snapshot, alloc, best, strategy, min_gain):
                best = alloc
        return best

    @staticmethod
    def _pool(cands: List[Cand], max_splits: int, key=None) -> List[Cand]:
        """每条出星间链路、每个节点只保留一个候选(按 key 排序后取先到者)。"""
        order = cands if key is None else sorted(cands, key=key)
        seen, nodes, pool = set(), set(), []
        for c in order:
            if c.branch not in seen and c.node.id not in nodes:
                seen.add(c.branch); nodes.add(c.node.id); pool.append(c)
        return pool[:max_splits] if max_splits else pool

    def _latency(self, snapshot, task, cands, max_splits, coef):
        active = self._pool(cands, max_splits)
        while len(active) > 1:
            tau, shares = waterfill(active)
            if shares is None:
                return None
            used = [(c, x) for c, x in zip(active, shares) if x > 1e-6]
            if len(used) < 2:
                return None                   # 注水只用 1 个 = 拆分无收益
            alloc = try_build(snapshot, task, [c for c, _ in used], [x for _, x in used],
                              "latency", self.name, self.enforce_energy, coef)
            if alloc is not None:
                return alloc
            far = max(used, key=lambda cx: cx[0].d)[0]
            active = [c for c in active if c is not far]
        return None

    def _linear(self, snapshot, task, cands, strategy, max_splits, coef):
        """energy / balance:时延作约束,每个候选的比例上限 = min(资源, 时延预算)。"""
        budget = task.delay_budget_ms
        key = (lambda c: (c.e_var, c.d, c.node.id)) if strategy == "energy" else \
              (lambda c: (c.util, c.d, c.node.id))
        pool = [c for c in self._pool(cands, max_splits, key) if delay_cap(c, budget) > 1e-9]
        while len(pool) > 1:
            caps = [min(c.cap, delay_cap(c, budget)) for c in pool]
            if strategy == "energy":
                shares = greedy_fill(caps)
            else:
                _, shares = waterfill([_Level(c.util, c.du, cap) for c, cap in zip(pool, caps)])
            if shares is None:
                return None
            used = [(c, x) for c, x in zip(pool, shares) if x > 1e-6]
            if len(used) < 2:
                return None                   # 一个节点就装得下:不拆
            alloc = try_build(snapshot, task, [c for c, _ in used], [x for _, x in used],
                              strategy, self.name, self.enforce_energy, coef)
            if alloc is not None:
                return alloc
            # 共用下行等使精确时延超预算:去掉最慢的子包重解
            far = max(used, key=lambda cx: cx[0].d + cx[0].a * cx[1])[0]
            pool = [c for c in pool if c is not far]
        return None
