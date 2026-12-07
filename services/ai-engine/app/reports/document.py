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

from fpdf import FPDF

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


class _Doc(FPDF):
    def __init__(self, labels: dict, header_text: str, rtl: bool, size: float):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.labels, self.header_text, self.rtl, self.base = labels, header_text, rtl, size
        self.show_chrome = False
        # True while the current page is still empty (so the next section does not add a blank page).
        self.fresh_page = False

    def section_page(self) -> None:
        if self.fresh_page:
            self.fresh_page = False
        else:
            self.add_page()

    def header(self) -> None:
        if not self.show_chrome:
            return
        _font(self, size=self.base - 2)
        self.set_text_color(110, 118, 128)
        self.cell(0, 6, _shape(self.header_text), align="R" if self.rtl else "L", new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(220, 225, 230)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(3)
        self.set_text_color(0, 0, 0)

    def footer(self) -> None:
        if not self.show_chrome:
            return
        self.set_y(-12)
        _font(self, size=self.base - 2)
        self.set_text_color(110, 118, 128)
        text = self.labels["page"].format(n=self.page_no(), total="{nb}")
        self.cell(0, 6, _shape(text), align="C")
        self.set_text_color(0, 0, 0)


def _p(pdf: _Doc, text: str, h: float, style: str = "", size: float | None = None) -> None:
    _font(pdf, style, size or pdf.base)
    pdf.multi_cell(0, h, _shape(text), align="R" if pdf.rtl else "L", new_x="LMARGIN", new_y="NEXT")


def _heading(pdf: _Doc, text: str, line: float, level: int = 0) -> None:
    pdf.start_section(_shape(text), level=level)
    _p(pdf, text, line + 2, "B", pdf.base + (4 if level == 0 else 2))
    pdf.ln(1)


def _render_toc(pdf: _Doc, outline) -> None:
    _font(pdf, "B", pdf.base + 4)
    pdf.set_x(pdf.l_margin)  # the placeholder can leave x at the right edge, which cut the title off
    pdf.cell(0, 10, _shape(pdf.labels["contents"]), align="R" if pdf.rtl else "L", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    for entry in outline:
        _font(pdf, size=pdf.base)
        indent = 6 * entry.level
        width = pdf.w - pdf.l_margin - pdf.r_margin - indent - 14
        if pdf.rtl:
            pdf.cell(14, 6.5, str(entry.page_number), align="L")
            pdf.cell(width, 6.5, entry.name, align="R")
        else:
            pdf.set_x(pdf.l_margin + indent)
            pdf.cell(width, 6.5, entry.name, align="L")
            pdf.cell(14, 6.5, str(entry.page_number), align="R")
        pdf.ln(6.5)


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
) -> bytes:
    if report_type not in REPORT_TYPES:
        raise ValueError(f"unknown report type {report_type!r}")
    tpl = TEMPLATES.get(template, TEMPLATES["standard"])
    labels = LABELS.get(language, LABELS["en"])
    rtl = language == "ar"
    line = tpl["line"]
    pdf = _Doc(labels, f"{meta.project_name} · {meta.recording_file_name}", rtl, tpl["size"])
    pdf.set_margins(tpl["margin"], tpl["margin"], tpl["margin"])
    pdf.set_auto_page_break(auto=True, margin=tpl["margin"])
    pdf.alias_nb_pages()
    _register_fonts(pdf)

    # Report A is what most people want (speech -> written text): its details and the transcript start
    # on page 1. B and C get a cover page and a table of contents.
    compact = report_type == "A"
    pdf.add_page()
    if not compact:
        pdf.ln(50)
    _p(pdf, labels[report_type], 12, "B", tpl["size"] + (8 if compact else 12))
    pdf.ln(4 if compact else 8)
    when = (generated_at or datetime.now(UTC)).strftime("%Y-%m-%d %H:%M UTC")
    for key, value in (
        ("project", meta.project_name),
        ("recording", meta.recording_file_name),
        ("created", _format_created_at(meta.created_at)),
        ("duration", format_duration(meta.duration_ms)),
        ("generated", when),
    ):
        _p(pdf, f"{labels[key]}: {value}", line + (0 if compact else 1))
    pdf.ln(4 if compact else 10)
    pdf.set_text_color(110, 118, 128)
    _p(pdf, labels["offline"], line, size=tpl["size"] - 1)
    pdf.set_text_color(0, 0, 0)

    pdf.show_chrome = True
    if compact:
        pdf.ln(6)
        pdf.fresh_page = True
    else:
        # Contents (filled in at the end by fpdf2)
        pdf.add_page()
        pdf.insert_toc_placeholder(_render_toc, pages=1)
        # The placeholder already moved to a new, empty page: the first section starts on it.
        pdf.fresh_page = True

    if report_type == "C":
        pdf.section_page()
        _heading(pdf, labels["speakers"], line)
        if not speakers:
            _p(pdf, labels["noSpeakers"], line)
        for sp in speakers:
            role = ""
            if sp.role:
                role = f" · {labels['role']}: {sp.role}" + ("" if sp.role_confirmed else f" ({labels['unconfirmed']})")
            _p(pdf, f"{sp.name}{role}", line, "B")
            _p(
                pdf,
                f"{sp.segment_count} {labels['segments']} · {labels['speaking']} {format_duration(sp.speaking_ms)}",
                line,
            )
            pdf.ln(1)

    if report_type in ("B", "C"):
        pdf.section_page()
        _heading(pdf, labels["topics"], line)
        if not topics:
            _p(pdf, labels["noTopics"], line)
        else:
            pdf.set_text_color(110, 118, 128)
            _p(pdf, labels["aiNote"], line, size=tpl["size"] - 1)
            pdf.set_text_color(0, 0, 0)
            pdf.ln(2)
        for i, t in enumerate(topics, start=1):
            _heading(pdf, f"{i}. {t.title}", line, level=1)
            _p(pdf, f"{format_timestamp(t.start_ms)} – {format_timestamp(t.end_ms)}", line, size=tpl["size"] - 1)
            if not t.statements:
                _p(pdf, labels["noSummary"], line)
            for st in t.statements:
                cites = " ".join(f"[{format_timestamp(ms)}]" for ms in st.cite_ms)
                _p(pdf, f"• {st.text} {cites}".rstrip(), line)
            pdf.ln(2)

    if report_type in ("A", "C"):
        pdf.section_page()
        _heading(pdf, labels["transcript"], line)
        if not segments:
            _p(pdf, labels["noTranscript"], line)
        # With a single speaker label (speaker detection not run) the label adds nothing on every line.
        show_speaker = len({seg.speaker_label for seg in segments}) > 1
        for start_ms, speaker, text in _sentences(segments):
            who = f"{speaker}: " if show_speaker else ""
            _p(pdf, f"[{format_timestamp(start_ms)}] {who}{text}", line)
            pdf.ln(1)

    return bytes(pdf.output())
