# Phase 3 — Transcription Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn a recording into an editable Arabic/English/mixed transcript: install and manage faster-whisper ASR models offline, run transcription as a cancellable background job with timestamps and confidence per segment, and let the user read, edit and audio-sync the result without ever losing the AI's original output.

**Architecture:** Builds on Phase 1 (engine, IPC, schema) and Phase 2 (jobs, project/recording storage). The `model_registry` and `transcript_segments` tables already exist in migration `0001` — no schema change is needed. A new `app/model_registry/` package installs model files from a local directory the user points at (never downloaded by the shipped app) and verifies them by SHA-256, mirroring how `vendor/ffmpeg` is fetched for development. A new `app/transcription/` package wraps `faster-whisper` behind an injectable factory (so tests never load a real model) and a `transcribe` job handler that decodes audio once through the engine's existing `ffmpeg` wrapper, feeds the resulting PCM to the model, and writes one `transcript_segments` row per segment as it streams in. The renderer gets a Model Manager screen and a transcript panel inside the existing project page.

**Tech Stack:** Phase 1 + 2 stack + `faster-whisper` (CTranslate2, MIT, multilingual — never the `.en`-suffixed English-only variants) and `numpy`, decoding through the already-vendored FFmpeg (no PyAV dependency). Dev-only: `jiwer` for the WER/CER evaluation script, Hugging Face `google/fleurs` (CC-BY-4.0, ungated) for evaluation audio.

**Spec:** `docs/superpowers/plans/2026-12-04-roadmap.md` §4 (AI components, ASR row), §5 (Phase 3 row), §6 item 1 (Pilot/GCI rules — out of scope here, Phase 4). `DATABASE_DESIGN.md` §3 `transcript_segments`, `model_registry`.

## Global Constraints

- All Phase 1 and 2 constraints still apply (security flags, no network listener, UTF-8, cross-platform, no mock data, commercial licences, never overwrite original audio).
- **No account-gated downloads, ever.** Model files are installed from a local directory the user (or developer) already has; the shipped app never fetches a model over the network. The dev fetch script downloads only from the public, ungated Hugging Face file URLs of MIT-licensed `Systran/faster-whisper-*` repos.
- Only multilingual Whisper models (no `.en`-suffixed weights) — the app must transcribe Arabic, English and code-switched mixed speech in one recording.
- One ASR model loaded at a time; it is released (`del`, no cached singleton across jobs) when a transcription job ends, since the target hardware floor is 4 cores / 8 GB RAM with no GPU.
- `transcript_segments.original_text` is written once by the job and never updated afterward. Edits go only to `edited_text`; `is_user_modified` is the single source of truth for "has this segment been touched".
- Re-transcribing a recording that already has segments must not silently discard user edits: the job handler refuses unless the caller explicitly asks to replace, and the RPC layer reports how many edited segments would be lost so the UI can warn before asking again.
- A model file is copied into `<dataDir>/models/<kind>/<name>-<version>/` and verified by SHA-256 against its package manifest *before* any `model_registry` row is inserted — exactly like `audio.probe` runs before an import's `Recording` row exists.
- Progress notifications at most 4/s per job (existing `JobManager` throttle; no change needed).
- faster-whisper never decodes audio itself — the job handler pipes 16 kHz mono `f32le` PCM out of the engine's existing `app/audio/ffmpeg.popen_ffmpeg`, so FFmpeg stays the single decode authority already documented in `ARCHITECTURE.md`.
- "Chunked long-file processing" (roadmap §5) is met by streaming segments one at a time out of `faster-whisper`'s own generator (never materialising the whole transcript in memory before writing it) plus `vad_filter=True` to skip silence, not by re-implementing fixed-size audio chunking ourselves. A 60-minute file's decoded PCM (~230 MB at 16 kHz float32) is the only large buffer held at once; this is a reasoned bound against the 8 GB floor, not something a CI test can exercise, so Task 10 records it in Known limitations rather than a test.

## Review Focus

1. **A corrupt/too-quiet/silent recording is sent to transcribe:** the job must fail with a clear message, not crash the worker thread or leave a half-written transcript. Test in Task 5.
2. **The user edits a segment, then re-transcribes:** without `replace: true` the job is refused and no rows are touched; with `replace: true`, old segments (edited or not) are deleted and replaced, and the RPC response before that point told the caller how many edits it would lose. Tests in Tasks 5 and 6.
3. **A model package directory is tampered with or incomplete** (missing file, wrong hash, missing manifest): `models.install` rejects it before copying anything into the data directory, and no partial `model_registry` row or partial model files are left behind. Test in Task 2.
4. **The app is closed (or the job manager is stopped) mid-transcription:** `recover_interrupted` already marks the job failed; the handler's cleanup must remove the partial segments it had written so a retry starts clean, not with duplicate/double segments. Test in Task 5.
5. **A segment's `edited_text` is cleared back to original:** `transcripts.resetSegment` must restore the exact `playable`/display behaviour of an unedited segment (`edited_text = NULL`, `is_user_modified = false`), not just blank text. Test in Task 6.

