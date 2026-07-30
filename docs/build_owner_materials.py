#!/usr/bin/env python3
"""Build the project owner DOCX and the editable/raster long infographic."""

from __future__ import annotations

import html
import json
import math
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_ALIGN_VERTICAL, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


DOCS = Path(__file__).resolve().parent
PROJECT_ROOT = DOCS.parent
DOCX_PATH = DOCS / "project-owner-guide.docx"
MARKDOWN_PATH = DOCS / "project-owner-guide.md"
SVG_PATH = DOCS / "industry-analysis-pipeline-long.svg"
PNG_PATH = DOCS / "industry-analysis-pipeline-long.png"
THEME_TABLE_START = "<!-- GENERATED_THEME_TABLE_START -->"
THEME_TABLE_END = "<!-- GENERATED_THEME_TABLE_END -->"

NAVY = "0B2545"
BLUE = "2E74B5"
TEAL = "1F6F78"
CYAN = "4FA3B6"
LIGHT_BLUE = "E8EEF5"
PALE_BLUE = "F3F7FB"
LIGHT_GRAY = "F2F4F7"
MID_GRAY = "D0D7E2"
DARK = "1F2937"
MUTED = "5B6573"
WHITE = "FFFFFF"
ORANGE = "E58F3C"
GREEN = "2E8B70"


def _load_json_if_present(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


REPORT_COUNT = sum(
    path.suffix.lower() in {".pdf", ".docx"}
    for path in (PROJECT_ROOT / "reports").glob("**/*")
    if path.is_file()
)
PER_REPORT_BUNDLES = [
    _load_json_if_present(path)
    for path in (PROJECT_ROOT / "work/per-report").glob("*.json")
]
METHOD_CARD_COUNT = sum(
    len((bundle.get("methods") or {}).get("cards") or [])
    for bundle in PER_REPORT_BUNDLES
)
BLUEPRINT_DATA = _load_json_if_present(
    PROJECT_ROOT / "work/cross-report/report-blueprints.json"
)
MATURITY_DATA = _load_json_if_present(
    PROJECT_ROOT / "work/cross-report/distillation-maturity.json"
)
REFERENCE_BENCHMARK = MATURITY_DATA.get("reference_benchmark") or {}
THEME_ASSETS = list(BLUEPRINT_DATA.get("themes") or [])
THEME_COUNT = len(THEME_ASSETS)
TARGET_LENGTH_MIN = min(
    (
        int((theme.get("quality_gates") or {}).get("target_length_min_chars") or 0)
        for theme in THEME_ASSETS
        if int((theme.get("quality_gates") or {}).get("target_length_min_chars") or 0) > 0
    ),
    default=0,
)
TARGET_LENGTH_MAX = max(
    (
        int((theme.get("quality_gates") or {}).get("target_length_max_chars") or 0)
        for theme in THEME_ASSETS
    ),
    default=0,
)
REPORT_COUNT_TEXT = str(REPORT_COUNT) if REPORT_COUNT else "动态"
METHOD_CARD_COUNT_TEXT = str(METHOD_CARD_COUNT) if METHOD_CARD_COUNT else "动态"
THEME_COUNT_TEXT = str(THEME_COUNT) if THEME_COUNT else "动态"
TARGET_LENGTH_TEXT = (
    f"{TARGET_LENGTH_MIN // 1000}k—{TARGET_LENGTH_MAX // 1000}k"
    if TARGET_LENGTH_MIN and TARGET_LENGTH_MAX
    else "按样本反推"
)
REFERENCE_MEDIAN_TEXT = (
    f"{int(REFERENCE_BENCHMARK.get('median_chars')):,}字 / "
    f"{int(REFERENCE_BENCHMARK.get('median_pages'))}页"
    if REFERENCE_BENCHMARK.get("median_chars")
    and REFERENCE_BENCHMARK.get("median_pages")
    else "按本轮样本统计"
)


def _theme_rows() -> list[list[str]]:
    rows: list[list[str]] = []
    for theme in THEME_ASSETS:
        gates = theme.get("quality_gates") or {}
        minimum = int(gates.get("target_length_min_chars") or 0)
        maximum = int(gates.get("target_length_max_chars") or 0)
        length = (
            f"{minimum // 1000}k—{maximum // 1000}k"
            if minimum and maximum
            else "按样本反推"
        )
        rows.append(
            [
                str(theme.get("name") or theme.get("theme_id") or "未命名主题"),
                str(theme.get("description") or "由全文方法信号和跨报告支撑确定"),
                length,
                f"{len(theme.get('outline') or [])}章",
            ]
        )
    return rows or [["由蒸馏生成", "按当前参考资料集合提炼同粒度决策主题", "按样本反推", "动态"]]


def _graphic_theme_rows() -> list[tuple[str, str, str, str, str]]:
    """Return current blueprint themes for the long graphic without fixed taxonomy."""

    accents = [BLUE, TEAL, GREEN, ORANGE, NAVY]
    rows: list[tuple[str, str, str, str, str]] = []
    for index, values in enumerate(_theme_rows(), 1):
        title, description, length, _chapter_count = values
        rows.append(
            (
                f"{index:02d}",
                title,
                description,
                f"{length} 字" if length != "按样本反推" else length,
                accents[(index - 1) % len(accents)],
            )
        )
    return rows


def sync_markdown_theme_table() -> None:
    """Keep the owner Markdown aligned with the current compiled blueprint."""

    if not MARKDOWN_PATH.is_file():
        return
    text = MARKDOWN_PATH.read_text(encoding="utf-8")
    start = text.find(THEME_TABLE_START)
    end = text.find(THEME_TABLE_END)
    if start < 0 or end < 0 or end < start:
        raise RuntimeError("Owner guide is missing generated theme table markers")
    lines = [
        THEME_TABLE_START,
        "| 主题 ID | 用户看到的方向 | 主要回答什么 | 目标篇幅 |",
        "|---|---|---|---:|",
    ]
    for theme in THEME_ASSETS:
        gates = theme.get("quality_gates") or {}
        minimum = int(gates.get("target_length_min_chars") or 0)
        maximum = int(gates.get("target_length_max_chars") or 0)
        length = (
            f"{minimum:,}—{maximum:,} 字"
            if minimum and maximum
            else "按样本反推"
        )
        decision = str(
            (theme.get("scope_boundary") or {}).get("primary_decision_task")
            or theme.get("description")
            or "由章节蓝图规定"
        ).replace("|", "｜")
        theme_id = str(theme.get("theme_id") or "未命名").replace("|", "｜")
        name = str(theme.get("name") or "未命名主题").replace("|", "｜")
        lines.append(f"| `{theme_id}` | {name} | {decision} | {length} |")
    if not THEME_ASSETS:
        lines.append("| `pending` | 等待蒸馏 | 由当前参考报告集合生成 | 按样本反推 |")
    lines.append(THEME_TABLE_END)
    replacement = "\n".join(lines)
    updated = text[:start] + replacement + text[end + len(THEME_TABLE_END):]
    MARKDOWN_PATH.write_text(updated, encoding="utf-8")


def _rgb(hex_value: str) -> RGBColor:
    return RGBColor.from_string(hex_value)


def _set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def _set_cell_margins(cell, top=80, start=90, bottom=80, end=90) -> None:
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for m, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{m}"))
        if node is None:
            node = OxmlElement(f"w:{m}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def _set_cell_border(cell, color=MID_GRAY, size="6") -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    borders = tc_pr.first_child_found_in("w:tcBorders")
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tc_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = f"w:{edge}"
        node = borders.find(qn(tag))
        if node is None:
            node = OxmlElement(tag)
            borders.append(node)
        node.set(qn("w:val"), "single")
        node.set(qn("w:sz"), size)
        node.set(qn("w:color"), color)


def _set_table_geometry(table, widths_in: list[float]) -> None:
    table.autofit = False
    table.allow_autofit = False
    total = int(sum(widths_in) * 1440)
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(total))
    tbl_w.set(qn("w:type"), "dxa")

    grid = table._tbl.tblGrid
    for child in list(grid):
        grid.remove(child)
    for width in widths_in:
        col = OxmlElement("w:gridCol")
        col.set(qn("w:w"), str(int(width * 1440)))
        grid.append(col)

    for row in table.rows:
        tr_pr = row._tr.get_or_add_trPr()
        cant_split = OxmlElement("w:cantSplit")
        tr_pr.append(cant_split)
        for index, cell in enumerate(row.cells):
            width = int(widths_in[index] * 1440)
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_w = tc_pr.find(qn("w:tcW"))
            if tc_w is None:
                tc_w = OxmlElement("w:tcW")
                tc_pr.append(tc_w)
            tc_w.set(qn("w:w"), str(width))
            tc_w.set(qn("w:type"), "dxa")
            cell.width = Inches(widths_in[index])
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            _set_cell_margins(cell)
            _set_cell_border(cell)


def _repeat_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def _set_repeat_table_header(table) -> None:
    if table.rows:
        _repeat_header(table.rows[0])


def _set_font(run, size=None, bold=None, color=None, latin="Calibri", east_asia="PingFang SC") -> None:
    run.font.name = latin
    run._element.rPr.rFonts.set(qn("w:eastAsia"), east_asia)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = _rgb(color)


def _field(paragraph, instruction: str) -> None:
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    placeholder = OxmlElement("w:t")
    placeholder.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instr, separate, placeholder, end])


