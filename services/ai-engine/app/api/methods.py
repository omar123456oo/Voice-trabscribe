"""RPC method registry."""

import base64
import binascii
import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, select

from app.api.rpc import RpcServer
from app.audio import storage
from app.audio.probe import probe
from app.core.errors import EngineError, InvalidParams
from app.database.engine import session_scope
from app.database.models import TranscriptSegment
from app.database.repositories import settings as settings_repo
from app.database.repositories.dashboard import dashboard_stats
from app.database.repositories.model_registry import ModelRegistryRepo, model_to_dto
from app.database.repositories.projects import ProjectsRepo, project_to_dto
from app.database.repositories.recordings import RecordingsRepo, recording_to_dto
from app.database.repositories.speakers import SpeakersRepo, speaker_to_dto
from app.database.repositories.transcripts import TranscriptsRepo, segment_to_dto
from app.diarization.handlers import already_diarized
from app.diarization.roles import RolesRepo, assignment_to_dto
from app.model_registry import catalog
from app.model_registry.install import install_from_directory
from app.processing.jobs import JobManager
from app.projects import archive
from app.recording.live import LiveRecordings
from app.reports import branding
from app.reports.handlers import export_report
from app.system import hardware
from app.topics.handlers import already_analyzed
from app.topics.repo import TopicsRepo, summary_to_dto

log = logging.getLogger(__name__)


@dataclass
class EngineContext:
    data_dir: Path
    db: Engine
    jobs: JobManager
    live: LiveRecordings


def _optional_int(p: dict, key: str, default: int, lo: int, hi: int) -> int:
    v = p.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise InvalidParams(f"{key} must be an integer between {lo} and {hi}")
    return v


def _optional_bool(p: dict, key: str, default: bool) -> bool:
    v = p.get(key, default)
    if not isinstance(v, bool):
        raise InvalidParams(f"{key} must be a boolean")
    return v


def _required_str(p: dict, key: str, max_len: int = 4096) -> str:
    v = p.get(key)
    if not isinstance(v, str) or not v or len(v) > max_len:
        raise InvalidParams(f"{key} is required")
    return v


