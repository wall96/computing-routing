"""生成 HC 三策略实验报告(Word)。

读取 run_hc_split.py 三种策略的输出目录与 plot_three_strategies.py 生成的五张图,
写出:实验设置与参数、算法原理、五张结果图及说明、汇总表、局限。表中数字全部从 CSV 读取。
用法:
  python experiments/build_hc_three_strategy_doc.py \
      --latency results/hc_split_latency_newbeta --energy results/hc_split_energy \
      --balance ~/hc_results/hc_split_balance --figs ~/hc_results/three_strategy_figures \
      --out ~/hc_results/HC三策略实验报告.docx
"""
from __future__ import annotations
import argparse
import csv
import sys
from pathlib import Path

import yaml
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hc_doc_algo_section import algo_section   # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ALGS = ["S0_BFS", "单节点最优", "S6注水", "S7分段LP"]
NAME = {"S0_BFS": "S0 BFS", "单节点最优": "最优单节点", "S6注水": "S6 注水法", "S7分段LP": "S7 分段线性规划"}
STRATS = [("latency", "时延最小"), ("energy", "能耗最小"), ("balance", "负载均衡")]


def read(p):
    with open(p, encoding="utf-8-sig") as f:
        return {r["variant"]: r for r in csv.DictReader(f)}


def f1(x):
    return f"{float(x):.1f}"


# ---------------- 排版 ----------------
def setup(doc):
    for name, size, font in [("Normal", 10.5, "宋体"), ("Title", 22, "黑体"),
                             ("Heading 1", 15, "黑体"), ("Heading 2", 12.5, "黑体"),
                             ("Heading 3", 11, "黑体")]:
        st = doc.styles[name]
        st.font.name = font
        st.font.size = Pt(size)
        st.element.rPr.rFonts.set(qn("w:eastAsia"), font)
    for s in doc.sections:
        s.left_margin = s.right_margin = Cm(2.2)
        s.top_margin = s.bottom_margin = Cm(2.2)


def para(doc, text, bold_prefix=None, style=None):
    p = doc.add_paragraph(style=style)
    if bold_prefix:
        p.add_run(bold_prefix).bold = True
    p.add_run(text)
    p.paragraph_format.space_after = Pt(4)
    return p


def bullet(doc, text, bold_prefix=None):
    return para(doc, text, bold_prefix, style="List Bullet")


def table(doc, header, rows, widths=None, size=9):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]
        c.text = ""
        c.paragraphs[0].add_run(str(h)).bold = True
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = str(v)
    for r in t.rows:
        for i, c in enumerate(r.cells):
            if widths:
                c.width = Cm(widths[i])
            for p in c.paragraphs:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in p.runs:
                    run.font.size = Pt(size)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def figure(doc, path, caption, width_cm=16.5):
    doc.add_picture(str(path), width=Cm(width_cm))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(caption)
    r.bold = True
    r.font.size = Pt(9.5)