def _add_page_number(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = paragraph.add_run("INDUSTRY ANALYSIS  ·  ")
    _set_font(run, size=8, color=MUTED)
    _field(paragraph, "PAGE")
    run = paragraph.add_run(" / ")
    _set_font(run, size=8, color=MUTED)
    _field(paragraph, "NUMPAGES")


def _add_numbering_definitions(document: Document) -> tuple[int, int]:
    numbering = document.part.numbering_part.element
    existing_abs = [int(x.get(qn("w:abstractNumId"))) for x in numbering.findall(qn("w:abstractNum"))]
    existing_num = [int(x.get(qn("w:numId"))) for x in numbering.findall(qn("w:num"))]
    abs_base = max(existing_abs or [0]) + 10
    num_base = max(existing_num or [0]) + 10

    def add_abstract(abs_id: int, fmt: str, level_text: str, left: int, hanging: int) -> None:
        abstract = OxmlElement("w:abstractNum")
        abstract.set(qn("w:abstractNumId"), str(abs_id))
        multi = OxmlElement("w:multiLevelType")
        multi.set(qn("w:val"), "singleLevel")
        abstract.append(multi)
        lvl = OxmlElement("w:lvl")
        lvl.set(qn("w:ilvl"), "0")
        start = OxmlElement("w:start")
        start.set(qn("w:val"), "1")
        lvl.append(start)
        num_fmt = OxmlElement("w:numFmt")
        num_fmt.set(qn("w:val"), fmt)
        lvl.append(num_fmt)
        lvl_text = OxmlElement("w:lvlText")
        lvl_text.set(qn("w:val"), level_text)
        lvl.append(lvl_text)
        jc = OxmlElement("w:lvlJc")
        jc.set(qn("w:val"), "left")
        lvl.append(jc)
        p_pr = OxmlElement("w:pPr")
        tabs = OxmlElement("w:tabs")
        tab = OxmlElement("w:tab")
        tab.set(qn("w:val"), "num")
        tab.set(qn("w:pos"), str(left))
        tabs.append(tab)
        p_pr.append(tabs)
        ind = OxmlElement("w:ind")
        ind.set(qn("w:left"), str(left))
        ind.set(qn("w:hanging"), str(hanging))
        p_pr.append(ind)
        lvl.append(p_pr)
        abstract.append(lvl)
        numbering.append(abstract)

    def add_num(num_id: int, abs_id: int) -> None:
        num = OxmlElement("w:num")
        num.set(qn("w:numId"), str(num_id))
        abstract_id = OxmlElement("w:abstractNumId")
        abstract_id.set(qn("w:val"), str(abs_id))
        num.append(abstract_id)
        numbering.append(num)

    add_abstract(abs_base, "bullet", "•", 540, 280)
    add_num(num_base, abs_base)
    add_abstract(abs_base + 1, "decimal", "%1.", 540, 280)
    add_num(num_base + 1, abs_base + 1)
    return num_base, num_base + 1


def _apply_numbering(paragraph, num_id: int) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    num_pr = p_pr.find(qn("w:numPr"))
    if num_pr is None:
        num_pr = OxmlElement("w:numPr")
        p_pr.append(num_pr)
    ilvl = OxmlElement("w:ilvl")
    ilvl.set(qn("w:val"), "0")
    num_id_el = OxmlElement("w:numId")
    num_id_el.set(qn("w:val"), str(num_id))
    num_pr.extend([ilvl, num_id_el])


class GuideBuilder:
    def __init__(self) -> None:
        self.doc = Document()
        self.bullet_id = 0
        self.number_id = 0
        self._configure()

    def _configure(self) -> None:
        doc = self.doc
        section = doc.sections[0]
        section.page_width = Inches(8.5)
        section.page_height = Inches(11)
        section.top_margin = Inches(0.78)
        section.bottom_margin = Inches(0.72)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)
        section.header_distance = Inches(0.35)
        section.footer_distance = Inches(0.35)

        styles = doc.styles
        normal = styles["Normal"]
        normal.font.name = "Calibri"
        normal._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        normal.font.size = Pt(10.5)
        normal.font.color.rgb = _rgb(DARK)
        normal.paragraph_format.space_after = Pt(5)
        normal.paragraph_format.line_spacing = 1.15

        h1 = styles["Heading 1"]
        h1.font.name = "Calibri"
        h1._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        h1.font.size = Pt(16)
        h1.font.bold = True
        h1.font.color.rgb = _rgb(NAVY)
        h1.paragraph_format.space_before = Pt(0)
        h1.paragraph_format.space_after = Pt(8)
        h1.paragraph_format.keep_with_next = True

        h2 = styles["Heading 2"]
        h2.font.name = "Calibri"
        h2._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        h2.font.size = Pt(13)
        h2.font.bold = True
        h2.font.color.rgb = _rgb(BLUE)
        h2.paragraph_format.space_before = Pt(8)
        h2.paragraph_format.space_after = Pt(5)
        h2.paragraph_format.keep_with_next = True

        h3 = styles["Heading 3"]
        h3.font.name = "Calibri"
        h3._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        h3.font.size = Pt(11)
        h3.font.bold = True
        h3.font.color.rgb = _rgb(TEAL)
        h3.paragraph_format.space_before = Pt(6)
        h3.paragraph_format.space_after = Pt(3)
        h3.paragraph_format.keep_with_next = True

        for style_name in ("Caption", "Intense Quote"):
            if style_name in styles:
                style = styles[style_name]
                style.font.name = "Calibri"
                style._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")

        if "Owner Label" not in styles:
            style = styles.add_style("Owner Label", WD_STYLE_TYPE.PARAGRAPH)
        else:
            style = styles["Owner Label"]
        style.font.name = "Calibri"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        style.font.size = Pt(8.5)
        style.font.bold = True
        style.font.color.rgb = _rgb(TEAL)
        style.paragraph_format.space_after = Pt(2)
        style.paragraph_format.keep_with_next = True

        self.bullet_id, self.number_id = _add_numbering_definitions(doc)
        self._configure_header_footer(section)
        settings = doc.settings._element
        update_fields = settings.find(qn("w:updateFields"))
        if update_fields is None:
            update_fields = OxmlElement("w:updateFields")
            settings.append(update_fields)
        update_fields.set(qn("w:val"), "true")

        props = doc.core_properties
        props.title = "Industry Analysis 项目 Owner 讲解手册"
        props.subject = "从多篇参考报告到可运行的存储行业研究报告 Skill"
        props.author = "Industry Analysis Project"
        props.keywords = "industry analysis, skill distillation, IntelligentOffice, owner guide"

    def _configure_header_footer(self, section) -> None:
        header = section.header
        p = header.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.space_after = Pt(0)
        run = p.add_run("INDUSTRY ANALYSIS  /  OWNER GUIDE")
        _set_font(run, size=8, bold=True, color=NAVY)
        p_pr = p._p.get_or_add_pPr()
        borders = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "8")
        bottom.set(qn("w:space"), "4")
        bottom.set(qn("w:color"), BLUE)
        borders.append(bottom)
        p_pr.append(borders)

        footer = section.footer
        _add_page_number(footer.paragraphs[0])

    def page_break(self) -> None:
        # Use a real next-page section break instead of a run-level page break.
        # This is rendered consistently by Word, Pages and macOS Quick Look.
        section = self.doc.add_section(WD_SECTION.NEW_PAGE)
        section.page_width = Inches(8.5)
        section.page_height = Inches(11)
        section.top_margin = Inches(0.78)
        section.bottom_margin = Inches(0.72)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)
        section.header_distance = Inches(0.35)
        section.footer_distance = Inches(0.35)
        section.different_first_page_header_footer = False

    def heading(self, text: str, level=1, kicker: str | None = None) -> None:
        if kicker:
            self.doc.add_paragraph(kicker.upper(), style="Owner Label")
        self.doc.add_heading(text, level=level)

    def paragraph(self, text: str, bold_prefix: str | None = None, color=None) -> None:
        p = self.doc.add_paragraph()
        if bold_prefix and text.startswith(bold_prefix):
            r = p.add_run(bold_prefix)
            _set_font(r, bold=True, color=NAVY)
            r = p.add_run(text[len(bold_prefix):])
            _set_font(r, color=color or DARK)
        else:
            r = p.add_run(text)
            _set_font(r, color=color or DARK)

    def bullet(self, text: str) -> None:
        p = self.doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        _apply_numbering(p, self.bullet_id)
        r = p.add_run(text)
        _set_font(r, size=10)

    def numbered(self, text: str) -> None:
        p = self.doc.add_paragraph()
        p.paragraph_format.space_after = Pt(3)
        _apply_numbering(p, self.number_id)
        r = p.add_run(text)
        _set_font(r, size=10)

    def callout(self, title: str, body: str, accent=TEAL) -> None:
        table = self.doc.add_table(rows=1, cols=1)
        _set_table_geometry(table, [6.5])
        cell = table.cell(0, 0)
        _set_cell_shading(cell, PALE_BLUE)
        _set_cell_border(cell, accent, "10")
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(3)
        r = p.add_run(title)
        _set_font(r, size=10, bold=True, color=accent)
        p = cell.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(body)
        _set_font(r, size=9.5, color=DARK)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(0)

    def metric_row(self, metrics: list[tuple[str, str, str]]) -> None:
        widths = [6.5 / len(metrics)] * len(metrics)
        table = self.doc.add_table(rows=1, cols=len(metrics))
        _set_table_geometry(table, widths)
        for i, (number, label, note) in enumerate(metrics):
            cell = table.cell(0, i)
            _set_cell_shading(cell, LIGHT_BLUE if i % 2 == 0 else PALE_BLUE)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(number)
            _set_font(r, size=18, bold=True, color=BLUE)
            p = cell.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(1)
            r = p.add_run(label)
            _set_font(r, size=9, bold=True, color=NAVY)
            p = cell.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(note)
            _set_font(r, size=7.5, color=MUTED)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(0)

    def table(self, headers: list[str], rows: list[list[str]], widths: list[float], font_size=8.6) -> None:
        table = self.doc.add_table(rows=1, cols=len(headers))
        _set_table_geometry(table, widths)
        _set_repeat_table_header(table)
        for i, header in enumerate(headers):
            cell = table.rows[0].cells[i]
            _set_cell_shading(cell, NAVY)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(header)
            _set_font(r, size=font_size, bold=True, color=WHITE)
        for row_index, values in enumerate(rows):
            cells = table.add_row().cells
            for i, value in enumerate(values):
                if row_index % 2:
                    _set_cell_shading(cells[i], LIGHT_GRAY)
                p = cells[i].paragraphs[0]
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.line_spacing = 1.05
                r = p.add_run(value)
                _set_font(r, size=font_size, color=DARK)
                if i == 0:
                    r.bold = True
                    r.font.color.rgb = _rgb(NAVY)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(0)

    def cover(self) -> None:
        section = self.doc.sections[0]
        section.different_first_page_header_footer = True
        section.first_page_header.is_linked_to_previous = False
        section.first_page_footer.is_linked_to_previous = False
        section.first_page_header.paragraphs[0].clear()
        section.first_page_footer.paragraphs[0].clear()

        p = self.doc.add_paragraph()
        p.paragraph_format.space_before = Pt(54)
        p.paragraph_format.space_after = Pt(12)
        run = p.add_run("OWNER GUIDE  /  v1.2")
        _set_font(run, size=10, bold=True, color=TEAL)

        p = self.doc.add_paragraph()
        p.paragraph_format.space_after = Pt(10)
        run = p.add_run("Industry Analysis")
        _set_font(run, size=30, bold=True, color=NAVY)
        p = self.doc.add_paragraph()
        p.paragraph_format.space_after = Pt(18)
        run = p.add_run("项目 Owner 讲解手册")
        _set_font(run, size=25, bold=True, color=BLUE)

        p = self.doc.add_paragraph()
        p.paragraph_format.space_after = Pt(30)
        run = p.add_run(
            f"从多篇参考报告到可运行的存储行业研究报告 Skill（当前批次 {REPORT_COUNT_TEXT} 份）"
        )
        _set_font(run, size=13, color=MUTED)

        table = self.doc.add_table(rows=1, cols=1)
        _set_table_geometry(table, [6.5])
        cell = table.cell(0, 0)
        _set_cell_shading(cell, NAVY)
        _set_cell_border(cell, NAVY, "8")
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(8)
        r = p.add_run("OWNER 的一句话")
        _set_font(r, size=9, bold=True, color="8FD3DE")
        p = cell.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.2
        r = p.add_run(
            "项目把专业报告中的研究主题、问题树、章节职责、分析方法、证据要求和质量标准蒸馏成结构化资产；运行时再以主题蓝图、数据工具和质量门禁约束 Agent，只交付完整、可用的行业报告正文。"
        )
        _set_font(r, size=12, bold=True, color=WHITE)

        p = self.doc.add_paragraph()
        p.paragraph_format.space_before = Pt(42)
        p.paragraph_format.space_after = Pt(4)
        r = p.add_run("适用对象")
        _set_font(r, size=8.5, bold=True, color=TEAL)
        p = self.doc.add_paragraph()
        p.paragraph_format.space_after = Pt(18)
        r = p.add_run("产品 · 研发 · 算法 · 研究 · 测试 · 管理人员")
        _set_font(r, size=11, color=DARK)
        p = self.doc.add_paragraph()
        r = p.add_run("2026-07-30  ·  industry_analysis")
        _set_font(r, size=9, color=MUTED)

    def build(self) -> None:
        self.cover()

        self.page_break()
        self.heading("一页讲清项目", kicker="01 · Executive Brief")
        self.callout(
            "项目定位",
            "这不是一个超长 Prompt，而是一条“参考报告 → 方法资产 → 可移植 Skill → 运行时证据 → 完整报告”的工程化闭环。",
        )
        self.metric_row([
            (REPORT_COUNT_TEXT, "当前报告", "数量可扩展"),
            (METHOD_CARD_COUNT_TEXT, "方法卡", "由本轮产物读取"),
            (THEME_COUNT_TEXT, "主题蓝图", "同粒度决策视角"),
            (TARGET_LENGTH_TEXT, "目标正文", "参考篇幅折算"),
        ])
        self.paragraph(
            f"本轮参考集合中位篇幅：{REFERENCE_MEDIAN_TEXT}；样本数量、主题数量和篇幅门槛均从当前产物读取，不是代码常量。",
            color=MUTED,
        )
        self.heading("为什么要做", level=2)
        for item in [
            "通用模型常退化为“周期—供需—建议”三段式，缺少成熟报告的目录、研究方法和多维论证。",
            "工具取得的数据容易停留在罗列层，不能自然转化为章节判断、表格、测算和风险边界。",
            "过去默认 2,500—4,000 字，远低于专业参考报告的真实篇幅和目录成熟度。",
        ]:
            self.bullet(item)
        self.heading("两套系统、一个闭环", level=2)
        self.table(
            ["系统", "发生时间", "核心职责", "主要产物"],
            [
                ["离线蒸馏", "资料变更时", "提炼怎么研究、怎么组织、怎么验收", "profile / cards / library / blueprints / Skill"],
                ["在线生成", "每次请求时", "选主题、取事实、做分析、过门禁、交付正文", "工具事件 / 证据 / 主题化报告"],
            ],
            [1.1, 1.0, 2.1, 2.3],
        )
        self.paragraph("讲解提示：先用本页建立共同语言，再进入 pipeline 细节。", color=MUTED)

        self.page_break()
        self.heading("系统边界与总体架构", kicker="02 · Architecture")
        self.heading("三类信息不能混", level=2)
        self.table(
            ["层", "回答的问题", "来源", "运行时角色"],
            [
                ["方法知识", "应该研究什么、怎么论证？", "参考报告蒸馏", "进入 Skill，不当作最新事实"],
                ["事实证据", "当前市场发生了什么？", "新闻/行情/披露工具", "支撑报告中的数字与结论"],
                ["交互事件", "Agent 正在做什么？", "流式协议", "前端显示 tool_use / tool_result"],
            ],
            [1.0, 1.8, 1.7, 2.0],
        )
        self.heading("两条链路", level=2)
        self.callout(
            "离线链路",
            "多篇 PDF/DOCX（数量可变）→ 登记去重 → 解析规范化 → 单篇画像/方法卡 → 跨报告方法库/主题蓝图 → 编译验证 → 原子发布。",
            BLUE,
        )
        self.callout(
            "在线链路",
            "用户请求 → 意图命中 → 主题澄清/路由 → 方法与蓝图预加载 → ReAct 工具取证 → 逐章检查 → final-only 正文。",
            TEAL,
        )
        self.heading("核心设计原则", level=2)
        for item in [
            "方法与事实分离：历史报告教“方法”，运行时工具给“事实”。",
            "能力契约而非工具名绑定：替换真实数据源时不重写 Skill。",
            "先结构化、后总结：中间资产可校验、可缓存、可审计。",
            "失败不覆盖稳定版本：candidate 校验后再原子发布。",
        ]:
            self.bullet(item)

        self.page_break()
        self.heading("离线蒸馏 Pipeline", kicker="03 · Offline Distillation")
        stages = [
            ["1", "预检与登记", "校验目录/Schema/LLM；按内容哈希去重", "work/registry/documents.json"],
            ["2", "解析规范化", "PDF/DOCX → span、目录层级、表格/图表、页码", "work/normalized/<id>.json"],
            ["3", "单篇画像", "全文主题、目录职责、论证流、视觉模式、篇幅", "work/per-report/<id>.json"],
            ["4", "方法卡", "分块提取分析方法并绑定 evidence_ids", "work/stage-cache/<id>/..."],
            ["5", "跨报告合成", "归一方法、骨架、推理和质量规则", "work/cross-report/method-library.json"],
            ["6", "主题蓝图", "按同粒度决策任务归类，生成章节级合同", "work/cross-report/report-blueprints.json"],
            ["7", "成熟度门禁", "检查目录、图表、方法锚点、主题边界与篇幅", "work/cross-report/distillation-maturity.json"],
            ["8", "编译与部署", "编译 Skill；精确镜像校验后原子切换并回滚", "dist/ → IntelligentOffice Skill"],
        ]
        self.table(["阶段", "名称", "做什么", "关键产物"], stages, [0.55, 1.15, 2.55, 2.25], 8.1)
        self.heading("入口与可靠性", level=2)
        self.bullet("总入口：src/industry_skill_distiller/pipeline.py::DistillationPipeline.run")
        self.bullet("解析降级：Docling → pypdf → pdftotext；失败文档进入 quarantine。")
        self.bullet("缓存失效：文件哈希之外还校验 normalized schema、parser contract 和完整规范化文档哈希。")
        self.bullet("受控并发：报告级最多 3 路并行；单篇 profile → method cards 顺序不变，合成顺序确定。")
        self.bullet("增量能力：按 provider、model、prompt、schema 和文档哈希隔离阶段缓存。")
        self.bullet("跨报告蓝图区分原始模型缓存与本地后处理缓存；目录恢复、证据对齐或门禁算法升级时，无需重复昂贵的全文模型调用。")
        self.bullet("审计能力：runs/<run_id>.json 与 work/llm-calls/<run_id>.json。")
        self.callout("Owner 关注点", "Pipeline 的价值不只在最终 SKILL.md，而在中间产物足够结构化，可以回答“这条规则来自哪里、为什么进入运行时”。")

        self.page_break()
        self.heading("蒸馏到底提取了什么", kicker="04 · Knowledge Assets")
        self.heading("单篇 report profile", level=2)
        self.table(
            ["字段组", "提取内容", "对最终报告的影响"],
            [
                ["主题与目标", "primary/secondary themes、objective、audience", "决定报告方向和读者口径"],
                ["结构", "section_roles、chapter_patterns", "保留目录和章节职责"],
                ["问题与论证", "core_questions、argument_flow", "形成问题树和证据→判断链"],
                ["展项与文风", "exhibit_patterns、visual patterns、writing_style", "约束图表、测算和成熟表达"],
                ["统计与溯源", "目录层级、视觉数量、字符数、页数、evidence_ids", "推导结构/篇幅门禁并回溯来源"],
            ],
            [1.2, 2.8, 2.5],
        )
        self.heading("跨报告资产", level=2)
        for item in [
            "Method cards：可复用的分析动作，如周期定位、量价拆分、市场空间测算和公司比较。",
            "Method library：跨报告共识、适用条件、推理模式、写作规则和能力需求。",
            "Theme blueprints：每个主题的完整目录，以及逐章问题、证据、方法和必交付结果。",
            "Quality gates：把参考报告一至三级目录、篇幅、图表、表格、定量展示和来源数量转成机器可执行门槛。",
        ]:
            self.bullet(item)
        self.callout(
            "真正影响 LLM 的机制",
            "运行时不是简单读取历史报告，而是确定性注入方法资料、唯一主题蓝图和宿主 adapter；工具 hook 与最终审计共同阻止证据或结构未齐时提前交付。",
            ORANGE,
        )
        self.paragraph("Report profile 位置：work/per-report/<document_id>.json 的 profile 字段；分阶段缓存位于 work/stage-cache/<document_id>/profile.json。", color=MUTED)

        self.page_break()
        self.heading("在线报告生成流程", kicker="05 · Runtime")
        runtime = [
            ["1", "意图命中", "IntentEngine → FINANCE.STORAGE_INDUSTRY_REPORT → Skill"],
            ["2", "主题门禁", "泛化请求返回本轮候选主题；明确方向直接路由；序号可多轮恢复"],
            ["3", "方法预加载", "宿主注入骨架、维度、来源、推理、写作和质量资料"],
            ["4", "蓝图锁定", "唯一主题的章节级交付合同高优先级注入"],
            ["5", "确定性取证", "宿主准备新闻、快照、序列、披露、计算和图表；同步证据账本与前端工具事件"],
            ["6", "分阶段生成", "按蓝图动态拆分长文批次；瞬时断流有限重试；逐项生成一至三级目录"],
            ["7", "交付门禁", "确定性补齐数据表/来源；审计结构、证据、图表、篇幅和数值"],
            ["8", "前端输出", "过程正文/推理隐藏；工具事件可见；图表走 CUSTOM；最后只发正式正文"],
        ]
        self.table(["步", "节点", "运行行为"], runtime, [0.55, 1.25, 4.7], 8.5)
        self.heading("前端事件策略", level=2)
        self.table(
            ["内容", "是否展示", "协议/处理"],
            [
                ["中间思考", "否", "storage_final_only 抑制"],
                ["过程性正文", "否", "只保留最后一轮文本"],
                ["工具调用", "是", "__TOOL_USE__ JSON 事件"],
                ["工具结果", "是", "__TOOL_RESULT__ JSON 事件"],
                ["结构化图表", "是", "industry-report-chart/v1 → CUSTOM 事件"],
                ["最终报告", "是", "最终审计通过后清洗并发送"],
            ],
            [1.4, 1.1, 4.0],
        )
        self.paragraph("主代码：intelligentoffice/src/intent/one_agent.py；主题与本地工具：intelligentoffice/src/tools/local_tools/storage_industry_report_tools.py。", color=MUTED)

        self.page_break()
        self.heading("主题化报告蓝图", kicker="06 · Topic Routing")
        self.table(["方向", "核心问题", "目标正文", "目录"], _theme_rows(), [1.65, 3.25, 1.0, 0.6], 8.0)
        self.heading("为什么必须先问主题", level=2)
        self.paragraph("多篇报告即使同属存储行业，研究目的也不相同。候选主题统一按研究视角和核心决策任务划分；单项技术、年份或头部观点通常降级为小节。主题由全文分块信号和跨报告支撑共同确认，不能只依赖标题或摘要。")
        self.heading("运行规则", level=2)
        self.numbered("用户只说“生成存储报告”：展示本轮蓝图中的候选方向并等待选择，本轮不取数。")
        self.numbered("请求带唯一方向词：直接匹配主题，不追加无意义确认。")
        self.numbered("用户回复“2/第二个”：结合历史澄清文案恢复 Skill 与主题。")
        self.numbered("多主题同时命中：不擅自合并，继续要求用户明确主线。")
        self.callout("蓝图位置", "intelligentoffice/src/tools/skills/generate-storage-industry-report/references/report-blueprints.json")

        self.page_break()
        self.heading("工具、证据与质量门禁", kicker="07 · Evidence & Quality")
        self.table(
            ["能力", "本机工具", "报告用途"],
            [
                ["industry_news.search", "industry_news_search", "行业动态、技术和需求变化"],
                ["market_data.snapshot", "market_data_snapshot", "基准日指标与横向比较"],
                ["market_data.series", "market_data_series", "价格、库存、规模的趋势判断"],
                ["company_filings.search", "company_filings_search", "厂商披露、资本开支和经营变化"],
                ["calculation.evaluate", "calculation_evaluate", "增速、份额、弹性和情景计算"],
                ["report_chart.compose", "report_chart_build", "生成前端可验证渲染的结构化图表"],
            ],
            [1.9, 2.0, 2.6],
        )
        self.heading("门禁不是一句提示", level=2)
        for item in [
            "主题所需能力未齐：宿主不进入长文写作；固定证据、计算和标准图表一次准备并写入请求级账本。",
            "结构：本版主题必须完整覆盖 5 个一级章、12—15 个二级节和 4—10 个三级小节。",
            "成熟度：按主题要求 18k—37k 有效正文、至少 12 个可渲染图表、3 个表格和 15—20 条来源。",
            "证据：正文数值和图表数值均需在账本中；来源索引由宿主按实际固定数据集附加。",
            "输出：最终审计失败只给阻断提示，内部半成品不向前端展示。",
        ]:
            self.bullet(item)
        self.callout(
            "本轮真实 API 验证",
            "27,626 字；28 个工具调用事件均含参数；12 个结构化图表事件；5 章 / 12 节 / 4 个三级小节无缺失；运行错误 0；最终审计通过。",
            GREEN,
        )
        self.callout(
            "自动化回归",
            "本轮蒸馏 pipeline 45 项测试、IntelligentOffice 存储报告专项 28 项测试全部通过；测试数量仅代表当前代码快照。",
            BLUE,
        )
        self.callout(
            "当前演示边界",
            "本机新闻、行情和披露工具返回固定场景数据，适合验证交互与报告生成；生产化应保持 capability contract 不变，替换为获批真实数据适配器。",
            ORANGE,
        )

        self.page_break()
        self.heading("代码与产物地图", kicker="08 · Repository Map")
        mapping = [
            ["整体方案", "docs/storage-industry-analysis-skill-engineering-plan.md"],
            ["Pipeline 主流程", "src/industry_skill_distiller/pipeline.py"],
            ["蒸馏服务", "src/industry_skill_distiller/distill/service.py"],
            ["蒸馏 Prompt", "src/industry_skill_distiller/distill/prompts.py"],
            ["数据 Schema", "schemas/*.json"],
            ["Skill 编译", "src/industry_skill_distiller/compile/compiler.py"],
            ["Skill 原子部署", "src/industry_skill_distiller/compile/deployer.py"],
            ["能力契约", "mcp/contracts/tools.json"],
            ["可移植 Skill", "dist/generate-storage-industry-report/"],
            ["IO 内嵌 Skill", "intelligentoffice/src/tools/skills/generate-storage-industry-report/"],
            ["IO 运行适配", "intelligentoffice/src/tools/runtime-adapters/generate-storage-industry-report.md"],
            ["主题与本地工具", "intelligentoffice/src/tools/local_tools/storage_industry_report_tools.py"],
            ["Agent 主链路", "intelligentoffice/src/intent/one_agent.py"],
        ]
        self.table(["想找什么", "文件位置"], mapping, [1.65, 4.85], 8.2)
        self.heading("审计链", level=2)
        self.callout(
            "从来源到运行时",
            "reports/<source.pdf> → registry → normalized/<id>.json → per-report/<id>.json → cross-report/*.json → dist/.../references → IntelligentOffice 内嵌 Skill。",
            BLUE,
        )
        self.paragraph("LLM 调用记录：work/llm-calls/<run_id>.json；完整运行状态：runs/<run_id>.json。", color=MUTED)

        self.page_break()
        self.heading("Owner 运行与演示手册", kicker="09 · Runbook")
        self.heading("离线工程验证", level=2)
        self.callout("命令", "PYTHONPATH=src ./.venv/bin/python -m unittest discover -s tests -v\nPYTHONPATH=src ./.venv/bin/python -m industry_skill_distiller demo --workspace /tmp/industry-skill-demo", BLUE)
        self.heading("重新蒸馏", level=2)
        self.numbered("把参考 PDF/DOCX 放入 reports/。")
        self.numbered("调整 config/pipeline.example.json，并通过环境变量设置内部 LLM 网关信息。")
        self.numbered("执行 PYTHONPATH=src ./.venv/bin/python -m industry_skill_distiller run --config config/pipeline.example.json。")
        self.numbered("检查 runs、work/cross-report 和 dist 产物；门禁通过后由部署器原子同步到 IntelligentOffice。")
        self.heading("演示服务", level=2)
        self.callout("启动", "cd intelligentoffice\n./.venv/bin/python server.py\n默认监听 http://127.0.0.1:9000，API 文档通常位于 /docs。", TEAL)
        self.heading("推荐演示脚本", level=2)
        self.numbered("输入“帮我生成一份存储报告”，展示主题澄清且没有工具调用。")
        self.numbered("回复任一候选序号，或直接点名当前蓝图中的某个方向，展示主题被锁定。")
        self.numbered("展示前端持续收到 tool_use/tool_result，而不出现冗长中间正文。")
        self.numbered("最后展示完整目录、章节、表格、来源和风险。")

        self.page_break()
        self.heading("当前边界与产品化路线", kicker="10 · Productization")
        self.heading("当前边界", level=2)
        for item in [
            "本机数据工具是固定演示场景，不等同于生产数据源。",
            "轻量 PDF 解析对复杂表格、图片和版面语义仍有损失；高质量重蒸馏建议使用 Docling。",
            "主题范围由当前 reports/ 资料集合决定；增删样本后需要重蒸馏和评审。",
            "长报告仍可能章节不均衡，质量门禁需要配合自动评分和抽样人工复核。",
        ]:
            self.bullet(item)
        self.heading("产品化优先级", level=2)
        for item in [
            "接入获批真实数据源，保持 6 个 capability contract 稳定。",
            "增加章节覆盖率、证据覆盖率、数字一致性、来源新鲜度和篇幅合规自动评分。",
            "建立参考报告增量进入—研究复核—Skill 版本发布的治理流程。",
            "前端强化主题选择、工具状态和报告下载，持续隐藏内部提示与思考。",
            "扩展新行业时复用 pipeline，只替换 taxonomy、样本、蓝图和工具绑定。",
        ]:
            self.numbered(item)
        self.callout("Owner 决策重点", "先把真实数据适配与自动质量评分做成稳定平台能力，再扩行业；否则样本越多，评测和治理成本越难控制。", ORANGE)

        self.page_break()
        self.heading("五分钟讲解话术与 FAQ", kicker="11 · Talk Track")
        talk = [
            ["第1分钟", "问题", "通用模型会写文字，但不会自然继承专业报告的方法与成熟度。"],
            ["第2分钟", "离线", "数量可变的参考报告拆成 span、画像和方法卡，再归纳成方法库与主题蓝图。"],
            ["第3分钟", "在线", "用户先选主题，系统注入章节合同，并要求工具证据齐备。"],
            ["第4分钟", "体验", "前端看得到工具状态，看不到冗长过程；最后只有正式正文。"],
            ["第5分钟", "价值", "方法可版本化、审计和复用；真实数据源与新行业可按契约替换。"],
        ]
        self.table(["时间", "主题", "建议话术"], talk, [1.0, 0.9, 4.6], 8.4)
        self.heading("高频问题", level=2)
        faq = [
            ("为什么不直接 RAG？", "RAG 擅长找内容，不天然提炼章节职责、论证链和质量规则；本项目先显式结构化方法，再让工具提供事实。"),
            ("report profile 在哪？", "work/per-report/<document_id>.json 的 profile 字段；缓存另在 work/stage-cache/<document_id>/profile.json。"),
            ("为什么泛化请求要反问？", "同属存储行业的报告主题不同；不先选主线，就只能得到折中的万能短报告。"),
            ("为什么正文不显示 Mock？", "演示产品的输出清洗层隐藏内部场景标记；Owner、研发和测试仍需明确真实数据尚待接入。"),
            ("如何迁移到其他行业？", "保留 pipeline 和契约，替换参考报告、taxonomy、source policy、主题蓝图和工具绑定。"),
        ]
        for q, a in faq:
            self.heading(q, level=3)
            self.paragraph(a)

        self.doc.save(DOCX_PATH)