---

### Task 1: ASR dependency, model catalog, dev fetch script

**Files:**
- Modify: `services/ai-engine/pyproject.toml` (add `faster-whisper`, `numpy` to `dependencies`; add `jiwer` to the `dev` group)
- Create: `services/ai-engine/app/model_registry/__init__.py`
- Create: `services/ai-engine/app/model_registry/catalog.py`
- Create: `scripts/fetch-models.mjs`
- Test: `services/ai-engine/tests/test_model_catalog.py`

**Interfaces:**
- Produces: `catalog.ASR_MODELS: dict[str, ModelSpec]` (keys `"small"`, `"medium"`, `"large-v3-turbo"`, `"large-v3"`); `ModelSpec` has `name: str`, `version: str`, `licence: str`, `min_ram_gb: int` (for recommendation in Task 3).
- Produces: `catalog.recommend(cpu_threads: int, ram_total_bytes: int) -> str` — returns a catalog key.

- [ ] **Step 1: Write the failing test**

```python
def test_recommend_picks_small_for_low_end_hardware():
    from app.model_registry.catalog import recommend
    assert recommend(cpu_threads=4, ram_total_bytes=8 * 1024**3) == "small"

def test_recommend_picks_larger_model_for_strong_hardware():
    from app.model_registry.catalog import recommend
    assert recommend(cpu_threads=16, ram_total_bytes=32 * 1024**3) in ("medium", "large-v3-turbo", "large-v3")
```

- [ ] **Step 2: Run test to verify it fails** — `uv run pytest tests/test_model_catalog.py -v` — expect FAIL, `ModuleNotFoundError`.

- [ ] **Step 3: Implement `catalog.py`.** Four entries as listed above, licence `"MIT"` for all. `recommend()`: `<=4` threads or `<=8` GiB RAM → `"small"`; `<=8` threads or `<=16` GiB RAM → `"medium"`; otherwise `"large-v3-turbo"`. (No entry needs 100% accuracy here — it only has to pick something sane on both ends; Task 3 wires it to real hardware.)

- [ ] **Step 4: Run test to verify it passes.**

- [ ] **Step 5: Add `faster-whisper`, `numpy`, `jiwer` and resolve the lockfile.**

Run: `cd services/ai-engine && uv add faster-whisper numpy && uv add --dev jiwer`
Expected: `uv.lock` updated, `uv run pytest -q` still green.

- [ ] **Step 6: Write `scripts/fetch-models.mjs`** (same shape as `scripts/fetch-ffmpeg.mjs`): for a given catalog key, download the CTranslate2 model files of `Systran/faster-whisper-<key>` from `https://huggingface.co/Systran/faster-whisper-<key>/resolve/main/<file>` for `config.json`, `model.bin`, `tokenizer.json`, `vocabulary.json`; compute each file's SHA-256; write `manifest.json` (`{ "id": "asr-<key>", "kind": "asr", "name": "whisper-<key>", "version": "<HF commit sha, first 10 chars>", "licence": "MIT", "files": [{ "name", "sha256", "sizeBytes" }] }`) into `vendor/models/asr/whisper-<key>/`. Usage: `node scripts/fetch-models.mjs --model small`. No Hugging Face token/login used anywhere.
- [ ] **Step 7: Add an `fetch:models` script entry to the root `package.json`** pointing at `scripts/fetch-models.mjs`.
- [ ] **Step 8: Commit.**

```bash
git add services/ai-engine/pyproject.toml services/ai-engine/uv.lock services/ai-engine/app/model_registry services/ai-engine/tests/test_model_catalog.py scripts/fetch-models.mjs package.json
git commit -m "feat(engine): ASR model catalog and dev fetch script"
```

---

### Task 2: Model registry — install, list, remove

**Files:**
- Create: `services/ai-engine/app/model_registry/install.py`
- Create: `services/ai-engine/app/database/repositories/model_registry.py`
- Modify: `services/ai-engine/app/api/methods.py` (register `models.list`, `models.install`, `models.remove`, `models.recommended`)
- Test: `services/ai-engine/tests/test_model_registry.py`

