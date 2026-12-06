"""`analyze_topics` and `summarize_topic` jobs.

`analyze_topics`: split the transcript into topics (lexical cohesion), then ask the local LLM for a
title and a cited summary per topic. Existing topics are only replaced with `replace: true`
(`ALREADY_ANALYZED` otherwise, with counts of user work that would be lost). All writes happen in one
transaction after every LLM call succeeded, so a failure leaves the previous topics intact.

`summarize_topic`: regenerate one topic's summary as a new version (older versions are kept).
"""

import logging
from collections import Counter
from pathlib import Path

from sqlalchemy import select

from app.audio import storage
from app.core.errors import EngineError
from app.database.engine import session_scope
from app.database.models import ModelRegistryEntry, Recording, Speaker, TranscriptSegment
from app.database.repositories.model_registry import ModelRegistryRepo
from app.processing.context import JobContext
from app.topics.llm import LlmFactory, build_prompt, make_llm, parse_summary
from app.topics.repo import TopicsRepo
from app.topics.segmentation import SegmentText, segment_topics

log = logging.getLogger(__name__)

# Keep each prompt inside the model's context window: long topics are summarised from evenly spaced lines.
_MAX_LINES_PER_PROMPT = 160


def already_analyzed(summary: dict) -> EngineError:
    return EngineError("ALREADY_ANALYZED", "This recording already has topics", data=summary)


def _pick_model(s, model_id: str | None) -> ModelRegistryEntry:
    repo = ModelRegistryRepo(s)
    if model_id:
        m = repo.get(model_id)
        if m.kind != "llm":
            raise EngineError("INVALID_PARAMS", "modelId is not a language model")
        return m
    m = s.scalar(
        select(ModelRegistryEntry)
        .where(ModelRegistryEntry.kind == "llm", ModelRegistryEntry.status != "invalid")
        .order_by(ModelRegistryEntry.installed_at.desc())
    )
    if m is None:
        raise EngineError(
            "MODEL_NOT_INSTALLED", "No language model is installed. Install one (for example Qwen3) in Models."
        )
    return m


def _model_dir(ctx: JobContext, path: str) -> Path:
    d = storage.resolve_inside_models(ctx.data_dir, path)
    if d is None:
        raise EngineError("MODEL_PACKAGE_INVALID", f"The language model path is invalid: {path!r}")
    return d


