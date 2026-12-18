"""在 python-docx 中写 Word 原生公式(OMML)。

用法: 以函数组合表达式,例如 frac(sub("D"), "r") ;字符串自动变为公式文字。
  eq(doc, expr)            独立成行的居中公式
  mpara(doc, [文字, 公式, 文字...])   正文中夹行内公式
  mcell(cell, [...])       表格单元格中夹行内公式
"""
from __future__ import annotations

import copy

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt


def _el(tag, *children, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn(k), str(v))
    for c in children:
        e.append(_node(c))
    return e


def _node(x):
    """字符串转为公式文字;元素一律深拷贝,使同一记号可在多处重复使用。"""
    if isinstance(x, str):
        return r(x)
    if isinstance(x, (list, tuple)):
        raise TypeError("用 seq(...) 组合多个元素")
    return copy.deepcopy(x)


def _wrap(tag, items):
    e = OxmlElement(tag)
    for c in items:
        for n in (c if isinstance(c, _Seq) else [c]):
            e.append(_node(n))
    return e


class _Seq(list):
    """多个公式元素的有序组合(不生成 XML 节点,展开到父节点中)。"""


def seq(*items):
    s = _Seq()
    for it in items:
        s.extend(it if isinstance(it, _Seq) else [it])
    return s


def r(text, plain=False):
    """公式文字。plain=True 用正体(用于中文、函数名、单位)。"""
    run = OxmlElement("m:r")
    if plain:
        rpr = OxmlElement("m:rPr")
        sty = OxmlElement("m:sty")
        sty.set(qn("m:val"), "p")
        rpr.append(sty)
        run.append(rpr)
    wrpr = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    fonts.set(qn("w:ascii"), "Cambria Math")
    fonts.set(qn("w:hAnsi"), "Cambria Math")
    fonts.set(qn("w:eastAsia"), "宋体")
    wrpr.append(fonts)
    run.append(wrpr)
    t = OxmlElement("m:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    run.append(t)
    return run


def txt(text):
    """公式中的中文说明文字(正体)。"""
    return r(text, plain=True)


def sub(base, s):
    return _el("m:sSub", _wrap("m:e", [base]), _wrap("m:sub", [s]))


def sup(base, s):
    return _el("m:sSup", _wrap("m:e", [base]), _wrap("m:sup", [s]))


def subsup(base, s, p):
    return _el("m:sSubSup", _wrap("m:e", [base]), _wrap("m:sub", [s]), _wrap("m:sup", [p]))


def frac(num, den):
    return _el("m:f", _wrap("m:num", [num]), _wrap("m:den", [den]))


def paren(*inner, beg="(", end=")"):
    d = OxmlElement("m:d")
    pr = OxmlElement("m:dPr")
    b = OxmlElement("m:begChr"); b.set(qn("m:val"), beg); pr.append(b)
    e_ = OxmlElement("m:endChr"); e_.set(qn("m:val"), end); pr.append(e_)
    d.append(pr)
    d.append(_wrap("m:e", list(inner)))
    return d


def nary(op, lower, upper, body):
    """求和等大型运算符。op 如 '∑';upper 为 None 时不显示上限。"""
    n = OxmlElement("m:nary")
    pr = OxmlElement("m:naryPr")
    c = OxmlElement("m:chr"); c.set(qn("m:val"), op); pr.append(c)
    loc = OxmlElement("m:limLoc"); loc.set(qn("m:val"), "undOvr"); pr.append(loc)
    if upper is None:
        h = OxmlElement("m:supHide"); h.set(qn("m:val"), "1"); pr.append(h)
    if lower is None:
        h = OxmlElement("m:subHide"); h.set(qn("m:val"), "1"); pr.append(h)
    n.append(pr)
    n.append(_wrap("m:sub", [lower] if lower is not None else []))
    n.append(_wrap("m:sup", [upper] if upper is not None else []))
    n.append(_wrap("m:e", [body]))
    return n


def func(name, arg):
    """函数,如 min、max(正体名称 + 参数)。"""
    return _el("m:func", _wrap("m:fName", [r(name, plain=True)]), _wrap("m:e", [arg]))


def lim_low(name, low, arg):
    """带下标的算子,如 min 下方写变量。"""
    ll = _el("m:limLow", _wrap("m:e", [r(name, plain=True)]), _wrap("m:lim", [low]))
    return _el("m:func", _wrap("m:fName", [ll]), _wrap("m:e", [arg]))


def eqarr(*rows):
    """多行对齐公式(每行在 & 处对齐,用 '&' 字符串标记对齐点)。"""
    a = OxmlElement("m:eqArr")
    for row in rows:
        a.append(_wrap("m:e", [row]))
    return a


def omath(expr):
    m = OxmlElement("m:oMath")
    for n in (expr if isinstance(expr, _Seq) else [expr]):
        m.append(_node(n))
    return m


def bar(base):
    """上划线,如 x̄。"""
    a = OxmlElement("m:acc")
    pr = OxmlElement("m:accPr")
    c = OxmlElement("m:chr"); c.set(qn("m:val"), "\u0305"); pr.append(c)
    a.append(pr)
    a.append(_wrap("m:e", [base]))
    return a


def eq(doc, expr, label=None, text_width_cm=16.6):
    """独立成行的公式:居中,右侧编号。用制表位排版,段落中只放一个 m:oMath。"""
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.shared import Cm
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.tab_stops.add_tab_stop(Cm(text_width_cm / 2), WD_TAB_ALIGNMENT.CENTER)
    pf.tab_stops.add_tab_stop(Cm(text_width_cm), WD_TAB_ALIGNMENT.RIGHT)
    pf.space_before = Pt(4)
    pf.space_after = Pt(4)
    p.add_run("\t")
    p._p.append(omath(expr))
    if label:
        p.add_run("\t" + label).font.size = Pt(10.5)
    return p


def _fill(p, parts):
    for part in parts:
        if isinstance(part, str):
            p.add_run(part)
        elif isinstance(part, tuple) and part[0] == "b":       # ("b", 文字) 加粗
            p.add_run(part[1]).bold = True
        else:
            p._p.append(omath(part))
    return p


def mpara(doc, parts, style=None):
    p = doc.add_paragraph(style=style)
    p.paragraph_format.space_after = Pt(4)
    return _fill(p, parts)


def mcell(cell, parts, size=9):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _fill(p, parts)
    for run in p.runs:
        run.font.size = Pt(size)
    return p