**Interfaces:**
- Consumes: `catalog.ASR_MODELS`, `catalog.recommend` (Task 1); `app.system.hardware.system_info()` (existing) for `models.recommended`.
- Produces: `install.install_from_directory(db, data_dir: Path, src_dir: Path) -> dict` (a `model_registry` row dto); raises `EngineError("MODEL_PACKAGE_INVALID", ...)` on a missing/malformed manifest and `EngineError("MODEL_HASH_MISMATCH", ...)` on a bad file hash — both *before* copying or inserting anything.
- Produces: `ModelRegistryRepo(session)` with `list() -> list[ModelRegistryEntry]`, `get(id) -> ModelRegistryEntry`, `delete(id) -> None` (also removes the files under `<dataDir>/models/...`).
- Produces: `model_to_dto(m: ModelRegistryEntry) -> dict` with camelCase keys matching the future `modelSchema` (Task 7): `id, kind, name, version, sizeBytes, licence, status, installedAt`.

- [ ] **Step 1: Write the failing tests** (use `tmp_path` for both the "package" source directory and the data dir; build a tiny fake manifest + two small files, no real model weights):

```python
def test_install_verifies_and_registers(tmp_path):
    src = _make_fake_package(tmp_path / "pkg", files={"a.bin": b"hello", "b.json": b"{}"})
    entry = install_from_directory(db, tmp_path / "data", src)
    assert entry["status"] == "verified"
    assert (tmp_path / "data" / "models" / "asr" / f"{entry['name']}-{entry['version']}" / "a.bin").read_bytes() == b"hello"

def test_install_rejects_tampered_file_before_copying(tmp_path):
    src = _make_fake_package(tmp_path / "pkg", files={"a.bin": b"hello"})
    (src / "a.bin").write_bytes(b"tampered")
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", src)
    assert e.value.code == "MODEL_HASH_MISMATCH"
    assert not (tmp_path / "data" / "models").exists()

def test_install_rejects_missing_manifest(tmp_path):
    with pytest.raises(EngineError) as e:
        install_from_directory(db, tmp_path / "data", tmp_path / "empty")
    assert e.value.code == "MODEL_PACKAGE_INVALID"

def test_remove_deletes_row_and_files(tmp_path):
    entry = install_from_directory(db, tmp_path / "data", _make_fake_package(tmp_path / "pkg2", files={"a.bin": b"x"}))
    with session_scope(db) as s:
        ModelRegistryRepo(s).delete(entry["id"])
    assert not (tmp_path / "data" / "models" / "asr").exists()
```

(`_make_fake_package` is a small test helper that writes the files then a `manifest.json` with real SHA-256s computed from the same bytes.)

