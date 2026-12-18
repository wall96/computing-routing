"""三种策略(时延最小 / 能耗最小 / 负载均衡)HC 实验结果曲线。

读取 run_hc_split.py 的输出目录,画:
  fig1  单独求解:时延 / 能耗 / 最忙节点利用率 的累积分布(各策略下自己的目标)
  fig2  完整仿真:随时间变化的在服务任务数、平均时延、平均能耗、最忙卫星利用率
  fig3  负载均衡策略完整仿真:最忙卫星利用率与全部卫星利用率标准差随时间变化
  fig4  三策略横向对比柱状图:平均时延、平均能耗、最忙卫星利用率峰值
  fig5  时延-能耗取舍散点:三策略 × 四算法
用法: python experiments/plot_three_strategies.py --out results/three_strategy_figures
"""
from __future__ import annotations
import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker  # noqa: E402
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from simulator import Simulator   # noqa: E402

plt.rcParams["font.sans-serif"] = ["Hiragino Sans GB", "PingFang HK", "Arial Unicode MS", "Heiti TC"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.dpi"] = 150

ALGS = ["S0_BFS", "单节点最优", "S6注水", "S7分段LP"]
ALG_NAME = {"S0_BFS": "S0 BFS", "单节点最优": "最优单节点", "S6注水": "S6", "S7分段LP": "S7"}
COLOR = {"S0_BFS": "#8c8c8c", "单节点最优": "#1f77b4", "S6注水": "#2ca02c", "S7分段LP": "#d62728"}
STYLE = {"S0_BFS": ":", "单节点最优": "--", "S6注水": "-", "S7分段LP": "-"}
STRATS = [("latency", "时延最小"), ("energy", "能耗最小"), ("balance", "负载均衡")]


def read(path):
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def cdf(ax, xs, lab):
    xs = np.sort(np.asarray(xs, dtype=float))
    ax.plot(xs, np.arange(1, len(xs) + 1) / len(xs), STYLE[lab], color=COLOR[lab],
            lw=1.8, label=ALG_NAME[lab])


def per_slot(rows, cap):
    """按时间片聚合:在服务任务数、平均时延、平均能耗、最忙卫星利用率、全部卫星利用率标准差。"""
    by_t = defaultdict(list)
    for r in rows:
        by_t[float(r["t_alloc"])].append(r)
    leo = [n for n in cap]
    out = []
    for t in sorted(by_t):
        rs = by_t[t]
        load = defaultdict(float)
        for r in rs:
            sp = json.loads(r["splits_json"]) if r.get("splits_json") else []
            rate = float(r["compute_rate_used"])
            if sp:
                for s in sp:
                    load[s["node"]] += rate * s["share"]
            else:
                load[r["compute_node"]] += rate
        util = [load.get(n, 0.0) / cap[n] for n in leo]
        out.append(dict(t=t / 60.0, active=len(rs),
                        delay=statistics.mean(float(r["max_delay_ms"]) for r in rs),
                        energy=statistics.mean(float(r["energy_total_J"]) for r in rs) / 1e3,
                        umax=100 * max(util), ustd=100 * statistics.pstdev(util)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--latency", default=str(ROOT / "results" / "hc_split_latency_newbeta"))
    ap.add_argument("--energy", default=str(ROOT / "results" / "hc_split_energy"))
    ap.add_argument("--balance", default=str(ROOT / "results" / "hc_split_balance"))
    ap.add_argument("--out", default=str(ROOT / "results" / "three_strategy_figures"))
    ap.add_argument("--name", default="HC", help="标题中的业务名,如 HC 或 四类业务")
    args = ap.parse_args()
    dirs = {"latency": Path(args.latency), "energy": Path(args.energy), "balance": Path(args.balance)}
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)

    cfg = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))
    sim = Simulator(cfg, scenario=1)
    cap = {n.id: n.capacity_total for n in sim.all_nodes if n.type.value == "LEO" and n.shell == "L1"}

    iso = {s: read(dirs[s] / "isolated_tasks.csv") for s, _ in STRATS}
    simrows = {s: {a: read(dirs[s] / "sim" / a / "routing_allocations.csv") for a in ALGS} for s, _ in STRATS}
    slots = {s: {a: per_slot(simrows[s][a], cap) for a in ALGS} for s, _ in STRATS}
    tag = f"{len(iso['latency'])} 个{args.name}任务"
    budgets = sorted({float(r["budget_ms"]) for r in iso["latency"]})

    # ---------- fig1 单独求解 CDF ----------
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))
    spec = [("latency", "total_ms", "端到端时延 (ms)", "时延最小策略"),
            ("energy", "energy_kJ", "每任务能耗 (kJ)", "能耗最小策略"),
            ("balance", "max_util_%", "本任务用到的最忙节点利用率 (%)", "负载均衡策略")]
    for ax, (s, col, xl, title) in zip(axes, spec):
        for a in ALGS:
            xs = [float(r[f"{a}|{col}"]) for r in iso[s] if r.get(f"{a}|{col}", "") != ""]
            cdf(ax, xs, a)
            lo, hi = min(xs), max(xs)
        if lo > 0 and hi / lo > 1e3:          # 混合业务:小业务与 HC 相差几个数量级,用对数轴
            ax.set_xscale("log"); xl += "，对数坐标"
            ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
        ax.set_xlabel(xl); ax.set_ylabel("累积比例"); ax.set_title(title)
        ax.grid(alpha=.3); ax.legend(fontsize=9)
    for i, bud in enumerate(budgets):
        axes[0].axvline(bud, color="k", lw=.8, ls="--")
        axes[0].text(bud, .9 - .1 * i, f"预算 {bud:.0f} ms ", ha="right", fontsize=8)
    fig.suptitle(f"图1  每个任务单独求解：各策略目标的累积分布（{tag}）")
    fig.tight_layout(); fig.savefig(out / "fig1_单独求解_累积分布.png"); plt.close(fig)

    # ---------- fig2 完整仿真随时间变化 ----------
    fig, axes = plt.subplots(4, 1, figsize=(11, 12), sharex=True)
    for a in ALGS:
        d = slots["latency"][a]
        axes[0].plot([x["t"] for x in d], [x["active"] for x in d], color=COLOR[a], lw=1.2)
    axes[0].set_ylabel("在服务任务数"); axes[0].set_title("在服务任务数（三种策略相同）")
    axes[0].axvspan(9, 21, color="orange", alpha=.12); axes[0].text(15, 5, "到达高峰", ha="center", fontsize=9)
    rows = [("latency", "delay", "平均时延 (ms)", "时延最小策略：平均时延"),
            ("energy", "energy", "平均能耗 (kJ/任务)", "能耗最小策略：平均能耗"),
            ("balance", "umax", "最忙卫星利用率 (%)", "负载均衡策略：最忙卫星利用率")]
    for ax, (s, k, yl, title) in zip(axes[1:], rows):
        for a in ALGS:
            d = slots[s][a]
            ax.plot([x["t"] for x in d], [x[k] for x in d], STYLE[a], color=COLOR[a], lw=1.6, label=ALG_NAME[a])
        ax.set_ylabel(yl); ax.set_title(title); ax.grid(alpha=.3); ax.legend(fontsize=9, ncol=4)
    axes[-1].set_xlabel("仿真时间 (min)")
    for ax in axes:
        ax.grid(alpha=.3)
    fig.suptitle("图2  完整仿真：各策略目标随时间变化（每 30 s 一个时间片）", y=.995)
    fig.tight_layout(); fig.savefig(out / "fig2_完整仿真_随时间变化.png"); plt.close(fig)

    # ---------- fig3 负载均衡:最忙卫星与离散程度 ----------
    fig, axes = plt.subplots(1, 2, figsize=(14, 4.2))
    for a in ALGS:
        d = slots["balance"][a]
        axes[0].plot([x["t"] for x in d], [x["umax"] for x in d], STYLE[a], color=COLOR[a], lw=1.6, label=ALG_NAME[a])
        axes[1].plot([x["t"] for x in d], [x["ustd"] for x in d], STYLE[a], color=COLOR[a], lw=1.6, label=ALG_NAME[a])
    axes[0].set_ylabel("最忙卫星利用率 (%)"); axes[0].set_title("最忙卫星利用率")
    axes[1].set_ylabel("全部 500 颗卫星利用率的标准差 (%)"); axes[1].set_title("负载离散程度（越小越均衡）")
    for ax in axes:
        ax.set_xlabel("仿真时间 (min)"); ax.grid(alpha=.3); ax.legend(fontsize=9)
    fig.suptitle("图3  负载均衡策略：完整仿真中的卫星负载")
    fig.tight_layout(); fig.savefig(out / "fig3_负载均衡_卫星负载.png"); plt.close(fig)

    # ---------- fig4 三策略横向对比 ----------
    summ = {s: {r["variant"]: r for r in read(dirs[s] / "sim_summary.csv")} for s, _ in STRATS}
    metrics = [("init_delay_mean_ms", "平均时延 (ms)"), ("init_energy_mean_kJ", "平均能耗 (kJ/任务)"),
               ("peak_sat_util_%", "最忙卫星利用率峰值 (%)")]
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.4))
    x = np.arange(len(STRATS)); w = .2
    for ax, (m, yl) in zip(axes, metrics):
        for i, a in enumerate(ALGS):
            vals = [float(summ[s][a][m]) for s, _ in STRATS]
            bars = ax.bar(x + (i - 1.5) * w, vals, w, color=COLOR[a], label=ALG_NAME[a])
            for b, v in zip(bars, vals):
                ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.0f}" if v >= 100 else f"{v:.1f}",
                        ha="center", va="bottom", fontsize=7)
        ax.set_xticks(x); ax.set_xticklabels([n for _, n in STRATS]); ax.set_ylabel(yl)
        ax.grid(axis="y", alpha=.3); ax.margins(y=.12)
    h, lb = axes[0].get_legend_handles_labels()
    fig.legend(h, lb, loc="upper center", bbox_to_anchor=(.5, .94), ncol=4, fontsize=9, frameon=False)
    fig.suptitle(f"图4  三种策略横向对比（完整仿真，{tag}）")
    fig.tight_layout(rect=(0, 0, 1, .9)); fig.savefig(out / "fig4_三策略对比.png"); plt.close(fig)

    # ---------- fig5 时延-能耗取舍 ----------
    fig, ax = plt.subplots(figsize=(7.5, 5.5))
    marker = {"latency": "o", "energy": "s", "balance": "^"}
    for s, sname in STRATS:
        for a in ALGS:
            r = summ[s][a]
            ax.scatter(float(r["init_delay_mean_ms"]), float(r["init_energy_mean_kJ"]), s=70,
                       marker=marker[s], color=COLOR[a], edgecolor="k", lw=.5)
    for s, sname in STRATS:
        ax.scatter([], [], marker=marker[s], color="w", edgecolor="k", label=f"策略：{sname}")
    for a in ALGS:
        ax.scatter([], [], marker="o", color=COLOR[a], label=f"算法：{ALG_NAME[a]}")
    ax.set_xlabel("平均时延 (ms)"); ax.set_ylabel("平均能耗 (kJ/任务)")
    ax.set_title("图5  时延与能耗的取舍（完整仿真，左下角更好）")
    ax.grid(alpha=.3); ax.legend(fontsize=8, ncol=2)
    fig.tight_layout(); fig.savefig(out / "fig5_时延能耗取舍.png"); plt.close(fig)

    print(f"图已保存到 {out}/")


if __name__ == "__main__":
    main()
