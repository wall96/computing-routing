"""S7 线性规划求解星上拆分卸载(三种策略,同一组约束,只换目标)。

与 S6 相比显式建模同一任务子包共用链路:共用链路上各子包的比特累加后按该链路速率串行发送
(与 evaluate_splits 同口径),因此允许多个子包共用星间链路。对每个拆分点(接入卫星)A:

  公共约束  Σx = 1,0 ≤ x_k ≤ 算力/功率上限
            u_k  ≥ Σ_i x_i·bits_i(e)/rate_e      ∀ e ∈ 星间段_k        (A → 算力节点)
            w_kj ≥ Σ_i x_i·bits_i(e)/rate_e      ∀ e ∈ 后段_kj
            Σ_i x_i·带宽需求_i(e) ≤ 剩余带宽_e
  latency   min τ,        s.t. head + 星间传播_k + 固定 + 后段传播_kj + comp_k·x_k + u_k + w_kj ≤ τ
  energy    min Σ x_k·e_var_k,  s.t. 同上一行但右端为时延预算
  balance   min τ,        s.t. 同上一行(右端为时延预算),且 util_k + du_k·x_k ≤ τ

一个候选即使 x_k=0 也会带上它自己的时延约束,所以按"分段"逐步加入候选:
latency 按 d 升序、balance 按 util 升序,τ ≤ 下一个候选的门槛时停止;energy 按 e_var 升序,
得到第一个可行解即停止(更贵的候选加入不会降低能耗)。
LP 常有多个等价最优解,解出后逐个去掉份额最小的子包重解,目标不变差就接受。
LP 不建模丢包,由精确校验兜底。最后与该策略下的最优单节点比较,拆分更好才拆。
"""
from __future__ import annotations
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import linprog

from models import Snapshot, Task, Allocation
from solvers.base import Solver, INF
from solvers.split_common import (Cand, build_groups, try_build, best_single, better,
                                  split_settings, check_strategy, _edges)


def solve_prefix_lp(snapshot: Snapshot, task: Task, cands: List[Cand], mode: str = "latency"):
    """对同一拆分点下的给定候选集解 LP,返回 (目标值, shares);不可行返回 (INF, None)。

    latency/balance 的目标值为 τ;energy 为 Σ x_k·e_var_k(不含与拆分无关的上行能耗)。
    """
    m, J = len(cands), len(task.dst_set)
    D, rho, r0 = task.packet_bits, task.compression_rho, task.rate_mbps
    itau = m
    iu = lambda k: m + 1 + k
    iw = lambda k, j: 2 * m + 1 + k * J + j
    nvar = 2 * m + 1 + m * J

    isl_e = [set(_edges(c.isl)) for c in cands]
    post_e = [[set(_edges(p)) for p in c.posts] for c in cands]
    # 按边排序遍历:LP 常有多个等价最优解,约束顺序固定才能保证结果与哈希种子无关
    t_coef: Dict[Tuple[str, str], np.ndarray] = {}
    for k in range(m):
        for e in sorted(isl_e[k]):
            t_coef.setdefault(e, np.zeros(m))[k] += D
        for es in post_e[k]:
            for e in sorted(es):
                t_coef.setdefault(e, np.zeros(m))[k] += D * rho
    for e, coef in t_coef.items():
        coef *= 1000.0 / (snapshot.get_link(*e).bw_total_mbps * 1e6)
    bw_coef: Dict[Tuple[str, str], np.ndarray] = {}
    for k, c in enumerate(cands):
        for e in _edges(c.pre):
            bw_coef.setdefault(e, np.zeros(m))[k] += r0
        for p in c.posts:
            for e in _edges(p):
                bw_coef.setdefault(e, np.zeros(m))[k] += r0 * rho

    rows, rhs = [], []

    def add(entries, b):
        row = np.zeros(nvar)
        for i, v in entries:
            row[i] += v
        rows.append(row); rhs.append(b)

    for e, coef in t_coef.items():
        load = [(i, coef[i]) for i in range(m) if coef[i]]
        for k in range(m):
            if e in isl_e[k]:
                add(load + [(iu(k), -1.0)], 0.0)
            for j in range(J):
                if e in post_e[k][j]:
                    add(load + [(iw(k, j), -1.0)], 0.0)
    for k, c in enumerate(cands):
        fixed = c.head + c.prop_isl + c.fixed
        for j in range(J):
            terms = [(k, c.comp), (iu(k), 1.0), (iw(k, j), 1.0)]
            if mode == "latency":
                add(terms + [(itau, -1.0)], -(fixed + c.prop_posts[j]))
            else:
                add(terms, task.delay_budget_ms - fixed - c.prop_posts[j])
        if mode == "balance":
            add([(k, c.du), (itau, -1.0)], -c.util)
    for e, coef in bw_coef.items():
        add([(i, coef[i]) for i in range(m) if coef[i]], snapshot.get_link(*e).bw_remain_mbps)

    A_eq = np.zeros((1, nvar)); A_eq[0, :m] = 1.0
    cost = np.zeros(nvar)
    if mode == "energy":
        cost[:m] = [c.e_var for c in cands]
    else:
        cost[itau] = 1.0
    bounds = [(0.0, min(1.0, c.node_cap)) for c in cands] + [(0.0, None)] * (nvar - m)
    if mode == "energy":
        bounds[itau] = (0.0, 0.0)
    res = linprog(cost, A_ub=np.array(rows), b_ub=np.array(rhs), A_eq=A_eq, b_eq=[1.0],
                  bounds=bounds, method="highs")
    if res.status != 0:
        return INF, None
    val = float(res.fun) if mode == "energy" else float(res.x[itau])
    return val, [float(v) for v in res.x[:m]]