def register_methods(server: RpcServer, ctx: EngineContext) -> None:
    server.register("system.ping", lambda p: {"pong": True})
    server.register("system.info", lambda p: hardware.system_info())

    def shutdown(p: dict) -> dict:
        server.request_stop()
        return {"ok": True}

    def projects_create(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return project_to_dto(ProjectsRepo(s).create(p.get("name"), p.get("description")))

    def projects_list(p: dict) -> list[dict]:
        limit = _optional_int(p, "limit", 50, 1, 500)
        include_archived = _optional_bool(p, "includeArchived", False)
        query = p.get("query")
        status = p.get("status")
        if query is not None and (not isinstance(query, str) or len(query) > 200):
            raise InvalidParams("query must be a string of at most 200 characters")
        if status is not None and status not in ("active", "archived", "all"):
            raise InvalidParams("status must be active, archived or all")
        with session_scope(ctx.db) as s:
            return [project_to_dto(x) for x in ProjectsRepo(s).list(limit, include_archived, query, status)]

    def projects_get(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return project_to_dto(ProjectsRepo(s).get(_required_str(p, "id", 36)))

    def projects_rename(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return project_to_dto(ProjectsRepo(s).rename(_required_str(p, "id", 36), p.get("name")))

    def projects_set_archived(p: dict) -> dict:
        archived = p.get("archived")
        if not isinstance(archived, bool):
            raise InvalidParams("archived must be true or false")
        with session_scope(ctx.db) as s:
            return project_to_dto(ProjectsRepo(s).set_archived(_required_str(p, "id", 36), archived))

    def projects_delete(p: dict) -> dict:
        pid = _required_str(p, "id", 36)
        with session_scope(ctx.db) as s:
            ProjectsRepo(s).get(pid)
        ctx.live.discard_project(pid)
        if not ctx.jobs.cancel_project(pid):
            raise EngineError("BUSY", "A task of this project is still stopping. Try again in a moment.")
        with session_scope(ctx.db) as s:
            ProjectsRepo(s).delete(pid)
        try:
            storage.remove_tree(storage.project_dir(ctx.data_dir, pid))
        except OSError:
            log.exception("project %s deleted but its folder could not be removed", pid)
        return {"ok": True}

    def stats(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return dashboard_stats(s, ctx.data_dir)

    def settings_get(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return settings_repo.get_all(s)

    def settings_set(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return settings_repo.set_value(s, p.get("key"), p.get("value"))

    def models_list(p: dict) -> list[dict]:
        with session_scope(ctx.db) as s:
            return [model_to_dto(m) for m in ModelRegistryRepo(s).list()]

    def models_install(p: dict) -> dict:
        return install_from_directory(ctx.db, ctx.data_dir, Path(_required_str(p, "path")))

    def models_remove(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            ModelRegistryRepo(s).delete(_required_str(p, "id", 36), ctx.data_dir)
        return {"ok": True}

    def models_recommended(p: dict) -> dict:
        info = hardware.system_info()
        key = catalog.recommend(info["cpuThreads"], info["ramTotalBytes"])
        return {"modelKey": key, "reason": f"based on {info['cpuThreads']} CPU threads and available RAM"}

    def audio_probe(p: dict) -> dict:
        path = Path(_required_str(p, "path"))
        out: dict = {"fileName": path.name, "sizeBytes": path.stat().st_size if path.is_file() else 0}
        try:
            out.update(ok=True, info=probe(path).to_dto())
        except EngineError as e:
            out.update(ok=False, error={"code": e.code, "message": e.message})
        return out

    def recordings_list(p: dict) -> list[dict]:
        pid = _required_str(p, "projectId", 36)
        with session_scope(ctx.db) as s:
            return [recording_to_dto(r) for r in RecordingsRepo(s).list(pid)]

    def recordings_path(p: dict) -> dict:
        rid = _required_str(p, "id", 36)
        variant = p.get("variant", "original")
        with session_scope(ctx.db) as s:
            return {"path": RecordingsRepo(s).file_path(ctx.data_dir, rid, variant)}

    def recordings_peaks(p: dict) -> dict:
        import json

        rid = _required_str(p, "id", 36)
        with session_scope(ctx.db) as s:
            path = RecordingsRepo(s).file_path(ctx.data_dir, rid, "peaks")
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def audio_import(p: dict) -> list[dict]:
        pid = _required_str(p, "projectId", 36)
        paths = p.get("paths")
        if not isinstance(paths, list) or not 1 <= len(paths) <= 50 or not all(isinstance(x, str) and x for x in paths):
            raise InvalidParams("paths must be a list of 1 to 50 file paths")
        with session_scope(ctx.db) as s:
            ProjectsRepo(s).get(pid)
        return [ctx.jobs.submit("import_audio", pid, {"sourcePath": path}) for path in paths]

    def transcription_start(p: dict) -> dict:
        recording_id = _required_str(p, "recordingId", 36)
        model_id = _required_str(p, "modelId", 36)
        language = p.get("language")
        vocabulary_prompt = p.get("vocabularyPrompt")
        replace = _optional_bool(p, "replace", False)
        with session_scope(ctx.db) as s:
            recording = RecordingsRepo(s).get(recording_id)  # raises NOT_FOUND
            if ModelRegistryRepo(s).get(model_id).kind != "asr":  # get raises NOT_FOUND
                raise InvalidParams("Choose a transcription (Whisper) model")
            project_id = recording.project_id
            # Refuse here, at the RPC the renderer actually awaits, not only in the background job
            # (handlers.py keeps its own check too, as a race guard): the UI's replace-confirmation
            # flow needs `transcription.start` itself to throw ALREADY_TRANSCRIBED with the edited
            # count, or re-transcribing can never be confirmed from the UI (C1).
            if not replace:
                existing = list(
                    s.scalars(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id))
                )
                if existing:
                    edited = sum(1 for seg in existing if seg.is_user_modified)
                    raise EngineError(
                        "ALREADY_TRANSCRIBED",
                        "This recording already has transcript segments",
                        data={"editedSegments": edited},
                    )
        return ctx.jobs.submit(
            "transcribe",
            project_id,
            {
                "recordingId": recording_id,
                "modelId": model_id,
                "language": language,
                "vocabularyPrompt": vocabulary_prompt,
                "replace": replace,
            },
            recording_id=recording_id,
        )

    def audio_enhance(p: dict) -> dict:
        recording_id = _required_str(p, "recordingId", 36)
        intensity = _required_str(p, "intensity", 16)
        if intensity not in ("low", "medium", "high"):
            raise InvalidParams("intensity must be one of low, medium, high")
        with session_scope(ctx.db) as s:
            recording = RecordingsRepo(s).get(recording_id)  # raises NOT_FOUND
            project_id = recording.project_id
        return ctx.jobs.submit(
            "enhance",
            project_id,
            {"recordingId": recording_id, "intensity": intensity},
            recording_id=recording_id,
        )

    def diarization_start(p: dict) -> dict:
        recording_id = _required_str(p, "recordingId", 36)
        replace = _optional_bool(p, "replace", False)
        with session_scope(ctx.db) as s:
            recording = RecordingsRepo(s).get(recording_id)  # raises NOT_FOUND
            project_id = recording.project_id
            # Same shape as transcription.start's ALREADY_TRANSCRIBED: refuse at the RPC the renderer
            # awaits, with counts of the user work a re-run would discard, so the UI can ask before
            # replacing. The diarize handler re-checks this as a race guard.
            if not replace:
                summary = SpeakersRepo(s).user_work_summary(recording_id)
                if summary is not None:
                    raise already_diarized(summary)
        return ctx.jobs.submit(
            "diarize", project_id, {"recordingId": recording_id, "replace": replace}, recording_id=recording_id
        )

    def speakers_list(p: dict) -> list[dict]:
        rid = _required_str(p, "recordingId", 36)
        with session_scope(ctx.db) as s:
            return [speaker_to_dto(sp) for sp in SpeakersRepo(s).list(rid)]

    def speakers_rename(p: dict) -> dict:
        speaker_id = _required_str(p, "id", 36)
        display_name = p.get("displayName")
        if display_name is not None and (not isinstance(display_name, str) or len(display_name) > 200):
            raise InvalidParams("displayName must be a string of at most 200 characters, or null")
        with session_scope(ctx.db) as s:
            return speaker_to_dto(SpeakersRepo(s).rename(speaker_id, display_name))

    def speakers_merge(p: dict) -> dict:
        source_id = _required_str(p, "sourceId", 36)
        target_id = _required_str(p, "targetId", 36)
        with session_scope(ctx.db) as s:
            SpeakersRepo(s).merge(source_id, target_id)
        return {"ok": True}

    def speakers_reassign_segment(p: dict) -> dict:
        segment_id = _required_str(p, "segmentId", 36)
        speaker_id = _required_str(p, "speakerId", 36)
        with session_scope(ctx.db) as s:
            SpeakersRepo(s).reassign_segment(segment_id, speaker_id)
        return {"ok": True}

    def speakers_split(p: dict) -> dict:
        speaker_id = _required_str(p, "speakerId", 36)
        segment_ids = p.get("segmentIds")
        if (
            not isinstance(segment_ids, list)
            or not segment_ids
            or len(segment_ids) > 100_000
            or not all(isinstance(x, str) and 0 < len(x) <= 36 for x in segment_ids)
        ):
            raise InvalidParams("segmentIds must be a non-empty list of segment ids")
        with session_scope(ctx.db) as s:
            return speaker_to_dto(SpeakersRepo(s).split(speaker_id, segment_ids))

    def speaker_roles_list(p: dict) -> list[dict]:
        rid = _required_str(p, "recordingId", 36)
        with session_scope(ctx.db) as s:
            return [assignment_to_dto(a) for a in RolesRepo(s).list_for_recording(rid)]

    def speaker_roles_suggest(p: dict) -> list[dict]:
        rid = _required_str(p, "recordingId", 36)
        with session_scope(ctx.db) as s:
            RecordingsRepo(s).get(rid)  # raises NOT_FOUND
            return [assignment_to_dto(a) for a in RolesRepo(s).suggest(rid)]

    def speaker_roles_confirm(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return assignment_to_dto(RolesRepo(s).confirm(_required_str(p, "assignmentId", 36)))

    def speaker_roles_set(p: dict) -> dict:
        speaker_id = _required_str(p, "speakerId", 36)
        role = _required_str(p, "role", 16)
        custom = p.get("customRole")
        if custom is not None and (not isinstance(custom, str) or len(custom) > 64):
            raise InvalidParams("customRole must be a string of at most 64 characters, or null")
        with session_scope(ctx.db) as s:
            return assignment_to_dto(RolesRepo(s).set_by_user(speaker_id, role, custom))

    def topics_analyze(p: dict) -> dict:
        recording_id = _required_str(p, "recordingId", 36)
        replace = _optional_bool(p, "replace", False)
        model_id = p.get("modelId")
        if model_id is not None and (not isinstance(model_id, str) or len(model_id) > 36):
            raise InvalidParams("modelId must be a string")
        language = p.get("language", "auto")
        if language not in ("ar", "en", "auto"):
            raise InvalidParams("language must be ar, en or auto")
        with session_scope(ctx.db) as s:
            project_id = RecordingsRepo(s).get(recording_id).project_id
            if not replace:
                work = TopicsRepo(s).user_work(recording_id)
                if work is not None:
                    raise already_analyzed(work)
        return ctx.jobs.submit(
            "analyze_topics",
            project_id,
            {"recordingId": recording_id, "replace": replace, "modelId": model_id, "language": language},
            recording_id=recording_id,
        )

    def topics_list(p: dict) -> list[dict]:
        rid = _required_str(p, "recordingId", 36)
        with session_scope(ctx.db) as s:
            repo = TopicsRepo(s)
            return [repo.to_dto(t) for t in repo.for_recording(rid)]

    def topics_rename(p: dict) -> dict:
        tid = _required_str(p, "id", 36)
        title = p.get("title")
        if title is not None and (not isinstance(title, str) or len(title) > 200):
            raise InvalidParams("title must be a string of at most 200 characters, or null")
        with session_scope(ctx.db) as s:
            repo = TopicsRepo(s)
            return repo.to_dto(repo.rename(tid, title))

    def topics_merge(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            repo = TopicsRepo(s)
            return repo.to_dto(repo.merge(_required_str(p, "targetId", 36), _required_str(p, "sourceId", 36)))

    def topics_split(p: dict) -> dict:
        title = p.get("title") or "New topic"
        if not isinstance(title, str) or len(title) > 200:
            raise InvalidParams("title must be a string of at most 200 characters")
        with session_scope(ctx.db) as s:
            repo = TopicsRepo(s)
            return repo.to_dto(repo.split(_required_str(p, "id", 36), _required_str(p, "atSegmentId", 36), title))

    def topics_reorder(p: dict) -> dict:
        rid = _required_str(p, "recordingId", 36)
        ids = p.get("orderedIds")
        if not isinstance(ids, list) or not all(isinstance(x, str) and len(x) <= 36 for x in ids) or len(ids) > 10_000:
            raise InvalidParams("orderedIds must be a list of topic ids")
        with session_scope(ctx.db) as s:
            TopicsRepo(s).reorder(rid, ids)
        return {"ok": True}

    def topics_summaries(p: dict) -> list[dict]:
        with session_scope(ctx.db) as s:
            return [summary_to_dto(x) for x in TopicsRepo(s).summaries(_required_str(p, "topicId", 36))]

    def topics_edit_summary(p: dict) -> dict:
        tid = _required_str(p, "topicId", 36)
        statements = p.get("statements")
        ok = (
            isinstance(statements, list)
            and len(statements) <= 500
            and all(
                isinstance(st, dict)
                and isinstance(st.get("text"), str)
                and 0 < len(st["text"].strip()) <= 1000
                and isinstance(st.get("segmentIds"), list)
                and all(isinstance(x, str) for x in st["segmentIds"])
                for st in statements
            )
        )
        if not ok:
            raise InvalidParams("statements must be a list of {text, segmentIds}")
        clean = [{"text": st["text"].strip(), "segmentIds": list(dict.fromkeys(st["segmentIds"]))} for st in statements]
        with session_scope(ctx.db) as s:
            repo = TopicsRepo(s)
            latest = repo.summaries(tid)
            language = latest[-1].language if latest else "en"
            return summary_to_dto(repo.add_summary(tid, language, clean, ai=False, model_id=None))

    def topics_regenerate(p: dict) -> dict:
        tid = _required_str(p, "topicId", 36)
        with session_scope(ctx.db) as s:
            topic = TopicsRepo(s).get(tid)
            rec = RecordingsRepo(s).get(topic.recording_id)
            project_id, recording_id = rec.project_id, rec.id
        return ctx.jobs.submit("summarize_topic", project_id, {"topicId": tid}, recording_id=recording_id)

    def reports_export(p: dict) -> dict:
        rid = _required_str(p, "recordingId", 36)
        dest = _required_str(p, "destPath", 4096)
        return export_report(
            ctx.db,
            rid,
            dest,
            report_type=p.get("reportType", "A"),
            template=p.get("template", "standard"),
            language=p.get("language", "en"),
            user_logo=branding.report_logo_path(ctx.data_dir),
        )

    def branding_get(p: dict) -> dict:
        return branding.get_branding(ctx.data_dir)

    def branding_set_report_logo(p: dict) -> dict:
        return branding.set_report_logo(ctx.data_dir, _required_str(p, "path", 4096))

    def branding_remove_report_logo(p: dict) -> dict:
        return branding.remove_report_logo(ctx.data_dir)

    def transcripts_list(p: dict) -> list[dict]:
        rid = _required_str(p, "recordingId", 36)
        with session_scope(ctx.db) as s:
            return [segment_to_dto(seg) for seg in TranscriptsRepo(s).list(rid)]

    def transcripts_update_segment(p: dict) -> dict:
        seg_id = _required_str(p, "id", 36)
        edited_text = p.get("editedText")
        if not isinstance(edited_text, str):
            raise InvalidParams("editedText must be a string")
        with session_scope(ctx.db) as s:
            return segment_to_dto(TranscriptsRepo(s).update_text(seg_id, edited_text))

    def transcripts_reset_segment(p: dict) -> dict:
        with session_scope(ctx.db) as s:
            return segment_to_dto(TranscriptsRepo(s).reset(_required_str(p, "id", 36)))

    def jobs_list(p: dict) -> list[dict]:
        pid = p.get("projectId")
        status = p.get("status")
        if pid is not None and not isinstance(pid, str):
            raise InvalidParams("projectId must be a string")
        if status is not None and status not in ("queued", "running", "completed", "failed", "cancelled"):
            raise InvalidParams("invalid status")
        return ctx.jobs.list(pid, status, _optional_int(p, "limit", 100, 1, 500))

    def jobs_cancel(p: dict) -> dict:
        return ctx.jobs.cancel(_required_str(p, "id", 36))

    def start_live(p: dict) -> dict:
        pid = _required_str(p, "projectId", 36)
        rate = _optional_int(p, "sampleRate", 0, 8000, 192000)
        channels = _optional_int(p, "channels", 1, 1, 1)
        return ctx.live.start(pid, rate, channels)

    def append_live(p: dict) -> dict:
        rid = _required_str(p, "recordingId", 36)
        seq = _optional_int(p, "seq", -1, 0, 2**31)
        try:
            pcm = base64.b64decode(_required_str(p, "pcm", 4 * 1024 * 1024), validate=True)
        except binascii.Error:
            raise InvalidParams("pcm must be base64") from None
        return {"bytes": ctx.live.append(rid, seq, pcm)}

    def finish_live(p: dict) -> dict:
        return ctx.live.finish(_required_str(p, "recordingId", 36))

    def discard_live(p: dict) -> dict:
        ctx.live.discard(_required_str(p, "recordingId", 36))
        return {"ok": True}

    server.register("recordings.start_live", start_live)
    server.register("recordings.append", append_live)
    server.register("recordings.finish_live", finish_live)
    server.register("recordings.discard_live", discard_live)

    def projects_export(p: dict) -> dict:
        pid = _required_str(p, "projectId", 36)
        dest = archive.validate_dest(p.get("destPath"))
        with session_scope(ctx.db) as s:
            ProjectsRepo(s).get(pid)
        return ctx.jobs.submit("export_project", pid, {"destPath": str(dest)})

    def projects_restore(p: dict) -> dict:
        path = Path(_required_str(p, "archivePath"))
        if not path.is_file():
            raise EngineError("FILE_NOT_FOUND", "The backup file was not found")
        return ctx.jobs.submit("restore_project", None, {"archivePath": str(path)})

    server.register("projects.export", projects_export)
    server.register("projects.restore", projects_restore)
    server.register("projects.get", projects_get)
    server.register("projects.rename", projects_rename)
    server.register("projects.set_archived", projects_set_archived)
    server.register("projects.delete", projects_delete)
    server.register("audio.import", audio_import)
    server.register("jobs.list", jobs_list)
    server.register("jobs.cancel", jobs_cancel)
    server.register("audio.probe", audio_probe)
    server.register("recordings.list", recordings_list)
    server.register("recordings.path", recordings_path)
    server.register("recordings.peaks", recordings_peaks)
    server.register("system.shutdown", shutdown)
    server.register("projects.create", projects_create)
    server.register("projects.list", projects_list)
    server.register("dashboard.stats", stats)
    server.register("reports.export", reports_export)
    server.register("branding.get", branding_get)
    server.register("branding.setReportLogo", branding_set_report_logo)
    server.register("branding.removeReportLogo", branding_remove_report_logo)
    server.register("topics.analyze", topics_analyze)
    server.register("topics.list", topics_list)
    server.register("topics.rename", topics_rename)
    server.register("topics.merge", topics_merge)
    server.register("topics.split", topics_split)
    server.register("topics.reorder", topics_reorder)
    server.register("topics.summaries", topics_summaries)
    server.register("topics.editSummary", topics_edit_summary)
    server.register("topics.regenerate", topics_regenerate)
    server.register("settings.get", settings_get)
    server.register("settings.set", settings_set)
    server.register("models.list", models_list)
    server.register("models.install", models_install)
    server.register("models.remove", models_remove)
    server.register("models.recommended", models_recommended)
    server.register("transcription.start", transcription_start)
    server.register("audio.enhance", audio_enhance)
    server.register("transcripts.list", transcripts_list)
    server.register("transcripts.updateSegment", transcripts_update_segment)
    server.register("transcripts.resetSegment", transcripts_reset_segment)
    server.register("diarization.start", diarization_start)
    server.register("speakers.list", speakers_list)
    server.register("speakers.rename", speakers_rename)
    server.register("speakers.merge", speakers_merge)
    server.register("speakers.reassignSegment", speakers_reassign_segment)
    server.register("speakers.split", speakers_split)
    server.register("speakerRoles.list", speaker_roles_list)
    server.register("speakerRoles.suggest", speaker_roles_suggest)
    server.register("speakerRoles.confirm", speaker_roles_confirm)
    server.register("speakerRoles.set", speaker_roles_set)
