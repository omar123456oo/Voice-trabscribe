"""Report A/B/C builder: cover page, table of contents, running header/footer with page numbers.

- A (verbatim): every transcript line with time and speaker.
- B (topic summary): each topic's title, time range and cited summary statements.
- C (comprehensive): speakers overview, topic summaries, then the full verbatim transcript.

Templates change only layout (font size, margins); content is identical. Labels are English or Arabic
(`language`), and Arabic layouts are right-aligned. All Arabic text goes through the same
reshape-then-bidi pipeline as `pdf.py`, with the same bundled Noto fonts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from fpdf import FPDF

from app.reports.branding import APP_LOGO
from app.reports.pdf import (
    _LATIN_FONT_FAMILY,
    ReportMeta,
    ReportSegment,
    _format_created_at,
    _register_fonts,
    _shape,
    format_duration,
    format_timestamp,
)

REPORT_TYPES = ("A", "B", "C")
TEMPLATES = {
    "standard": {"size": 11.0, "margin": 18.0, "line": 6.5},
    "compact": {"size": 9.5, "margin": 12.0, "line": 5.2},
    "large": {"size": 13.0, "margin": 20.0, "line": 7.6},
}

LABELS = {
    "en": {
        "A": "Verbatim Transcript Report",
        "B": "Topic Summary Report",
        "C": "Comprehensive Report",
        "project": "Project",
        "recording": "Recording",
        "created": "Recorded",
        "duration": "Duration",
        "generated": "Generated",
        "offline": "Generated offline on this computer. AI-generated content must be checked against the audio.",
        "contents": "Contents",
        "speakers": "Speakers",
        "topics": "Topics",
        "transcript": "Transcript",
        "noTranscript": "No transcript available yet.",
        "noTopics": "No topics have been analysed for this recording.",
        "noSpeakers": "Speaker detection has not been run for this recording.",
        "noSummary": "No summary.",
        "role": "Role",
        "unconfirmed": "unconfirmed",
        "segments": "segments",
        "speaking": "speaking time",
        "aiNote": "AI-generated summary. Times in brackets point to the transcript lines each statement is based on.",
        "page": "Page {n} of {total}",
        "footer": "Generated offline · AI output must be checked against the audio",
        "speakerCol": "Speaker",
    },
    "ar": {
        "A": "تقرير النص الحرفي",
        "B": "تقرير ملخص الموضوعات",
        "C": "التقرير الشامل",
        "project": "المشروع",
        "recording": "التسجيل",
        "created": "تاريخ التسجيل",
        "duration": "المدة",
        "generated": "تاريخ الإنشاء",
        "offline": "أُنشئ دون اتصال على هذا الجهاز. يجب مراجعة المحتوى المُنشأ بالذكاء الاصطناعي مقابل الصوت.",
        "contents": "المحتويات",
        "speakers": "المتحدثون",
        "topics": "الموضوعات",
        "transcript": "النص",
        "noTranscript": "لا يتوفر نص بعد.",
        "noTopics": "لم يتم تحليل الموضوعات لهذا التسجيل.",
        "noSpeakers": "لم يتم تشغيل تمييز المتحدثين لهذا التسجيل.",
        "noSummary": "لا يوجد ملخص.",
        "role": "الدور",
        "unconfirmed": "غير مؤكد",
        "segments": "مقاطع",
        "speaking": "مدة الكلام",
        "aiNote": "ملخص من إنشاء الذكاء الاصطناعي. الأوقات بين الأقواس تشير إلى أسطر النص التي بُنيت عليها كل جملة.",
        "page": "صفحة {n} من {total}",
        "footer": "أُنشئ دون اتصال · راجع ناتج الذكاء الاصطناعي مقابل الصوت",
        "speakerCol": "المتحدث",
    },
}


@dataclass(frozen=True)
class ReportStatement:
    text: str
    cite_ms: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class ReportTopic:
    title: str
    start_ms: int
    end_ms: int
    statements: list[ReportStatement]
    ai_generated: bool = True


@dataclass(frozen=True)
class ReportSpeaker:
    name: str
    role: str | None
    role_confirmed: bool
    segment_count: int
    speaking_ms: int


def _font(pdf: FPDF, style: str = "", size: float = 11.0) -> None:
    """Select the Latin font and always write it to the page.

    fpdf2 skips `set_font` when the font looks unchanged, but after a line drawn with the Arabic fallback
    font the page's active font is the fallback one, so Latin text and digits on the next line were
    written with no font at all (missing dates and numbers in Arabic reports).
    """
    pdf.font_family = ""
    pdf.set_font(_LATIN_FONT_FAMILY, style=style, size=size)


# Palette (same as the application): ink, muted text, rules, panel fill, ATC-amber accent.
_INK = (27, 36, 48)
_MUTED = (110, 118, 128)
_RULE = (220, 225, 230)
_PANEL = (245, 247, 250)
_AMBER = (224, 161, 0)
_AMBER_INK = (138, 99, 0)
APP_NAME = "Offline Voice Intelligence"


def _image_size(path: Path, max_w: float, max_h: float) -> tuple[float, float]:
    """Width/height in mm that fit `path` inside max_w x max_h, keeping its aspect ratio."""
    from PIL import Image

    with Image.open(path) as im:
        w, h = im.size
    scale = min(max_w / w, max_h / h)
    return w * scale, h * scale


class _Doc(FPDF):
    def __init__(
        self,
        labels: dict,
        header_text: str,
        rtl: bool,
        size: float,
        app_logo: Path | None = None,
        user_logo: Path | None = None,
    ):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.labels, self.header_text, self.rtl, self.base = labels, header_text, rtl, size
        self.app_logo, self.user_logo = app_logo, user_logo
        self.show_chrome = False
        # True while the current page is still empty (so the next section does not add a blank page).
        self.fresh_page = False

    @property
    def content_w(self) -> float:
        return self.w - self.l_margin - self.r_margin

    @property
    def align(self) -> str:
        return "R" if self.rtl else "L"

    def section_page(self) -> None:
        if self.fresh_page:
            self.fresh_page = False
        else:
            self.add_page()

    def header(self) -> None:
        if not self.show_chrome:
            return
        top = 9.0
        start, end = self.l_margin, self.w - self.r_margin
        # Application logo + name on the reading-start side, the user's logo on the other side.
        if self.app_logo:
            x = end - 9 if self.rtl else start
            self.image(str(self.app_logo), x=x, y=top, w=9, h=9)
        _font(self, "B", 10)
        self.set_text_color(*_INK)
        name_w = self.content_w - 60
        self.set_xy(start + 30 if self.rtl else start + 11, top + 0.5)
        self.cell(name_w - 11 if self.rtl else name_w, 5, APP_NAME, align="R" if self.rtl else "L")
        _font(self, size=self.base - 3)
        self.set_text_color(*_MUTED)
        self.set_xy(start + 30 if self.rtl else start + 11, top + 5)
        self.cell(name_w - 11 if self.rtl else name_w, 4, _shape(self.header_text), align="R" if self.rtl else "L")
        if self.user_logo:
            w, h = _image_size(self.user_logo, 40, 12)
            x = start if self.rtl else end - w
            self.image(str(self.user_logo), x=x, y=top + (9 - h) / 2 if h < 9 else top - 1.5, w=w, h=h)
        self.set_draw_color(*_AMBER)
        self.set_line_width(0.6)
        self.line(start, top + 13, end, top + 13)
        self.set_line_width(0.2)
        self.set_text_color(*_INK)
        self.set_xy(start, top + 19)

    def footer(self) -> None:
        if not self.show_chrome:
            return
        self.set_y(-14)
        self.set_draw_color(*_RULE)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(1.5)
        _font(self, size=self.base - 3)
        self.set_text_color(*_MUTED)
        page = _shape(self.labels["page"].format(n=self.page_no(), total="{nb}"))
        note = _shape(self.labels["footer"])
        half = self.content_w / 2
        if self.rtl:
            self.cell(half, 5, page, align="L")
            self.cell(half, 5, note, align="R")
        else:
            self.cell(half, 5, note, align="L")
            self.cell(half, 5, page, align="R")
        self.set_text_color(*_INK)


def _p(pdf: _Doc, text: str, h: float, style: str = "", size: float | None = None) -> None:
    _font(pdf, style, size or pdf.base)
    pdf.multi_cell(0, h, _shape(text), align=pdf.align, new_x="LMARGIN", new_y="NEXT")


def _muted(pdf: _Doc, text: str, h: float, size: float | None = None) -> None:
    pdf.set_text_color(*_MUTED)
    _p(pdf, text, h, size=size or pdf.base - 1)
    pdf.set_text_color(*_INK)


def _ensure_space(pdf: _Doc, needed: float) -> None:
    if pdf.get_y() + needed > pdf.page_break_trigger:
        pdf.add_page()


def _heading(pdf: _Doc, text: str, line: float, level: int = 0) -> None:
    """Section heading with an amber accent bar on the reading-start side."""
    _ensure_space(pdf, line * 4)
    pdf.start_section(_shape(text), level=level)
    size = pdf.base + (5 if level == 0 else 2)
    h = line + (3 if level == 0 else 1.5)
    y = pdf.get_y()
    bar_x = pdf.w - pdf.r_margin - 1.4 if pdf.rtl else pdf.l_margin
    pdf.set_fill_color(*(_AMBER if level == 0 else _RULE))
    pdf.rect(bar_x, y + 1, 1.4, h - 2, style="F")
    _font(pdf, "B", size)
    pdf.set_text_color(*_INK)
    pdf.set_x(pdf.l_margin + (0 if pdf.rtl else 4))
    pdf.multi_cell(pdf.content_w - 4, h, _shape(text), align=pdf.align, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2 if level == 0 else 1)


def _details_box(pdf: _Doc, rows: list[tuple[str, str]], line: float) -> None:
    """Report details as a shaded two-column box (label | value)."""
    pad, label_w = 4.0, 38.0
    row_h = line + 0.5
    x0, y0 = pdf.l_margin, pdf.get_y()
    pdf.set_fill_color(*_PANEL)
    pdf.set_draw_color(*_RULE)
    pdf.rect(x0, y0, pdf.content_w, row_h * len(rows) + 2 * pad, style="DF")
    value_w = pdf.content_w - 2 * pad - label_w
    for i, (label, value) in enumerate(rows):
        y = y0 + pad + i * row_h
        _font(pdf, size=pdf.base - 1)
        pdf.set_text_color(*_MUTED)
        if pdf.rtl:
            pdf.set_xy(x0 + pad + value_w, y)
            pdf.cell(label_w, row_h, _shape(label), align="R")
            _font(pdf, "B", pdf.base - 0.5)
            pdf.set_text_color(*_INK)
            pdf.set_xy(x0 + pad, y)
            pdf.cell(value_w - 2, row_h, _shape(value), align="R")
        else:
            pdf.set_xy(x0 + pad, y)
            pdf.cell(label_w, row_h, label, align="L")
            _font(pdf, "B", pdf.base - 0.5)
            pdf.set_text_color(*_INK)
            pdf.set_xy(x0 + pad + label_w, y)
            pdf.cell(value_w, row_h, _shape(value), align="L")
    pdf.set_text_color(*_INK)
    pdf.set_xy(pdf.l_margin, y0 + row_h * len(rows) + 2 * pad + 4)


def _timed_line(pdf: _Doc, time: str, text: str, line: float, speaker: str | None = None) -> None:
    """One transcript line: time in a narrow amber column, the text beside it (mirrored for Arabic)."""
    time_w, gap = 16.0, 3.0
    _ensure_space(pdf, line * (2.5 if speaker else 1.5))
    text_w = pdf.content_w - time_w - gap
    text_x = pdf.l_margin if pdf.rtl else pdf.l_margin + time_w + gap
    time_x = pdf.w - pdf.r_margin - time_w if pdf.rtl else pdf.l_margin
    if speaker:
        _font(pdf, "B", pdf.base - 0.5)
        pdf.set_text_color(*_AMBER_INK)
        pdf.set_x(text_x)
        pdf.multi_cell(text_w, line, _shape(speaker), align=pdf.align, new_x="LMARGIN", new_y="NEXT")
    y = pdf.get_y()
    _font(pdf, size=pdf.base - 1.5)
    pdf.set_text_color(*_MUTED)
    pdf.set_xy(time_x, y)
    pdf.cell(time_w, line, time, align="R" if pdf.rtl else "L")
    _font(pdf, size=pdf.base)
    pdf.set_text_color(*_INK)
    pdf.set_xy(text_x, y)
    pdf.multi_cell(text_w, line, _shape(text), align=pdf.align, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1.2)


def _speakers_table(pdf: _Doc, speakers: list, line: float) -> None:
    labels = pdf.labels
    cols = [
        (labels["speakerCol"], 0.34),
        (labels["role"], 0.30),
        (labels["segments"], 0.16),
        (labels["speaking"], 0.20),
    ]
    if pdf.rtl:
        cols = list(reversed(cols))
    widths = [pdf.content_w * f for _, f in cols]
    row_h = line + 1.5
    _font(pdf, "B", pdf.base - 1)
    pdf.set_fill_color(*_PANEL)
    pdf.set_text_color(*_MUTED)
    pdf.set_draw_color(*_RULE)
    pdf.set_x(pdf.l_margin)
    for (title, _), w in zip(cols, widths, strict=True):
        pdf.cell(w, row_h, _shape(title), border="B", align=pdf.align, fill=True)
    pdf.ln(row_h)
    pdf.set_text_color(*_INK)
    for sp in speakers:
        role = sp.role or "—"
        if sp.role and not sp.role_confirmed:
            role += f" ({labels['unconfirmed']})"
        values = [sp.name, role, str(sp.segment_count), format_duration(sp.speaking_ms)]
        if pdf.rtl:
            values = list(reversed(values))
        _ensure_space(pdf, row_h)
        pdf.set_x(pdf.l_margin)
        for i, (v, w) in enumerate(zip(values, widths, strict=True)):
            bold = (i == len(values) - 1) if pdf.rtl else (i == 0)
            _font(pdf, "B" if bold else "", pdf.base - 0.5)
            pdf.cell(w, row_h, _shape(v), border="B", align=pdf.align)
        pdf.ln(row_h)
    pdf.ln(3)


def _render_toc(pdf: _Doc, outline) -> None:
    pdf.set_x(pdf.l_margin)  # the placeholder can leave x at the right edge, which cut the title off
    _heading(pdf, pdf.labels["contents"], 6.5)
    for entry in outline:
        if entry.name == _shape(pdf.labels["contents"]):
            continue
        level0 = entry.level == 0
        _font(pdf, "B" if level0 else "", pdf.base if level0 else pdf.base - 0.5)
        pdf.set_text_color(*(_INK if level0 else _MUTED))
        indent = 6 * entry.level
        width = pdf.content_w - indent - 14
        if pdf.rtl:
            pdf.set_x(pdf.l_margin)
            pdf.cell(14, 7, str(entry.page_number), align="L")
            pdf.cell(width, 7, entry.name, align="R")
        else:
            pdf.set_x(pdf.l_margin + indent)
            pdf.cell(width, 7, entry.name, align="L")
            pdf.cell(14, 7, str(entry.page_number), align="R")
        pdf.ln(7)
        pdf.set_draw_color(*_RULE)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.set_text_color(*_INK)


_SENTENCE_END = (".", "?", "!", "؟", "…", "۔")


def _sentences(segments: list[ReportSegment]) -> list[tuple[int, str, str]]:
    """Join transcript segments that the speech model cut mid-sentence.

    Consecutive segments of the same speaker are merged until one ends a sentence; each line keeps the
    start time of its first segment. Text is not changed, only joined.
    """
    out: list[tuple[int, str, str]] = []
    open_line = False
    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        if out and open_line and out[-1][1] == seg.speaker_label:
            start, speaker, prev = out[-1]
            out[-1] = (start, speaker, f"{prev} {text}")
        else:
            out.append((seg.start_ms, seg.speaker_label, text))
        open_line = not text.endswith(_SENTENCE_END)
    return out


def build_report(
    meta: ReportMeta,
    report_type: str,
    segments: list[ReportSegment],
    topics: list[ReportTopic],
    speakers: list[ReportSpeaker],
    template: str = "standard",
    language: str = "en",
    generated_at: datetime | None = None,
    app_logo: Path | None = APP_LOGO,
    user_logo: Path | None = None,
) -> bytes:
    if report_type not in REPORT_TYPES:
        raise ValueError(f"unknown report type {report_type!r}")
    tpl = TEMPLATES.get(template, TEMPLATES["standard"])
    labels = LABELS.get(language, LABELS["en"])
    rtl = language == "ar"
    line = tpl["line"]
    app_logo = app_logo if app_logo and app_logo.is_file() else None
    user_logo = user_logo if user_logo and user_logo.is_file() else None
    pdf = _Doc(labels, f"{meta.project_name} · {meta.recording_file_name}", rtl, tpl["size"], app_logo, user_logo)
    pdf.set_margins(tpl["margin"], tpl["margin"], tpl["margin"])
    pdf.set_auto_page_break(auto=True, margin=tpl["margin"] + 4)
    pdf.alias_nb_pages()
    _register_fonts(pdf)
    pdf.set_text_color(*_INK)

    when = (generated_at or datetime.now(UTC)).strftime("%Y-%m-%d %H:%M UTC")
    details = [
        (labels["project"], meta.project_name),
        (labels["recording"], meta.recording_file_name),
        (labels["created"], _format_created_at(meta.created_at)),
        (labels["duration"], format_duration(meta.duration_ms)),
        (labels["generated"], when),
    ]

    # Report A is what most people want (speech -> written text): logos, details and the transcript start
    # on page 1. B and C get a cover page with large logos and a table of contents.
    compact = report_type == "A"
    if compact:
        pdf.show_chrome = True
        pdf.add_page()
        _p(pdf, labels[report_type], 10, "B", tpl["size"] + 9)
        pdf.ln(3)
        _details_box(pdf, details, line)
        _muted(pdf, labels["offline"], line - 1)
        pdf.ln(5)
        pdf.fresh_page = True
    else:
        pdf.add_page()
        pdf.ln(28)
        logos = [p for p in (app_logo, user_logo) if p]
        sizes = [(30.0, 30.0) if p == app_logo else _image_size(p, 60, 30) for p in logos]
        total = sum(w for w, _ in sizes) + 12 * (len(sizes) - 1)
        x = (pdf.w - total) / 2
        for p, (w, h) in zip(logos, sizes, strict=True):
            pdf.image(str(p), x=x, y=pdf.get_y() + (30 - h) / 2, w=w, h=h)
            x += w + 12
        pdf.ln(36 if logos else 0)
        _font(pdf, "B", 12)
        pdf.set_text_color(*_AMBER_INK)
        pdf.cell(0, 6, APP_NAME, align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(10)
        _font(pdf, "B", tpl["size"] + 13)
        pdf.set_text_color(*_INK)
        pdf.multi_cell(0, 12, _shape(labels[report_type]), align="C", new_x="LMARGIN", new_y="NEXT")
        pdf.set_draw_color(*_AMBER)
        pdf.set_line_width(0.8)
        pdf.line(pdf.w / 2 - 15, pdf.get_y() + 3, pdf.w / 2 + 15, pdf.get_y() + 3)
        pdf.set_line_width(0.2)
        pdf.ln(12)
        _details_box(pdf, details, line + 1)
        _muted(pdf, labels["offline"], line - 1)
        pdf.show_chrome = True
        # Contents (filled in at the end by fpdf2)
        pdf.add_page()
        pdf.insert_toc_placeholder(_render_toc, pages=1)
        # The placeholder already moved to a new, empty page: the first section starts on it.
        pdf.fresh_page = True

    if report_type == "C":
        pdf.section_page()
        _heading(pdf, labels["speakers"], line)
        if not speakers:
            _muted(pdf, labels["noSpeakers"], line)
        else:
            _speakers_table(pdf, speakers, line)

    if report_type in ("B", "C"):
        pdf.section_page()
        _heading(pdf, labels["topics"], line)
        if not topics:
            _muted(pdf, labels["noTopics"], line)
        else:
            _muted(pdf, labels["aiNote"], line - 0.5)
            pdf.ln(2)
        for i, t in enumerate(topics, start=1):
            _heading(pdf, f"{i}. {t.title}", line, level=1)
            _muted(pdf, f"{format_timestamp(t.start_ms)} – {format_timestamp(t.end_ms)}", line - 1)
            pdf.ln(1)
            if not t.statements:
                _muted(pdf, labels["noSummary"], line)
            for st in t.statements:
                cites = " ".join(f"[{format_timestamp(ms)}]" for ms in st.cite_ms)
                _p(pdf, f"• {st.text} {cites}".rstrip(), line)
                pdf.ln(0.8)
            pdf.ln(3)

    if report_type in ("A", "C"):
        pdf.section_page()
        _heading(pdf, labels["transcript"], line)
        if not segments:
            _muted(pdf, labels["noTranscript"], line)
        # With a single speaker label (speaker detection not run) the label adds nothing on every line.
        show_speaker = len({seg.speaker_label for seg in segments}) > 1
        previous = None
        for start_ms, speaker, text in _sentences(segments):
            label = speaker if show_speaker and speaker != previous else None
            _timed_line(pdf, format_timestamp(start_ms), text, line, label)
            previous = speaker

    return bytes(pdf.output())