def _wrap(text: str, max_units: int) -> list[str]:
    lines: list[str] = []
    current = ""
    units = 0
    for ch in text:
        weight = 2 if ord(ch) > 127 else 1
        if units + weight > max_units and current:
            lines.append(current)
            current = ch
            units = weight
        else:
            current += ch
            units += weight
    if current:
        lines.append(current)
    return lines


def _svg_text(x, y, text, size=30, color=DARK, weight=400, anchor="start", line_height=None, max_units=None):
    lines = _wrap(text, max_units) if max_units else [text]
    line_height = line_height or int(size * 1.4)
    spans = []
    for i, line in enumerate(lines):
        dy = 0 if i == 0 else line_height
        spans.append(f'<tspan x="{x}" dy="{dy}">{html.escape(line)}</tspan>')
    return (
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="#{color}" '
        f'font-size="{size}" font-weight="{weight}">{"".join(spans)}</text>'
    )


def _svg_round_rect(x, y, w, h, fill, stroke="none", radius=26, stroke_width=2):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="#{fill}" stroke="#{stroke}" stroke-width="{stroke_width}"/>' if stroke != "none" else f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="#{fill}"/>'


def build_svg() -> None:
    themes = _graphic_theme_rows()
    theme_section_y = 4875
    runtime_section_y = 5055 + 175 * len(themes)
    footer_y = runtime_section_y + 1350
    width, height = 1600, footer_y + 390
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<defs><style>text{font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",Arial,sans-serif}.small{letter-spacing:1.5px}</style>',
        '<filter id="shadow" x="-10%" y="-10%" width="120%" height="130%"><feDropShadow dx="0" dy="10" stdDeviation="12" flood-color="#0B2545" flood-opacity="0.12"/></filter>',
        '<linearGradient id="hero" x1="0" x2="1"><stop offset="0" stop-color="#0B2545"/><stop offset="1" stop-color="#174B74"/></linearGradient></defs>',
        f'<rect width="{width}" height="{height}" fill="#{PALE_BLUE}"/>',
        '<rect x="0" y="0" width="1600" height="620" fill="url(#hero)"/>',
        _svg_text(110, 110, "INDUSTRY ANALYSIS · PROJECT OWNER MAP", 24, "8FD3DE", 700),
        _svg_text(110, 225, "从多篇参考报告", 64, WHITE, 700),
        _svg_text(110, 315, "到可运行的行业报告 Skill", 64, WHITE, 700),
        _svg_text(110, 405, "离线蒸馏方法，在线获取事实；用主题、证据和质量门禁约束最终输出。", 30, "D8E6F2", 400),
        _svg_round_rect(110, 485, 335, 78, TEAL),
        _svg_text(278, 536, f"{REPORT_COUNT_TEXT} 份当前报告", 26, WHITE, 700, "middle"),
        _svg_round_rect(465, 485, 300, 78, BLUE),
        _svg_text(615, 536, f"{METHOD_CARD_COUNT_TEXT} 张方法卡", 26, WHITE, 700, "middle"),
        _svg_round_rect(785, 485, 300, 78, ORANGE),
        _svg_text(935, 536, f"{THEME_COUNT_TEXT} 套主题蓝图", 26, WHITE, 700, "middle"),
        _svg_round_rect(1105, 485, 385, 78, GREEN),
        _svg_text(1298, 536, f"{TARGET_LENGTH_TEXT} 字目标正文", 25, WHITE, 700, "middle"),
    ]

    # Section 1: two systems
    parts += [
        _svg_text(110, 735, "01", 30, TEAL, 700),
        _svg_text(175, 735, "两套系统，一个闭环", 46, NAVY, 700),
        _svg_text(175, 790, "离线负责沉淀稳定方法；在线负责用当期事实完成交付。", 26, MUTED, 400),
        _svg_round_rect(110, 850, 660, 370, WHITE, MID_GRAY, 28, 2),
        _svg_text(160, 920, "A · 离线蒸馏与编译", 31, BLUE, 700),
        _svg_text(160, 975, "发生在：参考资料变化或 Skill 升级时", 23, MUTED, 400),
        _svg_text(160, 1040, "输入", 20, TEAL, 700),
        _svg_text(270, 1040, "PDF / DOCX + 配置 + Schema + 工具契约", 23, DARK, 400),
        _svg_text(160, 1100, "输出", 20, TEAL, 700),
        _svg_text(270, 1100, "方法库、主题蓝图、可移植 Skill、manifest", 23, DARK, 400),
        _svg_text(160, 1160, "目标", 20, TEAL, 700),
        _svg_text(270, 1160, "把“怎么研究”变成可审计、可复用资产", 23, DARK, 400),
        _svg_round_rect(830, 850, 660, 370, WHITE, MID_GRAY, 28, 2),
        _svg_text(880, 920, "B · 在线报告生成", 31, TEAL, 700),
        _svg_text(880, 975, "发生在：每次用户请求时", 23, MUTED, 400),
        _svg_text(880, 1040, "输入", 20, BLUE, 700),
        _svg_text(990, 1040, "用户主题 + 方法蓝图 + 运行时事实工具", 23, DARK, 400),
        _svg_text(880, 1100, "输出", 20, BLUE, 700),
        _svg_text(990, 1100, "可见工具状态 + 完整行业报告正文", 23, DARK, 400),
        _svg_text(880, 1160, "目标", 20, BLUE, 700),
        _svg_text(990, 1160, "让方法真正控制结构、证据与成熟度", 23, DARK, 400),
        '<path d="M770 1035 L830 1035" stroke="#4FA3B6" stroke-width="6" marker-end="url(#none)"/>',
    ]

    # Offline pipeline cards.
    parts += [
        _svg_text(110, 1370, "02", 30, TEAL, 700),
        _svg_text(175, 1370, "离线 Pipeline：从报告内容到方法资产", 46, NAVY, 700),
        _svg_text(175, 1425, "每一层都有结构化产物、Schema 校验与可追溯关系。", 26, MUTED, 400),
    ]
    stages = [
        ("1", "登记与去重", "扫描 reports/，按内容哈希去重并生成稳定 document_id。", "work/registry/documents.json", BLUE),
        ("2", "解析规范化", "PDF/DOCX 转为统一正文、span_id 与页码；失败进入 quarantine。", "work/normalized/<id>.json", BLUE),
        ("3", "单篇报告画像", "提取主题、读者、问题树、目录职责、论证流、展项和篇幅。", "work/per-report/<id>.json → profile", TEAL),
        ("4", "方法卡", "按 span 分块提取可复用分析动作，并绑定 evidence_ids。", "work/stage-cache/<id>/method-cards-*.json", TEAL),
        ("5", "跨报告方法库", "归一分析维度、骨架、推理模式、写作与质量规则。", "work/cross-report/method-library.json", ORANGE),
        ("6", "主题化蓝图", "按研究目的聚类；生成每章问题、证据、方法和必交付结果。", "work/cross-report/report-blueprints.json", ORANGE),
        ("7", "成熟度门禁", "检查画像、目录与视觉继承，以及主题边界、跨报告支撑和质量阈值。", "work/cross-report/distillation-maturity.json", GREEN),
        ("8", "编译与原子发布", "能力校验、敏感扫描、references 编排、manifest 与稳定版本替换。", "dist/generate-storage-industry-report/", GREEN),
    ]
    y = 1500
    for num, title, desc, artifact, accent in stages:
        parts.append(_svg_round_rect(150, y, 1300, 250, WHITE, MID_GRAY, 26, 2))
        parts.append(_svg_round_rect(110, y + 55, 92, 92, accent, radius=46))
        parts.append(_svg_text(156, y + 116, num, 40, WHITE, 700, "middle"))
        parts.append(_svg_text(250, y + 70, title, 32, NAVY, 700))
        parts.append(_svg_text(250, y + 120, desc, 24, DARK, 400, max_units=90))
        parts.append(_svg_round_rect(250, y + 175, 1090, 45, LIGHT_BLUE, radius=12))
        parts.append(_svg_text(275, y + 207, artifact, 20, BLUE, 700))
        if num != "8":
            parts.append(f'<path d="M800 {y+250} L800 {y+290}" stroke="#{CYAN}" stroke-width="6"/>')
            parts.append(f'<path d="M785 {y+275} L800 {y+292} L815 {y+275}" fill="none" stroke="#{CYAN}" stroke-width="6"/>')
        y += 290

    # Distilled assets.
    sec_y = 3895
    parts += [
        _svg_text(110, sec_y, "03", 30, TEAL, 700),
        _svg_text(175, sec_y, "蒸馏资产如何影响 LLM 输出", 46, NAVY, 700),
        _svg_text(175, sec_y + 55, "不是笼统地“参考这些报告”，而是把成熟度拆成五层可执行约束。", 26, MUTED, 400),
    ]
    layers = [
        ("主题选择层", "先选研究问题，避免万能模板", BLUE),
        ("章节合同层", "每章都有目标、问题、证据、方法和必交付结果", TEAL),
        ("证据能力层", "宿主按 capability 准备事实、计算、图表和请求级账本", GREEN),
        ("成熟度门禁", "篇幅、章节、表格、定量展示和来源数量可检查", ORANGE),
        ("输出治理层", "隐藏中间过程、保留工具状态、只交付正式正文", NAVY),
    ]
    y = sec_y + 125
    for idx, (title, desc, accent) in enumerate(layers, 1):
        w = 1320 - (idx - 1) * 90
        x = 140 + (idx - 1) * 45
        parts.append(_svg_round_rect(x, y, w, 130, accent, radius=24))
        parts.append(_svg_text(x + 35, y + 52, f"{idx}. {title}", 28, WHITE, 700))
        parts.append(_svg_text(x + 35, y + 95, desc, 22, "EAF2F8", 400))
        y += 150

    # Themes.
    sec_y = theme_section_y
    parts += [
        _svg_text(110, sec_y, "04", 30, TEAL, 700),
        _svg_text(175, sec_y, f"{THEME_COUNT_TEXT} 套主题蓝图：泛化请求先澄清，明确方向直接路由", 43, NAVY, 700),
        _svg_text(175, sec_y + 55, "同属存储行业，不同报告的主线、目录和证据要求并不相同。", 26, MUTED, 400),
    ]
    y = sec_y + 125
    for num, title, desc, length, accent in themes:
        parts.append(_svg_round_rect(140, y, 1320, 155, WHITE, MID_GRAY, 24, 2))
        parts.append(_svg_round_rect(165, y + 30, 95, 95, accent, radius=20))
        parts.append(_svg_text(212, y + 91, num, 28, WHITE, 700, "middle"))
        parts.append(_svg_text(295, y + 56, title, 29, NAVY, 700))
        parts.append(_svg_text(295, y + 105, desc, 22, MUTED, 400, max_units=55))
        parts.append(_svg_round_rect(1190, y + 48, 220, 58, LIGHT_BLUE, radius=16))
        parts.append(_svg_text(1300, y + 87, length, 22, BLUE, 700, "middle"))
        y += 175

    # Runtime.
    sec_y = runtime_section_y
    parts += [
        _svg_text(110, sec_y, "05", 30, TEAL, 700),
        _svg_text(175, sec_y, "在线 Runtime：从用户请求到 final-only 报告", 44, NAVY, 700),
        _svg_text(175, sec_y + 55, "主题门禁、确定性取证、分章写作、最终审计和前端事件策略共同工作。", 26, MUTED, 400),
    ]
    steps = [
        ("用户请求", "我要生成存储报告", BLUE),
        ("主题路由", "泛化请求 → 候选主题选择；明确请求 → 唯一蓝图", TEAL),
        ("方法预加载", "6 类 reference + 章节级蓝图注入 system prompt", TEAL),
        ("确定性取证", "事实 · 计算 · 标准图表 → 请求级证据账本", GREEN),
        ("分章写作", "按蓝图生成长文；瞬时模型断流有限重试", GREEN),
        ("质量门禁", "结构/篇幅/图表/表格/来源/数值逐项审计", ORANGE),
        ("最终交付", "工具事件可见；图表走 CUSTOM；只发审计通过正文", NAVY),
    ]
    y = sec_y + 130
    for idx, (title, desc, accent) in enumerate(steps, 1):
        parts.append(_svg_round_rect(170, y, 1260, 145, WHITE, MID_GRAY, 24, 2))
        parts.append(_svg_round_rect(110, y + 30, 92, 85, accent, radius=24))
        parts.append(_svg_text(156, y + 85, str(idx), 32, WHITE, 700, "middle"))
        parts.append(_svg_text(250, y + 58, title, 29, NAVY, 700))
        parts.append(_svg_text(250, y + 105, desc, 23, MUTED, 400))
        if idx != len(steps):
            parts.append(f'<path d="M800 {y+145} L800 {y+177}" stroke="#{CYAN}" stroke-width="5"/>')
        y += 175

    # Footer panels.
    parts += [
        _svg_round_rect(110, footer_y, 660, 250, NAVY, radius=28),
        _svg_text(150, footer_y + 55, "OWNER 讲解重点", 23, "8FD3DE", 700),
        _svg_text(150, footer_y + 110, "这是一条可审计的方法工程流水线，", 27, WHITE, 700),
        _svg_text(150, footer_y + 155, "不是把历史报告塞进一个大 Prompt。", 27, WHITE, 700),
        _svg_text(150, footer_y + 205, "方法可复用，事实可替换，质量可门禁。", 22, "D8E6F2", 400),
        _svg_round_rect(830, footer_y, 660, 250, WHITE, ORANGE, 28, 3),
        _svg_text(870, footer_y + 55, "当前边界", 23, ORANGE, 700),
        _svg_text(870, footer_y + 110, "本机数据工具为固定演示场景；", 26, NAVY, 700),
        _svg_text(870, footer_y + 155, "生产化需按 capability contract 接入真实数据。", 23, NAVY, 700),
        _svg_text(870, footer_y + 205, "代码地图与运行手册详见 project-owner-guide.docx", 20, MUTED, 400),
        _svg_text(800, footer_y + 345, "industry_analysis · Owner Materials · 2026-07-30", 20, MUTED, 400, "middle"),
        "</svg>",
    ]
    SVG_PATH.write_text("\n".join(parts), encoding="utf-8")


