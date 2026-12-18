"""HC 三策略报告第三章:算法原理(公式全部为 Word 原生公式)。"""
from __future__ import annotations

from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Cm, Pt

from omml import (bar, eq, eqarr, frac, lim_low, mcell, mpara, nary, paren, r, seq, sub,
                  subsup, sup, txt)


def algo_section(doc, sp, bullet, para):
    # 常用记号
    xk, dk, ak, ck = sub("x", "k"), sub("d", "k"), sub("a", "k"), sub("cap", "k")
    ek, Uk, dUk = sub("e", "k"), sub("U", "k"), seq("Δ", sub("U", "k"))
    tk, vk, Tmax = sub("t", "k"), sub("v", "k"), sub("T", "max")
    Cv, Uv, re_, be = sub("C", "v"), sub("U", "v"), sub("r", "e"), sub("β", "e")
    sum_k = lambda body: nary("∑", "k", None, body)
    sum_e = lambda low, body: nary("∑", low, None, body)

    doc.add_heading("三、算法原理", 1)

    # ---------- 3.1 符号 ----------
    doc.add_heading("3.1 符号说明", 2)
    syms = [
        ([r("D")], "业务包大小（bit），HC 为 500 Mbit"),
        ([r("ω")], "每 bit 计算量（次运算/bit）"),
        ([r("ρ")], "压缩比，计算后数据量为 ", [r("ρD")]),
        ([Cv, "，", Uv], "节点 v 的总算力、当前利用率"),
        ([re_], "链路 e 的当前速率"),
        ([r("η"), "，", be], "每次运算能耗；链路 e 的每 bit 传输能耗"),
        ([r("A")], "拆分点（接入卫星）"),
        ([xk, "，", vk], "第 k 个子包分到的比例及其算力节点"),
        ([dk, "，", ak], "子包到达时间的固定部分、比例部分系数"),
        ([ck], "资源与带宽允许的最大比例"),
        ([Tmax], "业务时延预算，HC 为 200 ms"),
        ([ek], "单位比例的能耗（计算 + 星间传输 + 后段传输）"),
        ([Uk, "，", dUk], "节点当前利用率；本任务整包放入带来的利用率增量"),
    ]
    t = doc.add_table(rows=1, cols=2)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for c, h in zip(t.rows[0].cells, ["符号", "含义"]):
        c.text = ""
        c.paragraphs[0].add_run(h).bold = True
    for s in syms:
        cells = t.add_row().cells
        mcell(cells[0], s[0])
        mcell(cells[1], [s[1]] + (s[2] if len(s) > 2 else []))
    for row in t.rows:
        row.cells[0].width, row.cells[1].width = Cm(3.5), Cm(11)
        for c in row.cells:
            for p in c.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(9)
    doc.add_paragraph()

    # ---------- 3.2 时延与能耗模型 ----------
    doc.add_heading("3.2 时延与能耗模型", 2)
    para(doc, "不拆分时，数据从源终端上行到卫星，经星间链路送到算力节点，计算、压缩后再经星间链路和下行链路送到目的终端。"
              "端到端时延为")
    eq(doc, seq(r("T"), r("="), sub("T", txt("前段传播")), r("+"), sub("T", txt("前段传输")), r("+"),
                sub("T", txt("计算")), r("+"), sub("T", txt("后段传播")), r("+"), sub("T", txt("后段传输"))), "(1)")
    mpara(doc, ["传播时延是路径上各链路传播时延之和。传输按直通转发计算，取路径上最慢一跳：前段传送整包 ",
                r("D"), "，后段传送压缩后的 ", r("ρD"), "："])
    eq(doc, seq(sub("T", txt("前段传输")), r("="),
                frac(r("D"), lim_low("min", seq("e", "∈", sub("P", txt("前"))), re_)), r(",   "),
                sub("T", txt("后段传输")), r("="),
                frac(r("ρD"), lim_low("min", seq("e", "∈", sub("P", txt("后"))), re_))), "(2)")
    mpara(doc, ["计算时延由固定开销和与数据量成正比的部分组成，后者乘以排队放大因子 ",
                frac(r("1"), seq(r("1"), r("−"), Uv)), "，节点越忙计算越慢："])
    eq(doc, seq(sub("T", txt("计算")), r("="), sub("t", "fix"), r("+"),
                frac(r("Dω"), Cv), r("·"), frac(r("1"), seq(r("1"), r("−"), Uv))), "(3)")
    para(doc, "能耗为计算能耗与各链路传输能耗之和，计算能耗对所有卫星相同：")
    eq(doc, seq(r("E"), r("="), r("η"), r("Dω"), r("+"),
                sum_e(seq("e", "∈", r("P")), seq(be, r("·"), sub("b", "e")))), "(4)")
    mpara(doc, ["其中 ", sub("b", "e"), " 是经过链路 ", r("e"), " 的比特数。"
                "所有算法共用同一套硬约束校验：到每个目的的时延不超过 ", Tmax,
                "，累计丢包率不超过预算，链路剩余带宽、节点剩余算力和功率都要够用。"])

    # ---------- 3.3 拆分规则 ----------
    doc.add_heading("3.3 星上拆分规则与子包到达时间", 2)
    bullet(doc, "终端没有算力，数据包必须整包上行到一颗接入卫星 A，在 A 上拆分。")
    mpara(doc, ["子包 ", r("k"), " 分到比例 ", xk, "，经星间链路送到算力节点 ", vk,
                " 计算，再分别下行到目的终端汇合；整包时延取最晚到达的子包。只有拆分后比不拆分更好才拆，否则退回最优单节点。"],
          style="List Bullet")
    para(doc, "子包的到达时间可以写成固定部分加比例部分：")
    eq(doc, seq(tk, r("="), dk, r("+"), ak, xk, r(",   "), sum_k(xk), r("="), r("1"), r(",   "),
                r("0"), r("≤"), xk, r("≤"), ck), "(5)")
    mpara(doc, ["其中 ", dk, " = 上行传播 + 整包上行传输 + 拆分开销 + 星间传播 + 固定处理 + 后段传播，与分多少无关；",
                ak, " = 整包星间传输 + 整包计算时延 + 整包后段传输，乘以 ", xk,
                " 后就是这一份的可变时延。到达时间对 ", xk, " 是线性的，这是 S6、S7 能快速求解的基础。"])

    # ---------- 3.4 候选 ----------
    doc.add_heading("3.4 候选生成", 2)
    mpara(doc, [f"先取上行最快的 {sp['max_access']} 颗覆盖卫星作为候选拆分点 A。对每个 A，从 A 出发、并从各目的终端反向各做一次 "
                "Dijkstra，边权为 ", seq(r("传播时延", plain=True), r("+"), frac(r("比特数", plain=True), re_)),
                "，按综合距离取最近的 40 个算力节点作为候选，逐个算出 ", dk, "、", ak, "、", ck, "。三种策略共用这一步。"])

    # ---------- 3.5 四种算法 ----------
    doc.add_heading("3.5 四种算法", 2)
    rows = [
        ("S0 BFS", "从源按跳数由近到远尝试有算力的卫星，取第一个满足全部约束的；不看时延和能耗，也不区分策略", "否"),
        ("最优单节点", "在候选中按当前策略挑最好的一颗：时延最小 / 能耗最低 / 放入后利用率最低。实现上是 S6 设 max_splits = 1", "否"),
        ("S6 注水法", "闭式或贪心规则直接算出每份比例；子包不共用星间链路，最多 5 份", "是"),
        ("S7 分段线性规划", "线性规划精确求解比例；允许子包共用链路，并精确计入共用链路上的串行传输", "是"),
    ]
    t = doc.add_table(rows=1, cols=3)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for c, h in zip(t.rows[0].cells, ["算法", "思路", "是否拆分"]):
        c.text = ""
        c.paragraphs[0].add_run(h).bold = True
    for row in rows:
        cells = t.add_row().cells
        for c, v in zip(cells, row):
            c.text = v
    for row in t.rows:
        for c, w in zip(row.cells, (3.0, 11.2, 2.3)):
            c.width = Cm(w)
            for p in c.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(9)
    doc.add_paragraph()

    # ---------- 3.6 S6 ----------
    doc.add_heading("3.6 S6 注水法", 2)
    mpara(doc, ["为了让各子包互不影响，A 的每条出发星间链路只保留 ", dk,
                " 最小的一个候选。A 只有 4 条星间链路，加上 A 自己，S6 最多拆成 5 份。三种策略下“每份分多少”的规则如下。"])

    mpara(doc, [("b", "时延最小：等完成时间注水。"), "目标是最晚到达的子包尽量早，即"])
    eq(doc, seq(lim_low("min", r("x"), lim_low("max", r("k"), paren(dk, r("+"), ak, xk)))), "(6)")
    mpara(doc, ["最优解的性质是：所有分到数据的子包同时到达，设这个时刻为 ", r("τ"), "，于是"])
    eq(doc, seq(xk, paren(r("τ")), r("="), r("min"), paren(ck, r(", "),
                r("max"), paren(r("0"), r(", "), frac(seq(r("τ"), r("−"), dk), ak)), beg="{", end="}"),
                r(",   "), sum_k(seq(xk, paren(r("τ")))), r("="), r("1")), "(7)")
    mpara(doc, [sum_k(seq(xk, paren(r("τ")))), " 是 ", r("τ"), " 的分段线性递增函数。把所有 ", dk, " 和 ",
                seq(dk, r("+"), ak, ck), " 作为断点排序，扫描一遍、在断点间线性插值，就能找到满足式 (7) 的 ", r("τ"),
                "。", seq(dk, r("≥"), r("τ")), " 的候选分不到数据，所以用几颗星、拆几份由算法自己决定，复杂度为 ",
                seq(r("O"), paren(r("n log n"))), "。可以把它想成往一排底部高度为 ", dk, "、宽度为 ",
                frac(r("1"), ak), " 的容器里倒水，水面高度就是 ", r("τ"), "。"])

    mpara(doc, [("b", "能耗最小：按单位能耗贪心。"), "上行必须整包发送，其能耗与怎么拆无关，因此目标为"])
    eq(doc, seq(lim_low("min", r("x"), seq(sub("E", txt("上行")), r("+"), sum_k(seq(ek, xk)))),
                r(",   "), txt("s.t.  "), dk, r("+"), ak, xk, r("≤"), Tmax), "(8)")
    mpara(doc, ["目标对 ", xk, " 是线性的，最优解就是按 ", ek, " 从低到高逐个把候选填满，每个候选最多填到"])
    eq(doc, seq(sub(bar(r("x")), "k"), r("="), r("min"),
                paren(ck, r(", "), frac(seq(Tmax, r("−"), dk), ak))), "(9)")
    para(doc, "由于各卫星每次运算能耗 η 相同，拆开后计算能耗不变，传输能耗只会增加，所以一个节点装得下就不拆。")

    mpara(doc, [("b", "负载均衡：对利用率注水。"), "目标是本任务用到的节点中，加入本任务后最大的利用率最小："])
    eq(doc, seq(lim_low("min", r("x"), lim_low("max", seq(r("k"), r(":"), xk, r(">"), r("0")),
                                                   paren(Uk, r("+"), dUk, xk))),
                r(",   "), txt("s.t.  "), xk, r("≤"), sub(bar(r("x")), "k")), "(10)")
    mpara(doc, ["它与式 (6) 结构相同，只是把“起始水位 ", dk, "、每单位比例抬高 ", ak, "”换成“当前利用率 ", Uk,
                "、利用率增量 ", dUk, "”，用同一个注水函数求解：先填最空的节点，填到和第二空的一样忙，再一起往上填。"
                "这里时延不再是目标，而是式 (9) 中的上限约束。"])
    mpara(doc, ["解出比例后，用精确模型核算一次（包括子包共用下行链路的情况）。不满足约束就去掉 ", dk,
                " 最大的子包重解，最后与该策略下的最优单节点比较，取更好的方案。"])

    # ---------- 3.7 S7 ----------
    doc.add_heading("3.7 S7 分段线性规划", 2)
    para(doc, "S6 的近似在于不让子包共用链路。S7 显式建模共用：同一条链路上各子包的比特数相加后按链路速率串行发送，"
              "与精确模型口径一致，因此可以拆得更细。以时延最小为例，对每个拆分点 A 求解：")
    bits = lambda: seq(sum_e("i", seq(sub("x", "i"), sub("b", seq("i", ",", "e")))))
    eq(doc, eqarr(
        seq(lim_low("min", seq(r("x"), r(","), r("u"), r(","), r("w"), r(","), r("τ")), r("τ"))),
        seq(txt("s.t.  "), sum_k(xk), r("="), r("1"), r(",   "), r("0"), r("≤"), xk, r("≤"), ck),
        seq(sub("u", "k"), r("≥"), frac(bits(), re_), r(",   "), r("∀"), r("e"), r("∈"),
            sub("P", seq("A", "→", vk))),
        seq(sub("w", seq("k", "j")), r("≥"), frac(bits(), re_), r(",   "), r("∀"), r("e"), r("∈"),
            sub("P", seq(vk, "→", "j"))),
        seq(sub("d", seq("k", "j")), r("+"), sub("c", "k"), xk, r("+"), sub("u", "k"), r("+"),
            sub("w", seq("k", "j")), r("≤"), r("τ"), r(",   "), r("∀"), r("k"), r(","), r("j")),
        seq(sum_e("i", seq(sub("x", "i"), sub("g", seq("i", ",", "e")))), r("≤"), sub("R", "e"), r(",   "),
            r("∀"), r("e")),
    ), "(11)")
    mpara(doc, ["其中 ", sub("b", seq("i", ",", "e")), " 是子包 ", r("i"), " 整包经过链路 ", r("e"), " 的比特数，",
                sub("u", "k"), "、", sub("w", seq("k", "j")), " 分别是子包 ", r("k"),
                " 在星间段、到目的 ", r("j"), " 的后段上的传输时延上界，", sub("d", seq("k", "j")),
                " 为固定时延，", sub("c", "k"), " 为整包计算时延，", sub("g", seq("i", ",", "e")), "、",
                sub("R", "e"), " 为带宽需求与剩余带宽。"])
    mpara(doc, ["候选按 ", dk, " 从小到大排序，第 ", r("m"), " 段只让前 ", r("m"), " 个候选参与；当最优 ",
                seq(r("τ"), r("≤"), sub("d", seq("m", "+", "1"))),
                " 时，后面的候选不可能再改善结果，停止加段。线性规划的最优解常常不唯一，"
                "求出解后逐个去掉比例最小的子包重解，只要 ", r("τ"), " 不变差就接受，避免多余的子包。"])
    mpara(doc, ["能耗最小和负载均衡沿用式 (11) 的约束，只换目标，并把 ", r("τ"), " 换成预算 ", Tmax, "："])
    eq(doc, eqarr(
        seq(txt("能耗最小：  "), lim_low("min", r("x"), sum_k(seq(ek, xk)))),
        seq(txt("负载均衡：  "), lim_low("min", r("x"), r("λ")), r(",   "), txt("s.t.  "),
            Uk, r("+"), dUk, xk, r("≤"), r("λ"), r(",   "), r("∀"), r("k")),
    ), "(12)")
    mpara(doc, ["前者候选按 ", ek, " 升序加入，后者按当前利用率 ", Uk,
                " 升序加入。求解器为 scipy 的 HiGHS；线性规划不含丢包，由最后的精确校验兜底。"])
