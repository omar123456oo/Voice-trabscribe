"""Test double for the AI engine. Behaviour is selected with FAKE_MODE.

normal          send engine.ready, answer requests (echo), exit on system.shutdown / EOF
noise           like normal but writes a non-JSON line to stdout first
crash           exit with code 3 immediately
ignore-shutdown answer system.shutdown but keep running and ignore stdin EOF
silent          never send engine.ready

In "normal" mode (and all the others above crash/silent), a handful of methods used by the
Playwright E2E suite are faked statefully, in-memory, so a transcription flow can be exercised
end to end without a real faster-whisper model: projects.*, audio.probe, audio.import,
recordings.list, models.list, transcription.start, transcripts.list, transcripts.updateSegment,
jobs.list. Everything else keeps the original generic echo behaviour.
"""

import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone

mode = os.environ.get("FAKE_MODE", "normal")
counter = os.environ.get("FAKE_COUNTER")
if counter:
    with open(counter, "a", encoding="utf-8") as f:
        f.write("start\n")

if mode == "crash":
    sys.exit(3)


def send(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if mode == "noise":
    sys.stdout.write("this is not json\n")
    sys.stdout.flush()

if mode != "silent":
    send({"jsonrpc": "2.0", "method": "engine.ready", "params": {"engineVersion": "fake", "schemaRevision": "0001"}})


# --- Stateful fakes for the E2E transcription flow -------------------------------------------


class AppError(Exception):
    def __init__(self, code: str, message: str, data: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


PROJECTS: dict[str, dict] = {}
RECORDINGS: dict[str, dict] = {}
JOBS: dict[str, dict] = {}
SEGMENTS: dict[str, dict] = {}
MODEL = {
    "id": str(uuid.uuid4()),
    "kind": "asr",
    "name": "whisper-small",
    "version": "1",
    "sizeBytes": 1000,
    "licence": "MIT",
    "status": "installed",
    "installedAt": now_iso(),
}


def make_job(job_type: str, project_id, recording_id, label) -> dict:
    job_id = str(uuid.uuid4())
    job = {
        "id": job_id,
        "projectId": project_id,
        "recordingId": recording_id,
        "jobType": job_type,
        "label": label,
        "status": "completed",
        "progress": 1,
        "stage": None,
        "errorMessage": None,
        "createdAt": now_iso(),
        "startedAt": now_iso(),
        "finishedAt": now_iso(),
    }
    JOBS[job_id] = job
    return job


def fake_projects_create(p):
    proj = {
        "id": str(uuid.uuid4()),
        "name": p["name"],
        "description": p.get("description") or None,
        "status": "active",
        "createdAt": now_iso(),
        "updatedAt": now_iso(),
    }
    PROJECTS[proj["id"]] = proj
    return proj


def fake_projects_list(p):
    return list(PROJECTS.values())


def fake_projects_get(p):
    proj = PROJECTS.get(p["id"])
    if proj is None:
        raise AppError("NOT_FOUND", "project not found")
    return proj


def fake_audio_probe(p):
    path = p["path"]
    size = os.path.getsize(path) if os.path.exists(path) else 0
    return {
        "fileName": os.path.basename(path),
        "sizeBytes": size,
        "ok": True,
        "info": {"format": "wav", "codec": "pcm_s16le", "durationMs": 6000, "sampleRate": 16000, "channels": 1},
    }


def fake_audio_import(p):
    project_id = p["projectId"]
    jobs = []
    for path in p["paths"]:
        rec_id = str(uuid.uuid4())
        size = os.path.getsize(path) if os.path.exists(path) else 0
        rec = {
            "id": rec_id,
            "projectId": project_id,
            "source": "import",
            "fileName": os.path.basename(path),
            "format": "wav",
            "codec": "pcm_s16le",
            "durationMs": 6000,
            "sampleRate": 16000,
            "channels": 1,
            "sizeBytes": size,
            "status": "imported",
            "note": None,
            "createdAt": now_iso(),
        }
        RECORDINGS[rec_id] = rec
        jobs.append(make_job("import_audio", project_id, rec_id, rec["fileName"]))
    return jobs


def fake_recordings_list(p):
    project_id = p["projectId"]
    return [r for r in RECORDINGS.values() if r["projectId"] == project_id]


def fake_models_list(p):
    return [MODEL]


def fake_jobs_list(p):
    out = list(JOBS.values())
    project_id = p.get("projectId")
    if project_id:
        out = [j for j in out if j["projectId"] == project_id]
    return out


def fake_transcription_start(p):
    rec = RECORDINGS.get(p["recordingId"])
    if rec is None:
        raise AppError("NOT_FOUND", "recording not found")
    existing = [s for s in SEGMENTS.values() if s["recordingId"] == rec["id"]]
    # Mirror the real engine (app/api/methods.py's transcription_start, C1 fix): refuse to
    # re-transcribe a recording that already has segments unless the caller explicitly sends
    # `replace: true`, and report how many were hand-edited so the renderer's replace-confirmation
    # dialog has something to show.
    if existing and not p.get("replace"):
        edited = sum(1 for s in existing if s["isUserModified"])
        raise AppError("ALREADY_TRANSCRIBED", "This recording already has transcript segments", {"editedSegments": edited})
    rec["status"] = "processed"
    for seg_id in [sid for sid, s in SEGMENTS.items() if s["recordingId"] == rec["id"]]:
        del SEGMENTS[seg_id]
    canned = [(0, 2000, "Good morning, this is the first segment."), (2000, 4500, "And this is the second one.")]
    for seq, (start_ms, end_ms, text) in enumerate(canned):
        seg_id = str(uuid.uuid4())
        SEGMENTS[seg_id] = {
            "id": seg_id,
            "recordingId": rec["id"],
            "speakerId": None,
            "seq": seq,
            "startMs": start_ms,
            "endMs": end_ms,
            "originalText": text,
            "editedText": None,
            "language": None,
            "confidence": 0.9,
            "isOverlap": False,
            "isUserModified": False,
            "updatedAt": now_iso(),
        }
    return make_job("transcribe", rec["projectId"], rec["id"], rec["fileName"])


def fake_transcripts_list(p):
    recording_id = p["recordingId"]
    return [s for s in SEGMENTS.values() if s["recordingId"] == recording_id]


def fake_transcripts_update_segment(p):
    seg = SEGMENTS.get(p["id"])
    if seg is None:
        raise AppError("NOT_FOUND", "segment not found")
    seg["editedText"] = p["editedText"]
    seg["isUserModified"] = True
    seg["updatedAt"] = now_iso()
    return seg


FAKE_HANDLERS = {
    "projects.create": fake_projects_create,
    "projects.list": fake_projects_list,
    "projects.get": fake_projects_get,
    "audio.probe": fake_audio_probe,
    "audio.import": fake_audio_import,
    "recordings.list": fake_recordings_list,
    "models.list": fake_models_list,
    "jobs.list": fake_jobs_list,
    "transcription.start": fake_transcription_start,
    "transcripts.list": fake_transcripts_list,
    "transcripts.updateSegment": fake_transcripts_update_segment,
}


for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "sleep":
        time.sleep(msg["params"]["seconds"])
    if method == "fail":
        send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32000, "message": "nope", "data": {"code": "NOT_FOUND"}}})
        continue
    if method == "notify":
        send({"jsonrpc": "2.0", "method": "job.updated", "params": msg.get("params")})
    if method == "die":
        sys.exit(4)
    if method in FAKE_HANDLERS:
        try:
            result = FAKE_HANDLERS[method](msg.get("params") or {})
        except AppError as e:
            err_data = {"code": e.code}
            if e.data:
                err_data["data"] = e.data
            send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32000, "message": e.message, "data": err_data}})
            continue
        send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
        continue
    send({"jsonrpc": "2.0", "id": msg["id"], "result": {"method": method, "params": msg.get("params")}})
    if method == "system.shutdown" and mode != "ignore-shutdown":
        sys.exit(0)

if mode == "ignore-shutdown":
    while True:
        time.sleep(1)