def compact(snapshot: Snapshot, task: Task, cands: List[Cand], shares, obj: float,
            mode: str = "latency"):
    """逐个去掉份额最小的子包重解,目标不变差(容差内)就接受,得到子包数尽量少的等价解。"""
    rel, absol = (1e-4, 1e-3) if mode == "latency" else (1e-6, 1e-9)
    keep = [(c, x) for c, x in zip(cands, shares) if x > 1e-6]
    while len(keep) > 1:
        drop = min(range(len(keep)), key=lambda i: keep[i][1])
        trial = [c for i, (c, _) in enumerate(keep) if i != drop]
        if sum(min(1.0, c.node_cap) for c in trial) < 1.0 - 1e-9:
            break
        o2, s2 = solve_prefix_lp(snapshot, task, trial, mode)
        if s2 is None or o2 > obj * (1 + rel) + absol:
            break
        keep = [(c, x) for c, x in zip(trial, s2) if x > 1e-6]
    return [c for c, _ in keep], [x for _, x in keep]


class S7SplitLP(Solver):
    name = "S7"

    def solve(self, snapshot: Snapshot, task: Task, strategy: str) -> Optional[Allocation]:
        check_strategy(strategy, self.name)
        max_splits, coef, min_gain, max_access = split_settings(self.acfg)
        groups = build_groups(snapshot, task, self.enforce_energy, coef, max_access)
        if not groups:
            return None
        best = best_single(snapshot, task, groups, strategy, self.name, self.enforce_energy)
        if max_splits == 1:
            return best
        scfg = self.acfg.get("split", {})
        per_branch = int(scfg.get("lp_per_uplink", 2))
        limit = int(scfg.get("lp_max_candidates", 12))
        order = {"latency": lambda c: (c.d, c.a, c.node.id),
                 "energy": lambda c: (c.e_var, c.d, c.node.id),
                 "balance": lambda c: (c.util, c.d, c.node.id)}[strategy]
        for cands in groups.values():
            if strategy == "latency" and best is not None and cands[0].d >= best.max_delay_ms:
                continue
            pool = self._pool(sorted(cands, key=order), per_branch, limit,
                              task.delay_budget_ms if strategy != "latency" else None)
            solved = self._segments(snapshot, task, pool, strategy)
            for val, m, shares in sorted(solved, key=lambda s: (s[0], s[1])):
                if strategy == "latency" and best is not None and val >= best.max_delay_ms:
                    break
                sub, sh = compact(snapshot, task, pool[:m], shares, val, strategy)
                if len(sub) < 2 or (max_splits and len(sub) > max_splits):
                    continue
                alloc = try_build(snapshot, task, sub, sh, strategy, self.name,
                                  self.enforce_energy, coef)
                if alloc is not None:
                    if better(snapshot, alloc, best, strategy, min_gain):
                        best = alloc
                    break
        return best

    @staticmethod
    def _pool(cands, per_branch, limit, budget=None) -> List[Cand]:
        count: Dict[str, int] = {}
        nodes, pool = set(), []
        for c in cands:
            if budget is not None and c.d >= budget:
                continue                      # 固定时延已超预算,分不到数据
            if count.get(c.branch, 0) < per_branch and c.node.id not in nodes:
                count[c.branch] = count.get(c.branch, 0) + 1
                nodes.add(c.node.id); pool.append(c)
            if len(pool) >= limit:
                break
        return pool

    @staticmethod
    def _segments(snapshot, task, pool, strategy):
        """逐段加入候选解 LP,返回 [(目标值, m, shares)]。"""
        solved = []
        for m in range(2, len(pool) + 1):
            prefix = pool[:m]
            if sum(min(1.0, c.node_cap) for c in prefix) < 1.0 - 1e-9:
                continue
            val, shares = solve_prefix_lp(snapshot, task, prefix, strategy)
            if shares is None:
                continue
            solved.append((val, m, shares))
            if strategy == "energy":
                break                         # 再加更贵的候选不会降低能耗
            if m < len(pool):
                nxt = pool[m].d if strategy == "latency" else pool[m].util
                if val <= nxt:
                    break                     # 下一个候选的门槛已不低于当前最优,不可能改善
        return solved
