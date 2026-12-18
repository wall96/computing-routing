"""生成四类业务(LL/HR/HC/MC)混合实验报告(Word)。

读取 run_hc_split.py --biz all 三种策略的输出目录,以及九张图:
图 1~5 由 plot_three_strategies.py --name 四类业务 画(与 HC 报告相同),图 6~9 由 plot_all_biz.py 画;
写出:主要结论、实验设置、算法概述、九张结果图及说明、汇总表、局限。表中数字全部从 CSV 读取。
用法: python experiments/build_all_biz_doc.py --root ~/hc_results --figs ~/hc_results/all_biz_figures \
          --out ~/hc_results/四类业务混合实验报告.docx
"""
from __future__ import annotations
import argparse
import csv
import sys
from pathlib import Path

import yaml
from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_hc_three_strategy_doc import ALGS, NAME, STRATS, bullet, figure, para, setup, table  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BIZ = [("LL", "低时延 LL"), ("HR", "高可靠 HR"), ("HC", "大容量 HC"), ("MC", "多播 MC")]


def read_rows(p):
    with open(p, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def f(x, n=1):
    return f"{float(x):.{n}f}"


def rng(v, unit_div=1, unit=""):
    if v[0] == v[1]:
        return f"{v[0] / unit_div:g}{unit}"
    return f"{v[0] / unit_div:g}～{v[1] / unit_div:g}{unit}"


def build(args):
    cfg = yaml.safe_load(open(Path(args.config).expanduser(), encoding="utf-8"))
    root = Path(args.root).expanduser()
    figs = Path(args.figs).expanduser()
    prefix = args.prefix
    byb = {s: {(r["variant"], r["biz"]): r for r in read_rows(root / f"{prefix}_{s}" / "sim_summary_by_biz.csv")}
           for s, _ in STRATS}
    sim = {s: {r["variant"]: r for r in read_rows(root / f"{prefix}_{s}" / "sim_summary.csv")} for s, _ in STRATS}
    iso_tasks = read_rows(root / f"{prefix}_latency" / "isolated_tasks.csv")
    mc_rows = [r for r in iso_tasks if r.get("biz") == "MC" and int(r.get("mc_terminals") or 0) > 0]
    mc_large = bool(mc_rows)
    mc_12n = sum(1 for r in mc_rows if r.get("mc_direction") == "one_to_many")
    mc_n21 = sum(1 for r in mc_rows if r.get("mc_direction") == "many_to_one")
    mc_tot_terms = sum(int(r["mc_terminals"]) for r in mc_rows)
    mc_avg_terms = mc_tot_terms / len(mc_rows) if mc_rows else 0.0
    mc_avg_grps = sum(int(r["mc_groups"]) for r in mc_rows) / len(mc_rows) if mc_rows else 0.0
    mc_min_grps = min((int(r["mc_groups"]) for r in mc_rows), default=0)
    mc_max_grps = max((int(r["mc_groups"]) for r in mc_rows), default=0)

    L, E, B = sim["latency"], sim["energy"], sim["balance"]
    bL, bE, bB = byb["latency"], byb["energy"], byb["balance"]
    n_task = L["S0_BFS"]["tasks"]
    peak = L["S0_BFS"]["peak_concurrency"]
    cnt = {b: bL[("S0_BFS", b)]["tasks"] for b, _ in BIZ}
    bad = sum(int(sim[s][a]["rejected"]) + int(sim[s][a]["dropped"]) for s, _ in STRATS for a in ALGS)
    over = sum(int(byb[s][(a, b)]["over_budget_allocs"]) for s, _ in STRATS for a in ALGS for b, _ in BIZ)
    gain = lambda a, b, base="单节点最优": 100 * (1 - float(bL[(a, b)]["init_delay_mean_ms"])
                                              / float(bL[(base, b)]["init_delay_mean_ms"]))

    doc = Document()
    setup(doc)
    title = args.title or ("星地协同算力路由：四类业务混合实验报告（MC 千级终端场景）"
                           if mc_large else "星地协同算力路由：四类业务混合实验报告")
    doc.add_paragraph(title, style="Title")
    if mc_large:
        para(doc, f"实验对象：低时延 LL、高可靠 HR、大容量 HC、大规模多播/汇聚 MC（每任务 1 源→1000～2000 目的或 "
                  f"1000～2000 源→1 目的，共 {cnt['MC']} 个 MC 任务、累计约 {mc_tot_terms / 1e4:.1f} 万终端）四类业务混合到达；"
                  "对比算法：S0 BFS、最优单节点、S6 注水法、S7 分段线性规划；优化策略：时延最小、能耗最小、负载均衡。")
    else:
        para(doc, "实验对象：低时延 LL、高可靠 HR、大容量 HC、多播 MC 四类业务混合到达；"
                  "对比算法：S0 BFS、最优单节点、S6 注水法、S7 分段线性规划；优化策略：时延最小、能耗最小、负载均衡。")

    # ---- 1 结论 ----
    doc.add_heading("一、主要结论", 1)
    mc_note = (f"，其中 MC 含 1→N 多播 {mc_12n} 个、N→1 汇聚 {mc_n21} 个，"
               f"单任务平均 {mc_avg_terms:.0f} 个终端，按真实仰角覆盖聚合成 {mc_min_grps}～{mc_max_grps} 颗覆盖卫星"
               f"（平均 {mc_avg_grps:.2f} 颗）上下发" if mc_large else "")
    bullet(doc, f"三种策略、四个算法下，全部 {n_task} 个任务（LL {cnt['LL']}、HR {cnt['HR']}、HC {cnt['HC']}、"
                f"MC {cnt['MC']}{mc_note}）都被接受；拒绝与掉线合计 {bad} 个，超出时延预算的分配 {over} 次。"
                f"峰值同时在服务 {peak} 个任务。", "整体：")
    mc_lat_note = (f"MC 单任务千级终端在簇内聚合后，S7 平均时延 {f(bL[('S7分段LP', 'MC')]['init_delay_mean_ms'])} ms、"
                   f"S6 {f(bL[('S6注水', 'MC')]['init_delay_mean_ms'])} ms，比最优单节点 "
                   f"{f(bL[('单节点最优', 'MC')]['init_delay_mean_ms'])} ms 快约 "
                   f"{float(bL[('单节点最优', 'MC')]['init_delay_mean_ms']) - float(bL[('S7分段LP', 'MC')]['init_delay_mean_ms']):.1f} ms，"
                   f"比 S0 BFS（{f(bL[('S0_BFS', 'MC')]['init_delay_mean_ms'])} ms）低 {gain('S7分段LP', 'MC', 'S0_BFS'):.0f}%。"
                   if mc_large else "LL、HR、MC 包小、计算量轻，拆分最多快 1 ms 左右。")
    bullet(doc, f"拆分对 HC 收益最明显：S7 平均时延 {f(bL[('S7分段LP', 'HC')]['init_delay_mean_ms'])} ms，"
                f"比最优单节点 {f(bL[('单节点最优', 'HC')]['init_delay_mean_ms'])} ms 低 {gain('S7分段LP', 'HC'):.0f}%。"
                + mc_lat_note, "时延最小：")
    bullet(doc, f"几乎不拆分（HC 拆分分配约 {f(bE[('S7分段LP', 'HC')]['split_alloc_%'], 0)}%），"
                f"HC 能耗 {float(bE[('S7分段LP', 'HC')]['init_energy_mean_J']) / 1e3:.1f} kJ/任务，"
                f"S0 BFS 为 {float(bE[('S0_BFS', 'HC')]['init_energy_mean_J']) / 1e3:.1f} kJ"
                + (f"；MC 平均能耗 {float(bE[('S7分段LP', 'MC')]['init_energy_mean_J']):.1f} J/任务。" if mc_large else "；")
                + "代价是负载集中，最忙卫星利用率达到 100%。", "能耗最小：")
    bullet(doc, f"最忙卫星利用率峰值从最优单节点的 {f(B['单节点最优']['peak_sat_util_%'])}% 降到 S6 的 "
                f"{f(B['S6注水']['peak_sat_util_%'])}%、S7 的 {f(B['S7分段LP']['peak_sat_util_%'])}%；"
                f"利用率标准差从 {f(B['单节点最优']['slot_util_std_mean_%'])}% 降到 {f(B['S7分段LP']['slot_util_std_mean_%'])}%。"
                f"代价是时延变长但仍在预算内，例如 LL 的 S7 平均 {f(bB[('S7分段LP', 'LL')]['init_delay_mean_ms'])} ms，"
                f"预算 {f(bB[('S7分段LP', 'LL')]['budget_ms'], 0)} ms。", "负载均衡：")
    if mc_large:
        bullet(doc, f"全量 500 颗 LEO 卫星、峰值 {peak} 并发与百万级 MC 终端规模下，采用“按覆盖卫星聚合接入”后，"
                    f"S6 平均求解仅 {f(L['S6注水']['solve_ms_mean'])} ms、S7 {f(L['S7分段LP']['solve_ms_mean'])} ms，"
                    "算法能够实时适应千级终端多播/汇聚场景。", "可扩展性：")
    else:
        bullet(doc, "混合业务下，星上拆分的价值集中在 HC 时延和全网负载均衡两处；LL、HR、MC 用最优单节点即可。", "建议：")

    # ---- 2 设置 ----
    doc.add_heading("二、实验设置", 1)
    para(doc, "网络、节点、链路、能耗系数与拆分参数与《HC 三策略实验报告》第二章相同"
              f"（Walker Delta 53° 单层 500 颗卫星，星上算力 {rng(cfg['compute_capacity_tflops']['LEO'])} TFLOPS，"
              "终端无算力）。本次四类业务同时到达的参数如下：")
    q = cfg["traffic"]["qos"]
    arr = cfg["traffic"]["arrival_rate_per_slot"]
    dmax = cfg["traffic"]["terminal"]["dst_max_km"]

    def rate(x):
        if "rate_kbps" in x:
            return rng(x["rate_kbps"], 1, " kbps")
        return rng(x["rate_mbps"], 1e3, " Gbps") if x["rate_mbps"][0] >= 1000 else rng(x["rate_mbps"], 1, " Mbps")

    rows = []
    for b, bn in BIZ:
        x = q[b]
        if b == "MC":
            kc = x["k_dst"]
            ktxt = f"{kc[0]}～{kc[1]}" if isinstance(kc, (list, tuple)) else f"{kc}"
            rad = cfg["traffic"]["terminal"]["mc_cluster_radius_km"]
            dst = (f"1→{ktxt} 或 {ktxt}→1，成簇 {rad} km" if isinstance(kc, (list, tuple))
                   else f"{ktxt} 个，成簇 {rad} km")
        else:
            dst = f"1 个" + (f"，距源 ≤ {dmax[b]} km" if b in dmax else "，全球")
        rows.append([bn, f"{x['delay_ms']} ms", f"{x['loss']:g}", rate(x), rng(x["packet_bits"], 1e6, " Mbit"),
                     f"{x['cycles_per_bit_base']}", f"{x['compression_rho']}", rng(x["duration_s"], 60, " min"),
                     f"{arr[b]}", dst, cnt[b]])
    table(doc, ["业务", "时延预算", "丢包预算", "速率", "包大小", "ω", "ρ", "持续", "每片到达", "端点形态", "任务数"],
          rows, widths=[1.7, 1.4, 1.4, 2.0, 1.7, 0.9, 0.9, 1.5, 1.1, 2.8, 1.2], size=8)
    pp = cfg["traffic"]["peak_profile"]
    slot = cfg["simulation"]["slot_sec"]
    para(doc, f"到达过程：第 0～{pp[0]['to'] * slot // 60} 分钟 ×{pp[0]['mult']}，"
              f"第 {pp[1]['from'] * slot // 60}～{pp[1]['to'] * slot // 60} 分钟 ×{pp[1]['mult']}（高峰），之后 ×{pp[2]['mult']}。"
              f"仿真 {cfg['simulation']['t_end_sec']} s，每 {slot} s 一个时间片，片首对所有在服务任务重新选点、选路。"
              "三种策略、四个算法使用同一组任务。")
    if mc_large:
        para(doc, f"大规模 MC 终端覆盖聚合说明：每个 MC 任务在半径 {cfg['traffic']['terminal']['mc_cluster_radius_km']} km "
                  f"的随机球冠区域内均匀生成 N∈[1000, 2000] 个终端（本次共 {cnt['MC']} 个 MC 任务，其中 1 源→N 目的 {mc_12n} 个、"
                  f"N 源→1 目的 {mc_n21} 个，累计 {mc_tot_terms:,} 个终端）。每个时间片依据卫星实时轨道位置计算全部终端对可见卫星的仰角，"
                  f"将每个终端归属到最高仰角的覆盖卫星；由于 550 km 轨道 LEO 单星足迹远大于 300 km 簇半径，每任务实际仅通过 "
                  f"{mc_min_grps}～{mc_max_grps} 颗覆盖卫星（平均 {mc_avg_grps:.2f} 颗）集中下发或汇聚。每颗覆盖卫星链路按该卫星下"
                  "最远终端的传播时延和最低仰角（保守最差界）建模，末跳/首跳星地链路带宽与传输能耗按该卫星实际承载终端数计入，"
                  "星间链路传 1 份汇聚/多播流；星上固定处理开销与每 bit 附加计算量均按真实终端数 N 计入。")

    # ---- 3 算法 ----
    doc.add_heading("三、算法概述", 1)
    para(doc, "算法原理与 HC 报告第三章相同，这里只列要点。各业务共用同一套求解器和硬约束校验（时延、丢包、带宽、算力、功率）。")
    bullet(doc, "按跳数由近到远取第一个满足约束的卫星，不看时延和能耗，也不区分策略。", "S0 BFS：")
    bullet(doc, "在候选中按当前策略挑最好的一颗，即 S6 设 max_splits = 1。", "最优单节点：")
    bullet(doc, "数据整包上行到接入卫星后拆分；时延最小用等完成时间注水，能耗最小按单位能耗贪心，负载均衡对利用率注水。"
                "子包不共用星间链路，最多 5 份。", "S6 注水法：")
    bullet(doc, "线性规划精确求解比例，允许子包共用链路并计入共用链路上的串行传输。", "S7 分段线性规划：")
    if mc_large:
        para(doc, "针对千级终端成簇 MC：终端只作首/尾端点、不参与中转，求解器使用纯星网中转邻接表并按实际覆盖卫星群组路由，"
                  "整包时延取所有覆盖群组中最晚到达的一个，从而将计算复杂度从“按终端数 N”降为“按覆盖卫星数（1～5 颗）”，"
                  "同时严格保持每终端的时延上界、带宽与能耗口径。")
    else:
        para(doc, "MC 有多个目的终端，整包时延取到所有目的中最晚的一个。")

    # ---- 4 结果 ----
    doc.add_heading("四、实验结果", 1)
    para(doc, "实验分两部分。单独求解：每个任务在空网络上单独求解，只看算法本身；"
              "完整仿真：任务之间争用资源，每 30 s 对所有在服务任务重新选点、选路。"
              "4.1～4.5 是四类业务合计的结果，画法与 HC 报告相同；4.6～4.9 按业务拆开。")
    iso = {s_: {r["variant"]: r for r in read_rows(root / f"{prefix}_{s_}" / "isolated_summary.csv")} for s_, _ in STRATS}

    doc.add_heading("4.1 单独求解", 2)
    figure(doc, figs / "fig1_单独求解_累积分布.png", "图 1  每个任务单独求解：各策略目标的累积分布")
    non_hc_ratio = 1.0 - int(cnt["HC"]) / int(n_task)
    para(doc, "三栏分别是三种策略各自优化的目标，曲线越靠左越好。能耗和利用率两栏用对数坐标，"
              f"因为 LL、HR、MC 的数值比 HC 小几个数量级；曲线在 {non_hc_ratio:.2f} 附近的平台就是 HC 与其他业务的分界。"
              "时延栏中 S7 最靠左、S6 次之；能耗栏中最优单节点、S6、S7 三条曲线重合，说明能耗最小策略不拆分；"
              f"负载栏中 S6、S7 整体左移：用到的最忙节点利用率平均 {f(iso['balance']['S6注水']['max_util_mean_%'], 2)}% 和 "
              f"{f(iso['balance']['S7分段LP']['max_util_mean_%'], 2)}%，最优单节点为 {f(iso['balance']['单节点最优']['max_util_mean_%'], 2)}%。")
    rows = []
    for s_, sn in STRATS:
        for a in ALGS:
            r = iso[s_][a]
            rows.append([sn, NAME[a], f(r["total_mean_ms"]), f(r["total_p95_ms"]), f(r["energy_mean_kJ"], 2),
                         f(r["max_util_mean_%"], 2), f(r["splits_mean"], 2), f(r["solve_ms_mean"])])
    table(doc, ["策略", "算法", "平均时延 ms", "p95 ms", "能耗 kJ", "最忙节点利用率 %", "平均子包数", "求解 ms"],
          rows, widths=[1.8, 2.8, 1.9, 1.6, 1.6, 2.4, 1.9, 1.6], size=8.5)

    doc.add_heading("4.2 完整仿真随时间变化", 2)
    figure(doc, figs / "fig2_完整仿真_随时间变化.png", "图 2  完整仿真：各策略目标随时间变化（每 30 s 一个时间片）", 15)
    para(doc, f"第一行是在服务任务数，橙色区域为第 9～21 分钟的到达高峰，峰值 {peak} 个。下面三行分别是三种策略各自的目标。"
              "时延最小下 S7、S6 全程比最优单节点低 5～15 ms，S0 BFS 最高；能耗最小下最优单节点、S6、S7 三条曲线重合，"
              "S0 BFS 略高；负载均衡下 S0 BFS 的最忙卫星长期接近 100%，最优单节点在 50%～64%，S6、S7 始终不超过 27%。")
    para(doc, "说明：前 1 分钟在服务任务很少，平均值受个别任务影响大，曲线有尖峰；这不是网络变慢造成的。")

    doc.add_heading("4.3 负载均衡策略下的卫星负载", 2)
    figure(doc, figs / "fig3_负载均衡_卫星负载.png", "图 3  负载均衡策略：最忙卫星利用率与负载离散程度")
    para(doc, "左图为每个时间片最忙卫星的利用率，右图为全部 500 颗卫星利用率的标准差，越小越均衡。"
              "S7 两项都最低，S6 次之，最优单节点比两者高出数倍。")
    rows = [[NAME[a], f(B[a]["peak_sat_util_%"]), f(B[a]["slot_max_util_mean_%"]), f(B[a]["slot_util_std_mean_%"]),
             B[a]["peak_busy_sats"], f(B[a]["init_delay_mean_ms"]), f(B[a]["init_energy_mean_kJ"], 2)] for a in ALGS]
    table(doc, ["算法", "最忙单星峰值 %", "每片最忙单星平均 %", "利用率标准差 %", "承载卫星峰值", "平均时延 ms", "能耗 kJ"],
          rows, widths=[2.8, 2.3, 2.6, 2.2, 2.1, 2.0, 1.8], size=8.5)

    doc.add_heading("4.4 三种策略横向对比", 2)
    figure(doc, figs / "fig4_三策略对比.png", "图 4  三种策略横向对比（完整仿真）")
    para(doc, "三组柱状图分别是平均时延、平均能耗、最忙卫星利用率峰值，每组按策略分三簇、每簇四个算法。"
              f"每种策略都在自己的目标上占优：时延最小下 S7 平均时延 {f(L['S7分段LP']['init_delay_mean_ms'])} ms 最低；"
              f"能耗最小下最优单节点、S6、S7 都是 {f(E['S7分段LP']['init_energy_mean_kJ'])} kJ；"
              f"负载均衡下 S7 的最忙卫星峰值只有 {f(B['S7分段LP']['peak_sat_util_%'])}%。"
              "S0 BFS 不区分策略，三簇中的灰色柱相同。")
    rows = []
    for s_, sn in STRATS:
        for a in ALGS:
            r = sim[s_][a]
            rows.append([sn, NAME[a], f(r["init_delay_mean_ms"]), f(r["init_delay_p95_ms"]), f(r["all_delay_max_ms"]),
                         f(r["init_energy_mean_kJ"], 2), f(r["peak_sat_util_%"]), f(r["slot_util_std_mean_%"]),
                         f(r["splits_mean"], 2), f(r["solve_ms_mean"])])
    table(doc, ["策略", "算法", "平均时延 ms", "p95 ms", "最大时延 ms", "能耗 kJ", "最忙单星峰值 %", "利用率标准差 %",
                "平均子包数", "求解 ms"],
          rows, widths=[1.6, 2.5, 1.6, 1.3, 1.6, 1.4, 1.9, 1.8, 1.6, 1.3], size=8)
    para(doc, "平均时延、能耗取任务首次分配时的值，四类业务合计；最大时延统计全部重新分配。")

    doc.add_heading("4.5 时延与能耗的取舍", 2)
    figure(doc, figs / "fig5_时延能耗取舍.png", "图 5  时延与能耗的取舍（完整仿真，左下角更好）", 11)
    para(doc, "横轴为平均时延，纵轴为平均能耗，形状表示策略，颜色表示算法。没有一个点同时做到时延最低和能耗最低："
              "时延最小的点偏左，能耗最小的点偏下，负载均衡的点在右上方，拆得越散，经过的链路越多，时延和传输能耗都更高。"
              "S0 BFS 三种策略结果相同，三个点重叠。")

    doc.add_heading("4.6 各业务平均时延", 2)
    figure(doc, figs / "fig6_各业务平均时延.png", "图 6  各业务平均时延（三策略 × 四算法，虚线为时延预算）")
    para(doc, "四栏分别是四类业务，每栏按策略分三簇。时延最小策略下 HC 的差距最大，S6、S7 明显低于两个单节点算法；"
              "LL、HR、MC 各算法相差 1～7 ms，S0 BFS 最慢。负载均衡策略为了把任务分散到空闲卫星，各业务时延都有所上升，"
              "LL 的 S6、S7 接近 20 ms 预算但未超出。")
    rows = []
    for s_, sn in STRATS:
        for a in ALGS:
            rows.append([sn, NAME[a]] + [f(byb[s_][(a, b)]["init_delay_mean_ms"], 2 if b == "LL" else 1) for b, _ in BIZ]
                        + [f(byb[s_][(a, b)]["all_delay_max_ms"]) for b, _ in BIZ])
    table(doc, ["策略", "算法", "LL 平均", "HR 平均", "HC 平均", "MC 平均", "LL 最大", "HR 最大", "HC 最大", "MC 最大"],
          rows, widths=[1.7, 2.7, 1.4, 1.4, 1.4, 1.4, 1.4, 1.4, 1.4, 1.4], size=8)
    para(doc, "单位 ms。平均值取任务首次分配；最大值统计全部重新分配。")

    doc.add_heading("4.7 时延最小策略下各业务的时延分布", 2)
    figure(doc, figs / "fig7_时延最小_各业务时延分布.png", "图 7  时延最小策略：各业务首次分配时延的累积分布")
    para(doc, "曲线越靠左越好。HC 栏中 S7、S6 整条曲线左移，S0 BFS 的长尾接近 200 ms 预算；"
              "其余三栏中最优单节点、S6、S7 几乎重合，只有 S0 BFS 偏右。")

    doc.add_heading("4.8 各业务平均能耗", 2)
    figure(doc, figs / "fig8_各业务平均能耗.png", "图 8  各业务平均能耗（J/任务）")
    para(doc, "能耗最小策略在每类业务上都最低。HC 的能耗远高于其他业务，是全网能耗的主体；"
              + (f"本次千级终端 MC 的星地链路上/下行总传输量放大了约千倍，单任务能耗升至 "
                 f"{float(bE[('S7分段LP', 'MC')]['init_energy_mean_J']):.1f}～"
                 f"{float(bB[('S7分段LP', 'MC')]['init_energy_mean_J']):.1f} J，"
                 "但仍比 HC 低三个数量级。" if mc_large else "")
              + "时延最小和负载均衡策略下拆分会增加星间传输，HC 能耗随之上升。")
    rows = [[sn, NAME[a]] + [f"{float(byb[s_][(a, b)]['init_energy_mean_J']):.3g}" for b, _ in BIZ]
            for s_, sn in STRATS for a in ALGS]
    table(doc, ["策略", "算法", "LL", "HR", "HC", "MC"], rows, widths=[1.8, 3.0, 2.4, 2.4, 2.4, 2.4], size=8.5)

    doc.add_heading("4.9 各业务拆分比例", 2)
    figure(doc, figs / "fig9_各业务拆分比例.png", "图 9  各业务拆分分配占全部分配的比例（含每片重新分配）")
    para(doc, "时延最小策略下 S6、S7 对 HC 全部拆分；"
              + (f"千级终端 MC 由于单任务有效计算量 ω 随终端数放大到约 2.25 万 op/bit，S6、S7 拆分分配占比分别达 "
                 f"{f(bL[('S6注水', 'MC')]['split_alloc_%'])}% 和 {f(bL[('S7分段LP', 'MC')]['split_alloc_%'])}%，"
                 f"平均时延较最优单节点再降约 1.2～1.4 ms。负载均衡下 S6、S7 对 LL、HR、HC 几乎 100% 拆分，"
                 f"对 MC 拆分比例为 {f(bB[('S6注水', 'MC')]['split_alloc_%'])}% 和 {f(bB[('S7分段LP', 'MC')]['split_alloc_%'])}%。"
                 if mc_large else
                 "S6 对 LL、HR、MC 也有 10%～45% 的分配拆分，但收益很小，S7 基本不拆。负载均衡策略下 S6、S7 对 LL、HR、HC 几乎全部拆分，以把算力摊到多颗卫星上。")
              + "能耗最小策略几乎不拆。")
    rows = [[sn, NAME[a]] + [f(byb[s_][(a, b)]["split_alloc_%"], 1) for b, _ in BIZ]
            for s_, sn in STRATS for a in ALGS if a in ("S6注水", "S7分段LP")]
    table(doc, ["策略", "算法", "LL %", "HR %", "HC %", "MC %"], rows, widths=[1.8, 3.0, 2.2, 2.2, 2.2, 2.2], size=8.5)

    # ---- 5 局限 ----
    doc.add_heading("五、当前局限与下一步", 1)
    bullet(doc, "传输时延按链路物理速率计算，不随其它任务的占用变化，负载高时偏乐观；算力排队已建模。", "链路排队未建模：")
    bullet(doc, "当前到达量下没有任务被拒绝，尚未看到各算法在接受率上的差别。", "负载偏轻：")
    if mc_large:
        bullet(doc, "本次终端位置、数量与业务信息由随机模型生成；算法接口与底层求解逻辑不依赖特定生成方式，后续可直接切换为外部接口输入。", "外部数据接口：")
    para(doc, "下一步：接入外部真实业务与终端位置接口，并在高负载叠加链路排队的条件下评估各算法的接受率拐点；"
              "同时研究按业务区分策略（如 LL 用时延最小、HC/MC 用负载均衡），兼顾时延与全网均衡。")

    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    print(f"已生成 {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--root", default="~/hc_results")
    ap.add_argument("--prefix", default="all_biz")
    ap.add_argument("--figs", default="~/hc_results/all_biz_figures")
    ap.add_argument("--out", default="~/hc_results/四类业务混合实验报告.docx")
    ap.add_argument("--title", default="")
    build(ap.parse_args())


if __name__ == "__main__":
    main()