def _font(size: int, bold=False) -> ImageFont.FreeTypeFont:
    path = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
    return ImageFont.truetype(path, size=size)


def _hex(value: str):
    value = value.lstrip("#")
    return tuple(int(value[i:i+2], 16) for i in (0, 2, 4))


def _pil_text(draw, xy, text, size, color, max_width=None, spacing=10, anchor=None, bold=False):
    font = _font(size, bold)
    lines = [text]
    if max_width:
        lines = []
        current = ""
        for ch in text:
            candidate = current + ch
            if draw.textlength(candidate, font=font) > max_width and current:
                lines.append(current)
                current = ch
            else:
                current = candidate
        if current:
            lines.append(current)
    x, y = xy
    for i, line in enumerate(lines):
        draw.text((x, y + i * (size + spacing)), line, font=font, fill=_hex(color), anchor=anchor, stroke_width=1 if bold else 0)


def _rounded(draw, box, radius, fill, outline=None, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=_hex(fill), outline=_hex(outline) if outline else None, width=width)


def build_png() -> None:
    themes = _graphic_theme_rows()
    theme_section_y = 4845
    runtime_section_y = 5025 + 175 * len(themes)
    footer_y = runtime_section_y + 1380
    W, H = 1600, footer_y + 390
    img = Image.new("RGB", (W, H), _hex(PALE_BLUE))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 620), fill=_hex(NAVY))
    _pil_text(d, (110, 85), "INDUSTRY ANALYSIS · PROJECT OWNER MAP", 24, "8FD3DE", bold=True)
    _pil_text(d, (110, 175), "从多篇参考报告", 64, WHITE, bold=True)
    _pil_text(d, (110, 265), "到可运行的行业报告 Skill", 64, WHITE, bold=True)
    _pil_text(d, (110, 390), "离线蒸馏方法，在线获取事实；用主题、证据和质量门禁约束最终输出。", 30, "D8E6F2")
    metrics = [(110, 335, TEAL, f"{REPORT_COUNT_TEXT} 份当前报告"), (465, 300, BLUE, f"{METHOD_CARD_COUNT_TEXT} 张方法卡"), (785, 300, ORANGE, f"{THEME_COUNT_TEXT} 套主题蓝图"), (1105, 385, GREEN, f"{TARGET_LENGTH_TEXT} 字目标正文")]
    for x, w, c, t in metrics:
        _rounded(d, (x, 485, x+w, 563), 22, c)
        _pil_text(d, (x+w/2, 524), t, 25, WHITE, anchor="mm", bold=True)

    def section_title(y, no, title, sub):
        _pil_text(d, (110, y), no, 30, TEAL, bold=True)
        _pil_text(d, (175, y-8), title, 46, NAVY, bold=True)
        _pil_text(d, (175, y+50), sub, 26, MUTED)

    section_title(705, "01", "两套系统，一个闭环", "离线负责沉淀稳定方法；在线负责用当期事实完成交付。")
    for x, accent, title, when, inp, out, goal in [
        (110, BLUE, "A · 离线蒸馏与编译", "发生在：参考资料变化或 Skill 升级时", "PDF / DOCX + 配置 + Schema + 工具契约", "方法库、主题蓝图、可移植 Skill、manifest", "把“怎么研究”变成可审计、可复用资产"),
        (830, TEAL, "B · 在线报告生成", "发生在：每次用户请求时", "用户主题 + 方法蓝图 + 运行时事实工具", "可见工具状态 + 完整行业报告正文", "让方法真正控制结构、证据与成熟度"),
    ]:
        _rounded(d, (x, 850, x+660, 1220), 28, WHITE, MID_GRAY, 2)
        _pil_text(d, (x+50, 895), title, 31, accent, bold=True)
        _pil_text(d, (x+50, 952), when, 23, MUTED)
        for yy, lab, val in [(1020, "输入", inp), (1080, "输出", out), (1140, "目标", goal)]:
            _pil_text(d, (x+50, yy), lab, 20, TEAL if x == 110 else BLUE, bold=True)
            _pil_text(d, (x+160, yy), val, 23, DARK, max_width=440)

    section_title(1340, "02", "离线 Pipeline：从报告内容到方法资产", "每一层都有结构化产物、Schema 校验与可追溯关系。")
    stages = [
        ("1", "登记与去重", "扫描 reports/，按内容哈希去重并生成稳定 document_id。", "work/registry/documents.json", BLUE),
        ("2", "解析规范化", "PDF/DOCX 转为统一正文、span_id 与页码；失败进入 quarantine。", "work/normalized/<id>.json", BLUE),
        ("3", "单篇报告画像", "提取主题、读者、问题树、目录职责、论证流、展项和篇幅。", "work/per-report/<id>.json → profile", TEAL),
        ("4", "方法卡", "按 span 分块提取可复用分析动作，并绑定 evidence_ids。", "work/stage-cache/<id>/method-cards-*.json", TEAL),
        ("5", "跨报告方法库", "归一分析维度、骨架、推理模式、写作与质量规则。", "work/cross-report/method-library.json", ORANGE),
        ("6", "主题化蓝图", "按研究目的聚类；生成每章问题、证据、方法和必交付结果。", "work/cross-report/report-blueprints.json", ORANGE),
        ("7", "成熟度门禁", "检查画像、目录与视觉继承，以及主题边界、跨报告支撑和质量阈值。", "work/cross-report/distillation-maturity.json", GREEN),
        ("8", "编译与原子发布", "能力校验、敏感扫描、references 编排、manifest 与稳定版本替换。", "dist/generate-storage-industry-report/", GREEN),
    ]
    y = 1500
    for num, title, desc, artifact, accent in stages:
        _rounded(d, (150, y, 1450, y+250), 26, WHITE, MID_GRAY, 2)
        _rounded(d, (110, y+55, 202, y+147), 46, accent)
        _pil_text(d, (156, y+101), num, 40, WHITE, anchor="mm", bold=True)
        _pil_text(d, (250, y+40), title, 32, NAVY, bold=True)
        _pil_text(d, (250, y+92), desc, 24, DARK, max_width=1050)
        _rounded(d, (250, y+175, 1340, y+220), 12, LIGHT_BLUE)
        _pil_text(d, (275, y+184), artifact, 20, BLUE, bold=True)
        if num != "8":
            d.line((800, y+250, 800, y+287), fill=_hex(CYAN), width=6)
            d.polygon([(785, y+275), (815, y+275), (800, y+292)], fill=_hex(CYAN))
        y += 290

    section_title(3865, "03", "蒸馏资产如何影响 LLM 输出", "不是笼统地“参考这些报告”，而是把成熟度拆成五层可执行约束。")
    layers = [
        ("主题选择层", "先选研究问题，避免万能模板", BLUE),
        ("章节合同层", "每章都有目标、问题、证据、方法和必交付结果", TEAL),
        ("证据能力层", "宿主按 capability 准备事实、计算、图表和请求级账本", GREEN),
        ("成熟度门禁", "篇幅、章节、表格、定量展示和来源数量可检查", ORANGE),
        ("输出治理层", "隐藏中间过程、保留工具状态、只交付正式正文", NAVY),
    ]
    y = 4015
    for idx, (title, desc, accent) in enumerate(layers, 1):
        w = 1320 - (idx - 1)*90
        x = 140 + (idx - 1)*45
        _rounded(d, (x, y, x+w, y+130), 24, accent)
        _pil_text(d, (x+35, y+25), f"{idx}. {title}", 28, WHITE, bold=True)
        _pil_text(d, (x+35, y+76), desc, 22, "EAF2F8")
        y += 150

    section_title(theme_section_y, "04", f"{THEME_COUNT_TEXT} 套主题蓝图：泛化请求先澄清，明确方向直接路由", "同属存储行业，不同报告的主线、目录和证据要求并不相同。")
    y = theme_section_y + 150
    for num, title, desc, length, accent in themes:
        _rounded(d, (140, y, 1460, y+155), 24, WHITE, MID_GRAY, 2)
        _rounded(d, (165, y+30, 260, y+125), 20, accent)
        _pil_text(d, (212, y+78), num, 28, WHITE, anchor="mm", bold=True)
        _pil_text(d, (295, y+28), title, 29, NAVY, bold=True)
        _pil_text(d, (295, y+80), desc, 22, MUTED, max_width=820)
        _rounded(d, (1190, y+48, 1410, y+106), 16, LIGHT_BLUE)
        _pil_text(d, (1300, y+77), length, 22, BLUE, anchor="mm", bold=True)
        y += 175

    section_title(runtime_section_y, "05", "在线 Runtime：从用户请求到 final-only 报告", "主题门禁、确定性取证、分章写作、最终审计和前端事件策略共同工作。")
    steps = [
        ("用户请求", "我要生成存储报告", BLUE),
        ("主题路由", "泛化请求 → 候选主题选择；明确请求 → 唯一蓝图", TEAL),
        ("方法预加载", "6 类 reference + 章节级蓝图注入 system prompt", TEAL),
        ("确定性取证", "事实 · 计算 · 标准图表 → 请求级证据账本", GREEN),
        ("分章写作", "按蓝图生成长文；瞬时模型断流有限重试", GREEN),
        ("质量门禁", "结构/篇幅/图表/表格/来源/数值逐项审计", ORANGE),
        ("最终交付", "工具事件可见；图表走 CUSTOM；只发审计通过正文", NAVY),
    ]
    y = runtime_section_y + 150
    for idx, (title, desc, accent) in enumerate(steps, 1):
        _rounded(d, (170, y, 1430, y+145), 24, WHITE, MID_GRAY, 2)
        _rounded(d, (110, y+30, 202, y+115), 24, accent)
        _pil_text(d, (156, y+72), str(idx), 32, WHITE, anchor="mm", bold=True)
        _pil_text(d, (250, y+28), title, 29, NAVY, bold=True)
        _pil_text(d, (250, y+82), desc, 23, MUTED)
        if idx != len(steps):
            d.line((800, y+145, 800, y+175), fill=_hex(CYAN), width=5)
        y += 175

    _rounded(d, (110, footer_y, 770, footer_y + 250), 28, NAVY)
    _pil_text(d, (150, footer_y + 30), "OWNER 讲解重点", 23, "8FD3DE", bold=True)
    _pil_text(d, (150, footer_y + 85), "这是一条可审计的方法工程流水线，", 27, WHITE, bold=True)
    _pil_text(d, (150, footer_y + 130), "不是把历史报告塞进一个大 Prompt。", 27, WHITE, bold=True)
    _pil_text(d, (150, footer_y + 180), "方法可复用，事实可替换，质量可门禁。", 22, "D8E6F2")
    _rounded(d, (830, footer_y, 1490, footer_y + 250), 28, WHITE, ORANGE, 3)
    _pil_text(d, (870, footer_y + 30), "当前边界", 23, ORANGE, bold=True)
    _pil_text(d, (870, footer_y + 85), "本机数据工具为固定演示场景；", 26, NAVY, bold=True)
    _pil_text(d, (870, footer_y + 130), "生产化需按 capability contract", 23, NAVY, bold=True)
    _pil_text(d, (870, footer_y + 170), "接入真实数据。", 23, NAVY, bold=True)
    _pil_text(d, (870, footer_y + 215), "详见 project-owner-guide.docx", 20, MUTED)
    _pil_text(d, (800, footer_y + 340), "industry_analysis · Owner Materials · 2026-07-30", 20, MUTED, anchor="mm")
    img.save(PNG_PATH, quality=95, optimize=True)


if __name__ == "__main__":
    sync_markdown_theme_table()
    GuideBuilder().build()
    build_svg()
    build_png()
    print(DOCX_PATH)
    print(SVG_PATH)
    print(PNG_PATH)
