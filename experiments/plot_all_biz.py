"""四类业务(LL/HR/HC/MC)混合实验的结果图。

读取 run_hc_split.py --biz all 三种策略的输出目录,画:
  fig6  各业务平均时延:三策略 × 四算法(虚线为时延预算)
  fig7  时延最小策略:各业务首次分配时延的累积分布
  fig8  各业务平均能耗
  fig9  各业务拆分比例(拆分分配占全部分配的百分比)
全网的图 1~5 用 plot_three_strategies.py --name 四类业务 画,与 HC 报告画法相同。
用法: python experiments/plot_all_biz.py --root ~/hc_results --out ~/hc_results/all_biz_figures
"""
from __future__ import annotations
import argparse
import csv
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))
from plot_three_strategies import ALGS, ALG_NAME, COLOR, STYLE, STRATS, read   # noqa: E402

BIZ = [("LL", "低时延 LL"), ("HR", "高可靠 HR"), ("HC", "大容量 HC"), ("MC", "多播 MC")]


def grouped(ax, data, ylabel, fmt="{:.1f}"):
    """data[strategy][alg] -> 值;按策略分三簇、每簇四个算法。"""
    x = np.arange(len(STRATS)); w = .2
    for i, a in enumerate(ALGS):
        vals = [data[s][a] for s, _ in STRATS]
        bars = ax.bar(x + (i - 1.5) * w, vals, w, color=COLOR[a], label=ALG_NAME[a])
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v, fmt.format(v), ha="center", va="bottom", fontsize=6.5)
    ax.set_xticks(x); ax.set_xticklabels([n for _, n in STRATS]); ax.set_ylabel(ylabel)
    ax.grid(axis="y", alpha=.3)


def by_biz_fig(byb, key, ylabel, title, path, scale=1.0, fmt="{:.1f}", budget=False, auto_kj=False):
    fig, axes = plt.subplots(1, 4, figsize=(17, 4.3))
    for ax, (b, bn) in zip(axes, BIZ):
        raw = {s: {a: float(byb[s][(a, b)][key]) * scale for a in ALGS} for s, _ in STRATS}
        top = max(v for d in raw.values() for v in d.values())
        if auto_kj and top >= 1000.0:
            data = {s: {a: v / 1e3 for a, v in d.items()} for s, d in raw.items()}
            yl, f_ = "平均能耗 (kJ/任务)", "{:.1f}"
        else:
            data, yl, f_ = raw, ylabel, fmt
        grouped(ax, data, yl, f_)
        ax.set_title(f"{bn}（{byb['latency'][(ALGS[0], b)]['tasks']} 个任务）")
        ax.margins(y=.15)
        if budget:
            bud = float(byb["latency"][(ALGS[0], b)]["budget_ms"])
            if bud < 2 * top:
                ax.axhline(bud, color="k", ls="--", lw=.8)
                ax.text(-.45, bud, f"预算 {bud:.0f} ms", va="bottom", fontsize=8)
    h, lb = axes[0].get_legend_handles_labels()
    fig.legend(h, lb, loc="upper center", bbox_to_anchor=(.5, .94), ncol=4, fontsize=9, frameon=False)
    fig.suptitle(title)
    fig.tight_layout(rect=(0, 0, 1, .9)); fig.savefig(path); plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="~/hc_results", help="含 <prefix>_latency/energy/balance 的目录")
    ap.add_argument("--prefix", default="all_biz", help="结果目录前缀,如 all_biz 或 mc1k")
    ap.add_argument("--out", default="~/hc_results/all_biz_figures")
    args = ap.parse_args()
    root = Path(args.root).expanduser()
    dirs = {s: root / f"{args.prefix}_{s}" for s, _ in STRATS}
    out = Path(args.out).expanduser(); out.mkdir(parents=True, exist_ok=True)

    byb = {s: {(r["variant"], r["biz"]): r for r in read(dirs[s] / "sim_summary_by_biz.csv")} for s, _ in STRATS}
    summ = {s: {r["variant"]: r for r in read(dirs[s] / "sim_summary.csv")} for s, _ in STRATS}
    n_task = summ["latency"]["S0_BFS"]["tasks"]
    rej = sum(int(summ[s][a]["rejected"]) + int(summ[s][a]["dropped"]) for s, _ in STRATS for a in ALGS)

    # ---------- fig1-3 按业务分组的柱状图 ----------
    by_biz_fig(byb, "init_delay_mean_ms", "平均时延 (ms)",
               f"图6  各业务平均时延（完整仿真，共 {n_task} 个任务，拒绝+掉线 {rej} 个）",
               out / "fig6_各业务平均时延.png", budget=True)
    by_biz_fig(byb, "init_energy_mean_J", "平均能耗 (J/任务)", "图8  各业务平均能耗（完整仿真）",
               out / "fig8_各业务平均能耗.png", fmt="{:.3g}", auto_kj=True)
    by_biz_fig(byb, "split_alloc_%", "拆分分配占比 (%)", "图9  各业务拆分比例（完整仿真，含每片重新分配）",
               out / "fig9_各业务拆分比例.png", fmt="{:.0f}")

    # ---------- fig4 时延最小策略:各业务时延 CDF ----------
    rows = {s: {a: read(dirs[s] / "sim" / a / "routing_allocations.csv") for a in ALGS} for s, _ in STRATS}
    fig, axes = plt.subplots(1, 4, figsize=(17, 4.2))
    for ax, (b, bn) in zip(axes, BIZ):
        for a in ALGS:
            xs = np.sort([float(r["max_delay_ms"]) for r in rows["latency"][a]
                          if r["biz"] == b and r["event_type"] == "INITIAL"])
            ax.plot(xs, np.arange(1, len(xs) + 1) / len(xs), STYLE[a], color=COLOR[a], lw=1.6, label=ALG_NAME[a])
        bud = float(byb["latency"][(ALGS[0], b)]["budget_ms"])
        ax.axvline(bud, color="k", ls="--", lw=.8)
        ax.set_title(f"{bn}（预算 {bud:.0f} ms）"); ax.set_xlabel("首次分配端到端时延 (ms)")
        ax.set_ylabel("累积比例"); ax.grid(alpha=.3); ax.legend(fontsize=8)
    fig.suptitle("图7  时延最小策略：各业务时延的累积分布（完整仿真，曲线越靠左越好）")
    fig.tight_layout(); fig.savefig(out / "fig7_时延最小_各业务时延分布.png"); plt.close(fig)

    print(f"图已保存到 {out}/")


if __name__ == "__main__":
    main()