- [ ] **Step 2: Run tests to verify they fail.**
- [ ] **Step 3: Implement `install.py` and `model_registry.py` repo** as specified above. Hash every listed file in `src_dir` against the manifest before touching `data_dir`; only then copy into `<dataDir>/models/<kind>/<name>-<version>/` and insert the row with `status="verified"`.
- [ ] **Step 4: Run tests to verify they pass.**
- [ ] **Step 5: Register RPC methods in `methods.py`:**
  - `models.list(p)` → `[model_to_dto(m) for m in ModelRegistryRepo(s).list()]`
  - `models.install(p)` → `p["path"]` (an already-resolved filesystem path, same trust boundary as `audio.import`'s `paths`) → `install_from_directory(...)` → dto
  - `models.remove(p)` → `ModelRegistryRepo(s).delete(p["id"])` → `{"ok": True}`
  - `models.recommended(p)` → `{"modelKey": catalog.recommend(info["cpuThreads"], info["ramTotalBytes"]), "reason": "..."}` using `system_info()`
  - Add `test_models_rpc.py` RPC-roundtrip tests for all four, following the existing `test_projects_rpc.py` style.
- [ ] **Step 6: Commit.**

---

### Task 3: WhisperEngine wrapper

**Files:**
- Create: `services/ai-engine/app/transcription/__init__.py`
- Create: `services/ai-engine/app/transcription/whisper_engine.py`
- Test: `services/ai-engine/tests/test_whisper_engine.py`

**Interfaces:**
- Produces: `class WhisperEngine` — `__init__(self, model_dir: str | Path, compute_type: str = "int8", cpu_threads: int = 4)`; `transcribe(self, pcm_f32: "np.ndarray[np.float32]", language: str | None, initial_prompt: str | None, vad_filter: bool = True) -> tuple[Iterator[dict], dict]`. Each yielded dict: `{"startMs": int, "endMs": int, "text": str, "confidence": float, "language": str}`. The second return value is `{"language": str, "languageProbability": float}` for the whole file.
- Produces: `decode_to_pcm(path: Path, sample_rate: int = 16000) -> "np.ndarray[np.float32]"` — uses `app.audio.ffmpeg.popen_ffmpeg(["-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(sample_rate), "-"])`, reads stdout fully, `np.frombuffer(..., dtype="<f4")`.
- Consumes: `app.audio.ffmpeg.popen_ffmpeg` (existing).

This task does not call a real model in its tests — it tests `decode_to_pcm` against a real small WAV fixture (reuse the `tone()` helper pattern from `test_live_recording.py`) and tests the confidence/timestamp conversion as a pure function the real `transcribe()` also uses internally, so the conversion logic is covered without downloading model weights.

- [ ] **Step 1: Write the failing tests**

```python
def test_decode_to_pcm_matches_known_tone(tmp_path):
    path = tmp_path / "a.wav"
    _write_wav(path, tone(1000, freq=440.0))  # 1 s @ 16 kHz mono, written directly, no ffmpeg needed to build the fixture
    pcm = decode_to_pcm(path, sample_rate=16000)
    assert pcm.dtype == np.float32
    assert 15800 <= len(pcm) <= 16200  # ~1 s of samples, allowing for ffmpeg's own resampler edge behaviour

def test_segment_confidence_from_avg_logprob():
    assert whisper_engine._confidence(avg_logprob=0.0) == pytest.approx(1.0)
    assert 0.0 <= whisper_engine._confidence(avg_logprob=-5.0) <= 0.1
```

- [ ] **Step 2: Run tests to verify they fail.**
- [ ] **Step 3: Implement `decode_to_pcm` and `_confidence(avg_logprob: float) -> float`** as `min(1.0, max(0.0, math.exp(avg_logprob)))`. Implement `WhisperEngine.__init__` storing a lazily-created `faster_whisper.WhisperModel(str(model_dir), device="cpu", compute_type=compute_type, cpu_threads=cpu_threads)` and `transcribe()` calling `self._model.transcribe(pcm_f32, language=language, initial_prompt=initial_prompt, vad_filter=vad_filter)`, converting each `faster_whisper.transcribe.Segment` to the dict shape above (`startMs = round(segment.start * 1000)`, etc.), yielding lazily (a generator, not a list) so a caller can check cancellation between segments.
- [ ] **Step 4: Run tests to verify they pass.**
- [ ] **Step 5: Commit.**

---

### Task 4: `transcribe` job handler

**Files:**
- Create: `services/ai-engine/app/transcription/handlers.py`
- Modify: `services/ai-engine/app/processing/registry.py` (`build_job_manager` gets a `whisper_factory` parameter; registers `"transcribe"`)
- Test: `services/ai-engine/tests/test_transcription_jobs.py`

**Interfaces:**
- Consumes: `WhisperEngine`, `decode_to_pcm` (Task 3); `ModelRegistryRepo` (Task 2); `TranscriptSegment`, `Recording` models; `JobContext` (existing, unchanged).
- Produces: `handlers.make_transcribe_handler(whisper_factory: Callable[[Path, str], "WhisperEngineLike"]) -> Handler`. `WhisperEngineLike` only needs a `.transcribe(pcm, language, initial_prompt, vad_filter) -> (Iterator[dict], dict)` method — tests pass a fake with no real model.
- Produces: `handlers.cleanup_transcribe(ctx: JobContext, recording_id: str | None) -> None` — deletes any `TranscriptSegment` rows for that recording (used both for interrupted-job recovery and for an exception inside the handler itself).
- Job params (`ProcessingJob.params_json`): `{"recordingId": str, "modelId": str, "language": "ar"|"en"|"auto", "vocabularyPrompt": str | None, "replace": bool}`. `job_to_dto`'s existing `_label()` helper does not need a new key for this job type — leave `label` `None` for `transcribe` jobs (no `sourcePath`/`archivePath`/`destPath` key), so no change is needed there.

- [ ] **Step 1: Write the failing tests** (fake factory returns a stub engine whose `transcribe()` yields two canned segments):

```python
def _fake_factory(segments):
    def factory(model_dir, compute_type):
        class Fake:
            def transcribe(self, pcm, language, initial_prompt, vad_filter=True):
                return iter(segments), {"language": "ar", "languageProbability": 0.9}
        return Fake()
    return factory

def test_transcribe_writes_segments_in_order(env_with_recording):
    ctx, recording_id = env_with_recording
    segs = [
        {"startMs": 0, "endMs": 500, "text": "hello", "confidence": 0.95, "language": "en"},
        {"startMs": 500, "endMs": 1000, "text": "world", "confidence": 0.90, "language": "en"},
    ]
    handler = make_transcribe_handler(_fake_factory(segs))
    result = handler(ctx)
    with session_scope(ctx.db) as s:
        rows = list(s.scalars(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id).order_by(TranscriptSegment.seq)))
        assert [r.original_text for r in rows] == ["hello", "world"]
        assert rows[0].edited_text is None and rows[0].is_user_modified is False
        rec = s.get(Recording, recording_id)
        assert rec.status == "processed"

def test_transcribe_refuses_to_replace_edited_segments_without_flag(env_with_transcribed_and_edited_recording):
    ctx, recording_id = env_with_transcribed_and_edited_recording  # fixture: one segment with is_user_modified=True
    handler = make_transcribe_handler(_fake_factory([]))
    with pytest.raises(EngineError) as e:
        handler(ctx)  # ctx.params has no "replace" key / replace=False
    assert e.value.code == "ALREADY_TRANSCRIBED"
    assert e.value.data["editedSegments"] == 1

def test_transcribe_replace_true_deletes_old_segments_first(env_with_transcribed_and_edited_recording):
    ctx, recording_id = env_with_transcribed_and_edited_recording
    ctx.params["replace"] = True
    handler = make_transcribe_handler(_fake_factory([{"startMs": 0, "endMs": 100, "text": "new", "confidence": 0.9, "language": "en"}]))
    handler(ctx)
    with session_scope(ctx.db) as s:
        rows = list(s.scalars(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)))
        assert [r.original_text for r in rows] == ["new"]

def test_cleanup_transcribe_removes_partial_segments(env_with_recording):
    ctx, recording_id = env_with_recording
    with session_scope(ctx.db) as s:
        s.add(TranscriptSegment(recording_id=recording_id, seq=0, start_ms=0, end_ms=100, original_text="partial"))
    cleanup_transcribe(ctx, recording_id)
    with session_scope(ctx.db) as s:
        assert s.scalar(select(TranscriptSegment).where(TranscriptSegment.recording_id == recording_id)) is None
```

(`env_with_recording` / `env_with_transcribed_and_edited_recording` are new `conftest.py` fixtures following the existing `env` fixture pattern in `test_live_recording.py`: a database, a project, and an already-`imported` `Recording`.)

- [ ] **Step 2: Run tests to verify they fail.**
- [ ] **Step 3: Implement the handler.** Order of operations: (a) load `Recording` and `ModelRegistryEntry` by id from params, 404 via `EngineError("NOT_FOUND", ...)` if either is missing; (b) count existing segments for the recording and, if any and `not params.get("replace")`, raise `EngineError("ALREADY_TRANSCRIBED", "...", data={"editedSegments": <count where is_user_modified>})`; (c) if replacing, delete existing segments first; (d) `ctx.check_cancelled()`; (e) `pcm = decode_to_pcm(original_path)`; (f) `engine = whisper_factory(model_path, "int8")`; (g) iterate `engine.transcribe(...)`, for each segment `ctx.check_cancelled()`, insert a `TranscriptSegment` with the next `seq`, `ctx.progress(seg["endMs"] / duration_ms, "transcribing")`; (h) on success set `Recording.status = "processed"`; return `{"recordingId": recording_id, "segmentCount": n}`.
- [ ] **Step 4: Run tests to verify they pass.**
- [ ] **Step 5: Wire `registry.py`:** add `whisper_factory: Callable[[Path, str], Any] = lambda model_dir, compute_type: WhisperEngine(model_dir, compute_type)` parameter to `build_job_manager`, pass to `make_transcribe_handler`, register `"transcribe"` in both `handlers` and `cleanups` (`lambda ctx, job: cleanup_transcribe(ctx, job.recording_id)`). Update `app/main.py`'s call site to keep using the default (no change needed there since the parameter has a default).
- [ ] **Step 6: Commit.**

---

### Task 5: Transcripts repository and RPC methods

**Files:**
- Create: `services/ai-engine/app/database/repositories/transcripts.py`
- Modify: `services/ai-engine/app/api/methods.py` (register `transcription.start`, `transcripts.list`, `transcripts.updateSegment`, `transcripts.resetSegment`)
- Test: `services/ai-engine/tests/test_transcripts_rpc.py`

**Interfaces:**
- Produces: `TranscriptsRepo(session)` — `list(recording_id) -> list[TranscriptSegment]`, `update_text(segment_id, edited_text: str) -> TranscriptSegment` (sets `edited_text`, `is_user_modified=True`, `updated_at`), `reset(segment_id) -> TranscriptSegment` (sets `edited_text=None`, `is_user_modified=False`).
- Produces: `segment_to_dto(seg) -> dict`: `id, recordingId, speakerId, seq, startMs, endMs, originalText, editedText, language, confidence, isOverlap, isUserModified, updatedAt`.
- Consumes: `JobManager.submit` (existing, from `app.main`'s wired `jobs` instance reachable the same way `audio.import` reaches it in `methods.py`).

- [ ] **Step 1: Write the failing tests**

```python
def test_update_segment_sets_edited_and_preserves_original(engine):
    # seed one recording + one segment via the RPC-visible path (transcription.start with the fake-in-tests factory
    # is not available here; seed directly through the repo/model, matching test_projects_repo.py's style)
    ...
    updated = engine.call("transcripts.updateSegment", {"id": seg_id, "editedText": "corrected"})["result"]
    assert updated["editedText"] == "corrected" and updated["originalText"] == "hello" and updated["isUserModified"] is True

def test_reset_segment_clears_edit(engine):
    engine.call("transcripts.updateSegment", {"id": seg_id, "editedText": "x"})
    reset = engine.call("transcripts.resetSegment", {"id": seg_id})["result"]
    assert reset["editedText"] is None and reset["isUserModified"] is False

def test_transcription_start_submits_a_job(engine):
    result = engine.call("transcription.start", {"recordingId": rec_id, "modelId": model_id, "language": "ar"})["result"]
    assert result["jobType"] == "transcribe" and result["status"] == "queued"

def test_transcription_start_rejects_unknown_recording(engine):
    err = engine.call("transcription.start", {"recordingId": BAD_UUID, "modelId": model_id, "language": "ar"})["error"]
    assert err["data"]["code"] == "NOT_FOUND"
```

- [ ] **Step 2: Run tests to verify they fail.**
- [ ] **Step 3: Implement `transcripts.py` repo as specified.** In `methods.py`: `transcription_start(p)` validates `recording_id` and `model_id` exist (404 otherwise, same pattern as `projects.get`), then calls `jobs.submit("transcribe", project_id=recording.project_id, params={...}, recording_id=p["recordingId"])`, returns `job_to_dto`. `transcripts_list`, `transcripts_update_segment`, `transcripts_reset_segment` map directly to the repo.
- [ ] **Step 4: Run tests to verify they pass.**
- [ ] **Step 5: Commit.**

---

### Task 6: Shared contracts and desktop main wiring

**Files:**
- Modify: `packages/shared-contracts/src/models.ts` (add `modelKindSchema`, `modelStatusSchema`, `modelSchema`, `transcriptSegmentSchema`)
- Modify: `packages/shared-contracts/src/channels.ts` (add the channels below)
- Modify: `packages/shared-contracts/src/allowlist.ts` (list the new channel names)
- Modify: `apps/desktop/src/main/dialogs.ts` (add `pickModelPackage(): Promise<string | null>` — `dialog.showOpenDialog({ properties: ['openDirectory'] })`)
- Modify: `apps/desktop/src/main/ipc/register-ipc.ts` (`models:pick-package` main-handled like `audio:pick-files`; `MainDeps` gets `pickModelPackage?`)
- Test: `packages/shared-contracts/test/phase3.test.ts`, additions to `apps/desktop/test/ipc.test.ts`

**Interfaces:**
- Produces (contracts): channels `models:list` (empty → `modelSchema[]`), `models:pick-package` (empty → `{token: string} | null`, main-handled), `models:install` (`{token}` → `modelSchema`), `models:remove` (`{id}` → `{ok: true}`), `models:recommended` (empty → `{modelKey: string, reason: string}`), `transcription:start` (`{recordingId, modelId, language: 'ar'|'en'|'auto', vocabularyPrompt?: string, replace?: boolean}` → `jobSchema`), `transcripts:list` (`{recordingId}` → `transcriptSegmentSchema[]`), `transcripts:update-segment` (`{id, editedText}` → `transcriptSegmentSchema`), `transcripts:reset-segment` (`{id}` → `transcriptSegmentSchema`). Engine-method mapping follows the existing `ENGINE_METHOD` table 1:1 except `models:pick-package`, which is main-handled and never reaches the engine.

- [ ] **Step 1: Write the failing contracts test** — round-trip a `modelSchema` and a `transcriptSegmentSchema` example object through `.parse()`; assert `IPC_CHANNELS` contains every new channel name (mirrors the existing `channels.test.ts` assertions).
- [ ] **Step 2: Run test to verify it fails.**
- [ ] **Step 3: Implement the schema and channel additions** exactly as specified above, following the existing `byId`/`empty`/`id` helpers already in `channels.ts`.
- [ ] **Step 4: Run test to verify it passes.**
- [ ] **Step 5: Write the failing main-process test** for `models:pick-package` → token issuance (same shape as the existing `audio:pick-files` test in `ipc.test.ts`) and for `models:install` resolving a token to a path before calling the engine (reuse `PathTokenStore`, same pattern as `audio:import`'s `importFiles`).
- [ ] **Step 6: Run test to verify it fails.**
- [ ] **Step 7: Implement `pickModelPackage` and the `register-ipc.ts` handling** for `models:pick-package` / `models:install`, following `pickFiles`/`importFiles`'s existing structure in that file.
- [ ] **Step 8: Run tests to verify they pass; run `npm run typecheck -w apps/desktop`.**
- [ ] **Step 9: Commit.**

---

### Task 7: Renderer — Model Manager screen

**Files:**
- Create: `apps/desktop/src/renderer/app/modules/models/model-manager.component.ts`
- Create: `apps/desktop/src/renderer/app/modules/models/model-manager.component.html`
- Create: `apps/desktop/src/renderer/app/modules/models/model-manager.component.scss`
- Modify: `apps/desktop/src/renderer/app/app.routes.ts` (replace `planned('transcription', ...)` with `{ path: 'transcription', component: ModelManagerComponent }`)
- Modify: `apps/desktop/src/renderer/app/core/i18n/en.json`, `ar.json` (add `models.*` keys)
- Test: `apps/desktop/src/renderer/app/modules/models/model-manager.component.spec.ts`

**Interfaces:**
- Consumes: `IpcService.invoke('models:list' | 'models:pick-package' | 'models:install' | 'models:remove' | 'models:recommended', ...)` (Task 6); `ConfirmDialogComponent` (existing, for remove confirmation).

- [ ] **Step 1: Write the failing component test** — asserts the empty state shows when `models:list` returns `[]`, the recommendation banner shows the result of `models:recommended`, and clicking "Install" calls `models:pick-package` then `models:install` with the returned token (mirror `project-list.component.spec.ts`'s mocking style for `IpcService`).
- [ ] **Step 2: Run test to verify it fails.**
- [ ] **Step 3: Implement the component**: a table of installed models (name, version, size, licence, status chip reusing the existing `chip`/`chip--ok`/`chip--error` styles), an "Install model" button wired to `pickModelPackage` → `install`, a remove icon-button per row (confirm dialog first), and a banner showing the recommended model key when it is not yet installed.
- [ ] **Step 4: Run test to verify it passes.**
- [ ] **Step 5: Wire the route and nav** — remove the `planned(...)` entry for `'transcription'`, point it at `ModelManagerComponent`.
- [ ] **Step 6: Commit.**

---

### Task 8: Renderer — transcribe action and job wiring

**Files:**
- Create: `apps/desktop/src/renderer/app/modules/transcription/transcribe-dialog.component.ts` (model/language/vocabulary-prompt picker, reuses the `MatDialog` pattern already used by `PromptDialogComponent`/`ConfirmDialogComponent`)
- Modify: `apps/desktop/src/renderer/app/modules/projects/project-detail/project-detail.component.ts` and `.html` (a "Transcribe" button next to the selected recording's player, disabled while a `transcribe` job for that recording is active, shows the dialog, submits `transcription:start`, and on `ALREADY_TRANSCRIBED` opens a confirm dialog quoting `error.data.editedSegments` before retrying with `replace: true`)
- Modify: `apps/desktop/src/renderer/app/core/i18n/en.json`, `ar.json`
- Test: `apps/desktop/src/renderer/app/modules/projects/project-detail/project-detail.component.spec.ts` (new file, since none exists yet — follow `project-list.component.spec.ts`'s IPC-mocking style)

**Interfaces:**
- Consumes: `models:list` (to populate the dialog's model picker), `transcription:start` (Task 6); `describeError`/`IpcError` (existing, for the `ALREADY_TRANSCRIBED` branch using `error.data`).

- [ ] **Step 1: Write the failing test** for: the Transcribe button is disabled when `playable(selected recording)` is false or a `transcribe` job is already queued/running for it; submitting the dialog calls `transcription:start` with the chosen `modelId`/`language`/`vocabularyPrompt`; an `ALREADY_TRANSCRIBED` error opens the replace-confirmation with the correct count.
- [ ] **Step 2: Run test to verify it fails.**
- [ ] **Step 3: Implement** `TranscribeDialogComponent` and the `project-detail` wiring as specified.
- [ ] **Step 4: Run test to verify it passes.**
- [ ] **Step 5: Commit.**

---

### Task 9: Renderer — transcript editor and audio-transcript sync

**Files:**
- Create: `apps/desktop/src/renderer/app/modules/transcription/transcript-panel.component.ts`
- Create: `apps/desktop/src/renderer/app/modules/transcription/transcript-panel.component.html`
- Create: `apps/desktop/src/renderer/app/modules/transcription/transcript-panel.component.scss`
- Modify: `apps/desktop/src/renderer/app/modules/projects/project-detail/project-detail.component.ts`/`.html` (render `<ovi-transcript-panel>` below the player when the selected recording's `status === 'processed'`)
- Modify: `apps/desktop/src/renderer/app/modules/audio/audio-player/audio-player.component.ts` (expose the current playback position as a public signal, e.g. `currentTimeMs`, if not already exposed — check the existing component first; add only if missing)
- Modify: i18n files
- Test: `apps/desktop/src/renderer/app/modules/transcription/transcript-panel.component.spec.ts`

**Interfaces:**
- Consumes: `transcripts:list`, `transcripts:update-segment`, `transcripts:reset-segment` (Task 6); the player's current-time signal (for sync — read-only, no changes to playback logic itself).
- Produces: `TranscriptPanelComponent` with `@Input recordingId` and an `@Output seekTo = output<number>()` (ms) that the parent wires to the player's existing seek method.

- [ ] **Step 1: Write the failing test** for: segments render in order with `originalText` shown and `editedText` shown instead when present; clicking a segment emits `seekTo` with its `startMs`; editing a segment's text and blurring calls `transcripts:update-segment`; a "revert" action per edited segment calls `transcripts:reset-segment`; the segment whose `[startMs, endMs)` contains the player's current time gets a highlighted CSS class.
- [ ] **Step 2: Run test to verify it fails.**
- [ ] **Step 3: Implement the component** as specified — a `computed` signal picks the active segment from the current time input; inline edit uses a plain `contenteditable`-free `<textarea>` (consistent with the app's existing dialog inputs, no new UI library) that commits on blur, not on every keystroke.
- [ ] **Step 4: Run test to verify it passes.**
- [ ] **Step 5: Commit.**

---

### Task 10: E2E coverage and status docs

**Files:**
- Create: `apps/desktop/e2e/transcription.spec.ts`
- Modify: `apps/desktop/test/fixtures/fake-engine/app/main.py` (the Playwright E2E suite talks to a *fake* engine process, not the real Python one — check this file first; add fake `models.*`/`transcription.*`/`transcripts.*` responses so the E2E test never loads a real Whisper model, matching how the existing fake engine already fakes `audio.import` etc.)
- Modify: `DEVELOPMENT_STATUS.md`

**Interfaces:**
- Consumes: Tasks 6–9's IPC channels, through the fake engine fixture only — this task does not touch `services/ai-engine` at all.

- [ ] **Step 1: Read `apps/desktop/test/fixtures/fake-engine/app/main.py` in full** to learn its existing dispatch pattern for canned responses.
- [ ] **Step 2: Add canned fake responses** for `models.list` (one pre-"installed" fake model), `transcription.start` (returns a `queued` job, then the fixture's existing job-notification mechanism — check how `audio.import`'s fake job progress is emitted and copy that — pushes `job.updated` notifications ending in `status: "completed"`), `transcripts.list` (two canned segments).
- [ ] **Step 3: Write `transcription.spec.ts`**: create a project, import a fixture WAV (reuse `makeAudioFixtures`/`createProjectViaUi` from `e2e/app.ts`), select the recording, click Transcribe, pick the fake model, submit, wait for the job to complete, assert the transcript panel shows the two canned segments, edit one, reload the project page, assert the edit persisted and `originalText` is unchanged.
- [ ] **Step 4: Run `npm run e2e` and `node scripts/e2e-offline.mjs`; both must be fully green**, not just this new spec.
- [ ] **Step 5: Update `DEVELOPMENT_STATUS.md`**: move Phase 3 from "Pending" to "Completed features" with the same table style as Phases 1–2, update the test-count table, add any new "Known limitations" (at minimum: no real owner recordings exist, so domain accuracy on Pilot/GCI radio audio is still unmeasured — see Task 11; the model catalog ships 4 sizes but only `small` is practical to fetch and test on this machine's bandwidth/disk during development).
- [ ] **Step 6: Commit.**

---

### Task 11 (evaluation, not gating the rest of the plan): WER/CER on public audio

**Files:**
- Create: `services/ai-engine/scripts/evaluate_asr.py`
- Create: `docs/evaluation/phase3-asr-eval.md`

**Interfaces:** standalone dev script; not imported by the engine or covered by `pytest`.

- [ ] **Step 1: Write `evaluate_asr.py`**: downloads a small slice of `google/fleurs` (`ar_eg` and `en_us` configs, CC-BY-4.0, no login) via `huggingface_hub.hf_hub_download` (no `HF_HUB_OFFLINE` override needed for this *dev* script, since it is never run by the shipped app), transcribes each clip with the installed `small` model through `WhisperEngine`, and computes WER/CER with `jiwer` against the dataset's reference transcripts.
- [ ] **Step 2: Run it**: `cd services/ai-engine && uv run python scripts/evaluate_asr.py --lang ar --lang en --n 50`.
- [ ] **Step 3: Write `docs/evaluation/phase3-asr-eval.md`** with the measured WER/CER per language, the model/compute type used, and an explicit statement that this measures FLEURS read-speech accuracy, not Pilot/GCI radio-traffic accuracy, which cannot be measured until real recordings exist (per the owner's confirmation that none exist yet).
- [ ] **Step 4: Commit.**

```bash
git add services/ai-engine/scripts/evaluate_asr.py docs/evaluation/phase3-asr-eval.md
git commit -m "docs(engine): ASR accuracy evaluation on public FLEURS audio"
```