# ---------------- 正文 ----------------
def build(args):
    cfg = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))
    dirs = {"latency": Path(args.latency).expanduser(), "energy": Path(args.energy).expanduser(),
            "balance": Path(args.balance).expanduser()}
    figs = Path(args.figs).expanduser()
    iso = {s: read(dirs[s] / "isolated_summary.csv") for s, _ in STRATS}
    sim = {s: read(dirs[s] / "sim_summary.csv") for s, _ in STRATS}
    n_task = sim["latency"]["S0_BFS"]["tasks"]
    peak = sim["latency"]["S0_BFS"]["peak_concurrency"]

    doc = Document()
    setup(doc)
    doc.add_paragraph("星地协同算力路由：大容量业务三种优化策略实验报告", style="Title")
    para(doc, "实验对象：大容量业务 HC；对比算法：S0 BFS、最优单节点、S6 注水法、S7 分段线性规划；"
              "优化策略：时延最小、能耗最小、负载均衡。")

    # ---- 1 结论 ----
    doc.add_heading("一、主要结论", 1)
    L, E, B = sim["latency"], sim["energy"], sim["balance"]
    bullet(doc, f"三种策略下全部 {n_task} 个 HC 任务都被接受，没有拒绝，也没有中途掉线；峰值同时在服务 {peak} 个任务。")
    bullet(doc, f"S7 平均时延 {f1(L['S7分段LP']['init_delay_mean_ms'])} ms，最优单节点 "
                f"{f1(L['单节点最优']['init_delay_mean_ms'])} ms，S6 {f1(L['S6注水']['init_delay_mean_ms'])} ms。"
                "星上拆分把端到端时延降低 14%～18%。", "时延最小：")
    bullet(doc, f"S6、S7 自动退化为“能耗最低的单节点”，平均能耗 {f1(E['S7分段LP']['init_energy_mean_kJ'])} kJ/任务，"
                "为三种策略中最低；代价是任务集中在接入卫星上，最忙卫星利用率达到 100%，最大时延贴近 200 ms 预算。",
           "能耗最小：")
    bullet(doc, f"最忙卫星利用率峰值从最优单节点的 {f1(B['单节点最优']['peak_sat_util_%'])}% 降到 S7 的 "
                f"{f1(B['S7分段LP']['peak_sat_util_%'])}%，500 颗卫星全部分到负载，"
                f"各星利用率的标准差从 {f1(B['单节点最优']['slot_util_std_mean_%'])}% 降到 "
                f"{f1(B['S7分段LP']['slot_util_std_mean_%'])}%。", "负载均衡：")
    bullet(doc, "S6 求解快、效果接近，适合作为主力；S7 在时延和负载均衡上都略好，求解耗时约为 S6 的 2 倍。",
           "S6 与 S7：")

    # ---- 2 设置 ----
    doc.add_heading("二、实验设置与参数", 1)
    doc.add_heading("2.1 网络与节点", 2)
    sh = cfg["constellation"]["shells"][0]
    lp = cfg["link_params"]
    ch = cfg["channel"]
    beta = cfg["energy_link_beta_J_per_bit"]
    cap = cfg["compute_capacity_tflops"]["LEO"]
    table(doc, ["参数", "取值", "说明"], [
        ["星座", f"Walker Delta {sh['inc_deg']}°:{sh['planes'] * sh['per_plane']}/{sh['planes']}/{sh['phase']}",
         f"单层 L1，高度 {sh['alt_km']} km，{sh['planes']} 个轨道面 × 每面 {sh['per_plane']} 颗"],
        ["星间链路 ISL", f"{lp['isl_leo_leo']['bw_mbps'] / 1e3:.0f} Gbps", f"每星 4 条；远距离速率下限系数 {ch['isl_rate_floor']}"],
        ["星地链路 SGL", f"{lp['sgl_leo']['bw_mbps'] / 1e3:.0f} Gbps",
         f"最小仰角 {lp['sgl_leo']['min_elevation_deg']}°；低仰角速率下限系数 {ch['sgl_rate_floor']}"],
        ["链路丢包率", f"ISL {lp['isl_leo_leo']['loss_rate']:.0e}，SGL {lp['sgl_leo']['loss_rate']:.0e}", "端到端累计不超过业务丢包预算"],
        ["星上算力", f"{cap[0]}～{cap[1]} TFLOPS", "每颗卫星独立均匀抽取（种子 7）"],
        ["计算能耗 η", f"{cfg['energy_compute_eta_J_per_cycle']['LEO']:.2e} J/次运算", "各卫星相同；功率上限 = η × 算力"],
        ["传输能耗 β", f"ISL {beta['ISL_LEO_LEO']:.1e}，SGL {beta['SGL_LEO']:.2e} J/bit",
         "按带宽提升前后“发射功率不变”折算"],
        ["终端", "源、目的都是地面随机终端", f"纬度 ±{cfg['traffic']['terminal']['lat_range_deg'][1]}° 内按面积均匀撒点；"
                                     "终端没有算力，不参与转发"],
    ], widths=[3.2, 4.8, 8.5])

    doc.add_heading("2.2 业务与仿真", 2)
    hc = cfg["traffic"]["qos"]["HC"]
    simc = cfg["simulation"]
    sp = cfg["algorithm"]["split"]
    table(doc, ["参数", "取值", "说明"], [
        ["业务类型", "只有大容量业务 HC", "LL、HR、MC 本次不生成"],
        ["输入速率", f"{hc['rate_mbps'][0] / 1e3:.0f}～{hc['rate_mbps'][1] / 1e3:.0f} Gbps", "每任务均匀抽取"],
        ["包大小 D", f"{hc['packet_bits'][0] / 1e6:.0f} Mbit", "固定"],
        ["每 bit 计算量 ω", f"{hc['cycles_per_bit_base']} 次运算/bit", "计算需求 = 速率 × ω"],
        ["固定处理开销", f"{hc['fixed_processing_ms']} ms", ""],
        ["压缩比 ρ", f"{hc['compression_rho']}", "计算后数据量变为 D·ρ"],
        ["时延预算 / 丢包预算", f"{hc['delay_ms']} ms / {hc['loss']}", "硬约束"],
        ["任务持续时间", f"{hc['duration_s'][0] // 60}～{hc['duration_s'][1] // 60} 分钟", ""],
        ["到达过程", f"每片基准 {cfg['traffic']['arrival_rate_per_slot']['HC']} 个",
         "第 0～9 分钟 ×1.0，第 9～21 分钟 ×2.6（高峰），之后 ×0.6"],
        ["仿真时长 / 时间片", f"{simc['t_end_sec']} s / {simc['slot_sec']} s", "每片片首对所有在服务任务重新选点、选路"],
        ["随机种子", f"{simc['random_seed']}", "三种策略、四个算法使用同一组任务"],
        ["规模", f"{n_task} 个任务，峰值并发 {peak}", ""],
    ], widths=[3.6, 4.4, 8.5])

    doc.add_heading("2.3 拆分参数", 2)
    table(doc, ["参数", "取值", "说明"], [
        ["拆分开销", f"{sp['overhead_s_per_Tbit']} s/Tbit", "与包大小成正比；500 Mbit 约 0.005 ms"],
        ["子包数上限 max_splits", "不限（0）", "由算法按收益决定；设为 1 即最优单节点基线"],
        ["拆分门槛 min_gain_ms", f"{sp['min_gain_ms']} ms", "拆分后比不拆分更好才拆"],
        ["候选拆分点 max_access", f"{sp['max_access']} 颗", "上行最快的若干颗覆盖卫星"],
        ["每个拆分点的候选算力节点", "40 个", "按综合距离取最近的若干颗"],
        ["S7 线性规划候选上限", f"{sp['lp_max_candidates']} 个", "lp_max_candidates"],
        ["S7 每条星间链路方向保留候选", f"{sp['lp_per_uplink']} 个", "lp_per_uplink"],
    ], widths=[5.0, 3.4, 8.1])

    # ---- 3 算法 ----
    algo_section(doc, sp, bullet, para)

    # ---- 4 结果 ----
    doc.add_heading("四、实验结果", 1)
    para(doc, "实验分两部分。单独求解：每个任务在空网络上单独求解，只看算法本身；"
              "完整仿真：任务之间争用资源，每 30 s 对所有在服务任务重新选点、选路。")

    doc.add_heading("4.1 单独求解", 2)
    figure(doc, figs / "fig1_单独求解_累积分布.png", "图 1  每个任务单独求解：各策略目标的累积分布")
    para(doc, "三栏分别是三种策略各自优化的目标。曲线越靠左越好。时延栏中 S7 最靠左、S6 次之，全部在 200 ms 预算以内；"
              "能耗栏中最优单节点、S6、S7 三条曲线重合，说明单独求解时能耗最小策略完全不拆分；"
              f"负载栏中 S6、S7 远在单节点左侧：用到的最忙节点利用率平均只有 {f1(iso['balance']['S6注水']['max_util_mean_%'])}% 和 "
              f"{f1(iso['balance']['S7分段LP']['max_util_mean_%'])}%，最优单节点为 {f1(iso['balance']['单节点最优']['max_util_mean_%'])}%。")
    rows = []
    for s, sn in STRATS:
        for a in ALGS:
            r = iso[s][a]
            rows.append([sn, NAME[a], f1(r["total_mean_ms"]), f1(r["total_p95_ms"]), f1(r["energy_mean_kJ"]),
                         f1(r["max_util_mean_%"]), f1(r["splits_mean"]), f1(r["solve_ms_mean"])])
    table(doc, ["策略", "算法", "平均时延 ms", "p95 ms", "能耗 kJ", "最忙节点利用率 %", "平均子包数", "求解 ms"],
          rows, widths=[1.8, 2.8, 1.9, 1.6, 1.6, 2.4, 1.9, 1.6], size=8.5)

    doc.add_heading("4.2 完整仿真随时间变化", 2)
    figure(doc, figs / "fig2_完整仿真_随时间变化.png", "图 2  完整仿真：各策略目标随时间变化（每 30 s 一个时间片）", 15)
    para(doc, "第一行是在服务任务数，橙色区域为第 9～21 分钟的到达高峰。下面三行分别是三种策略各自的目标。"
              "高峰期间各算法差距最明显：负载均衡下 S0 BFS 的最忙卫星接近 100%，S6、S7 始终在 30% 以下。"
              "能耗最小下几条曲线几乎重合。")
    para(doc, "说明：平均时延曲线在前 2 分钟偏高，是因为这时在服务的任务只有 1～14 个，平均值受个别远距离任务影响大；"
              "任务数超过十几个后，平均值稳定在全体平均附近。这不是网络变慢造成的。")

    doc.add_heading("4.3 负载均衡策略下的卫星负载", 2)
    figure(doc, figs / "fig3_负载均衡_卫星负载.png", "图 3  负载均衡策略：最忙卫星利用率与负载离散程度")
    para(doc, "左图为每个时间片最忙卫星的利用率，右图为全部 500 颗卫星利用率的标准差，越小越均衡。"
              "S7 两项都最低，S6 次之，最优单节点比两者高出数倍。")
    rows = [[NAME[a], f1(B[a]["peak_sat_util_%"]), f1(B[a]["slot_max_util_mean_%"]), f1(B[a]["slot_util_std_mean_%"]),
             B[a]["peak_busy_sats"], f1(B[a]["init_delay_mean_ms"]), f1(B[a]["init_energy_mean_kJ"])] for a in ALGS]
    table(doc, ["算法", "最忙单星峰值 %", "每片最忙单星平均 %", "利用率标准差 %", "承载卫星峰值", "平均时延 ms", "能耗 kJ"],
          rows, widths=[2.8, 2.3, 2.6, 2.2, 2.1, 2.0, 1.8], size=8.5)

    doc.add_heading("4.4 三种策略横向对比", 2)
    figure(doc, figs / "fig4_三策略对比.png", "图 4  三种策略横向对比（完整仿真）")
    para(doc, "三组柱状图分别是平均时延、平均能耗、最忙卫星利用率峰值，每组按策略分三簇、每簇四个算法。"
              "每种策略都在自己的目标上占优：时延最小的 S7 时延最低，能耗最小的能耗最低，负载均衡的最忙卫星最空。")
    rows = []
    for s, sn in STRATS:
        for a in ALGS:
            r = sim[s][a]
            rows.append([sn, NAME[a], f1(r["init_delay_mean_ms"]), f1(r["init_delay_p95_ms"]), f1(r["all_delay_max_ms"]),
                         f1(r["init_energy_mean_kJ"]), f1(r["peak_sat_util_%"]), f1(r["splits_mean"]), f1(r["solve_ms_mean"])])
    table(doc, ["策略", "算法", "平均时延 ms", "p95 ms", "最大时延 ms", "能耗 kJ", "最忙单星峰值 %", "平均子包数", "求解 ms"],
          rows, widths=[1.7, 2.7, 1.8, 1.4, 1.8, 1.5, 2.2, 1.8, 1.5], size=8)
    para(doc, "平均时延、能耗取任务首次分配时的值；最大时延统计全部重新分配。")

    doc.add_heading("4.5 时延与能耗的取舍", 2)
    figure(doc, figs / "fig5_时延能耗取舍.png", "图 5  时延与能耗的取舍（完整仿真，左下角更好）", 11)
    para(doc, "横轴为平均时延，纵轴为平均能耗，形状表示策略，颜色表示算法。没有一个点同时做到时延最低和能耗最低："
              "时延最小的点偏左，能耗最小的点偏下，负载均衡的点在时延中间、能耗偏高——拆得越散，经过的链路越多，传输能耗越大。")

    # ---- 5 局限 ----
    doc.add_heading("五、当前局限与下一步", 1)
    bullet(doc, "传输时延按链路物理速率计算，不随其它任务的占用变化，负载高时偏乐观；算力排队已建模。", "链路排队未建模：")
    bullet(doc, "本报告只含大容量业务 HC；四类业务混合的实验已另行完成。", "业务类型：")
    bullet(doc, "能耗系数按“发射功率不变”折算，尚未对应实际链路的功耗指标。", "能耗系数：")
    bullet(doc, "包大小、每 bit 计算量是为了让计算时延与传播时延处于同一数量级而设定的，尚未对应具体真实业务。", "参数来源：")
    para(doc, "下一步：加入链路排队并提高业务到达量，找出各算法开始拒绝任务的负载点；"
              "研究多目标折中，例如在时延预算内兼顾能耗与负载均衡。")

    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out)
    print(f"已生成 {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--latency", default=str(ROOT / "results" / "hc_split_latency_newbeta"))
    ap.add_argument("--energy", default=str(ROOT / "results" / "hc_split_energy"))
    ap.add_argument("--balance", default="~/hc_results/hc_split_balance")
    ap.add_argument("--figs", default="~/hc_results/three_strategy_figures")
    ap.add_argument("--out", default="~/hc_results/HC三策略实验报告.docx")
    build(ap.parse_args())


if __name__ == "__main__":
    main()