def _speaker_names(s, recording_id: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for sp in s.scalars(select(Speaker).where(Speaker.recording_id == recording_id)):
        name = (sp.display_name or "").strip()
        out[sp.id] = name or (f"Speaker {int(sp.label) + 1}" if sp.label.isdigit() else sp.label)
    return out


def _language(segments: list[TranscriptSegment], requested: str | None) -> str:
    if requested in ("ar", "en"):
        return requested
    counts = Counter(seg.language for seg in segments if seg.language in ("ar", "en"))
    return counts.most_common(1)[0][0] if counts else "en"


def _summarise(llm, segs: list[TranscriptSegment], speakers: dict[str, str], language: str) -> dict:
    if len(segs) > _MAX_LINES_PER_PROMPT:
        step = len(segs) / _MAX_LINES_PER_PROMPT
        segs = [segs[int(i * step)] for i in range(_MAX_LINES_PER_PROMPT)]
    lines, ids = [], {}
    for i, seg in enumerate(segs, start=1):
        lid = f"S{i}"
        ids[lid] = seg.id
        text = seg.edited_text if seg.edited_text is not None else seg.original_text
        lines.append((lid, speakers.get(seg.speaker_id or "", "Unknown"), text))
    system, user = build_prompt(lines, language)
    try:
        return parse_summary(llm.complete(system, user, max_tokens=900), ids)
    except EngineError as e:
        if e.code != "LLM_BAD_OUTPUT":
            raise
        log.warning("language model output unusable, retrying once")
        return parse_summary(llm.complete(system, user, max_tokens=1200), ids)


def make_analyze_topics_handler(llm_factory: LlmFactory = make_llm):
    def handler(ctx: JobContext) -> dict:
        recording_id = ctx.params["recordingId"]
        replace = bool(ctx.params.get("replace"))
        with session_scope(ctx.db) as s:
            if s.get(Recording, recording_id) is None:
                raise EngineError("NOT_FOUND", "Recording not found")
            work = TopicsRepo(s).user_work(recording_id)
            if work is not None and not replace:
                raise already_analyzed(work)
            segments = list(
                s.scalars(
                    select(TranscriptSegment)
                    .where(TranscriptSegment.recording_id == recording_id)
                    .order_by(TranscriptSegment.seq)
                )
            )
            if not segments:
                raise EngineError("NOT_TRANSCRIBED", "Transcribe this recording before analysing topics")
            model = _pick_model(s, ctx.params.get("modelId"))
            model_id, model_path = model.id, model.path
            speakers = _speaker_names(s, recording_id)
            s.expunge_all()

        language = _language(segments, ctx.params.get("language"))
        spans = segment_topics(
            [
                SegmentText(
                    seg.id,
                    seg.start_ms,
                    seg.end_ms,
                    seg.edited_text if seg.edited_text is not None else seg.original_text,
                )
                for seg in segments
            ]
        )
        ctx.progress(0.05, "loading_model")
        ctx.check_cancelled()
        llm = llm_factory(_model_dir(ctx, model_path))
        by_id = {seg.id: seg for seg in segments}

        results = []
        for i, span in enumerate(spans):
            ctx.check_cancelled()
            ctx.progress(0.1 + 0.85 * i / len(spans), "summarising")
            segs = [by_id[sid] for sid in span.segment_ids]
            results.append((segs, _summarise(llm, segs, speakers, language)))
        del llm

        with session_scope(ctx.db) as s:
            repo = TopicsRepo(s)
            if not replace and repo.user_work(recording_id) is not None:
                raise already_analyzed(repo.user_work(recording_id))
            repo.replace_all(recording_id)
            s.flush()
            for order, (segs, summary) in enumerate(results):
                fresh = list(s.scalars(select(TranscriptSegment).where(TranscriptSegment.id.in_([x.id for x in segs]))))
                topic = repo.add_topic(recording_id, order, summary["title"], fresh)
                s.flush()
                if summary["statements"]:
                    repo.add_summary(topic.id, language, summary["statements"], ai=True, model_id=model_id)
        ctx.progress(1.0, None)
        return {"recordingId": recording_id, "topics": len(results)}

    return handler


def make_summarize_topic_handler(llm_factory: LlmFactory = make_llm):
    def handler(ctx: JobContext) -> dict:
        topic_id = ctx.params["topicId"]
        with session_scope(ctx.db) as s:
            repo = TopicsRepo(s)
            topic = repo.get(topic_id)
            recording_id = topic.recording_id
            ids = repo.segment_ids(topic_id)
            segs = list(
                s.scalars(
                    select(TranscriptSegment).where(TranscriptSegment.id.in_(ids)).order_by(TranscriptSegment.seq)
                )
            )
            model = _pick_model(s, ctx.params.get("modelId"))
            model_id, model_path = model.id, model.path
            speakers = _speaker_names(s, recording_id)
            s.expunge_all()
        if not segs:
            raise EngineError("INVALID_PARAMS", "This topic has no segments")
        language = _language(segs, ctx.params.get("language"))
        ctx.progress(0.1, "loading_model")
        llm = llm_factory(_model_dir(ctx, model_path))
        ctx.check_cancelled()
        summary = _summarise(llm, segs, speakers, language)
        del llm
        with session_scope(ctx.db) as s:
            row = TopicsRepo(s).add_summary(topic_id, language, summary["statements"], ai=True, model_id=model_id)
            version = row.version
        ctx.progress(1.0, None)
        return {"topicId": topic_id, "version": version}

    return handler
