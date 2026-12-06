# Phase 4 — Speakers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn a transcribed recording into a speaker-attributed one: suppress background noise with user-selectable intensity, detect who spoke when (diarization) and flag overlapping speech, attribute every transcript segment to a speaker, and let the user rename/merge/reassign speakers and confirm an AI-suggested Pilot/GCI/Unknown role per speaker.

**Architecture:** Builds on Phase 1's schema (`model_registry`, `speakers`, `speaker_role_assignments`, `transcript_segments.speaker_id/speaker_confidence/is_overlap`, `recordings.enhanced_path` already exist — no migration needed) and Phase 3's model-registry/job-handler pattern. A new `app/enhancement/` package wraps a DeepFilterNet3 ONNX graph behind an injectable factory (same DI shape as Phase 3's `WhisperEngineLike`) and an `enhance` job handler that decodes through the existing `decode_to_pcm`, denoises, and re-encodes to a new `enhanced_path` file — `original_path` is never touched. A new `app/diarization/` package wraps a sherpa-onnx offline diarization pipeline (Silero VAD + pyannote segmentation-3.0 + a speaker-embedding model) behind the same DI shape, producing speaker turns that a `diarize` job handler persists as `Speaker` rows and attaches to existing `TranscriptSegment` rows by maximum temporal overlap. A `roles.py` module suggests Pilot/GCI/Unknown from a placeholder keyword vocabulary (the roadmap has no real rule set yet — Owner decision, roadmap §6 item 1), writing unconfirmed `SpeakerRoleAssignment` rows the user must confirm. The renderer gets a Speakers screen, an enhancement dialog with A/B playback, and per-segment speaker reassignment in the existing transcript panel.

**Tech Stack:** Phase 1-3 stack + `sherpa-onnx` (Apache-2.0, PyPI package `sherpa-onnx`) for VAD and diarization, `onnxruntime` for DeepFilterNet3 inference, `numpy`. Models are GitHub-release ONNX artifacts (never HF-gated repos): Silero VAD and the pyannote segmentation-3.0 conversion both ship as public release assets of `k2-fsa/sherpa-onnx`; the embedding model ships as a release asset of the same project; DeepFilterNet3's ONNX export is a public release asset of `Rikorose/DeepFilterNet`. All four are MIT/Apache-2.0 and downloadable with a plain `curl`, no login.

**Spec:** `docs/superpowers/plans/2026-12-04-roadmap.md` §4 (AI components: VAD, noise suppression, diarization rows), §5 (Phase 4 row), §6 item 1 (Pilot/GCI rules not yet defined — classifier only suggests from keywords, rest stays Unknown). `DATABASE_DESIGN.md` §3 `speakers`, `speaker_role_assignments`, `transcript_segments`, `recordings.enhanced_path`.

## Global Constraints

- All Phase 1-3 constraints still apply (security flags, no network listener, UTF-8, cross-platform, no mock data, commercial licences, never overwrite original audio, no account-gated downloads).
- **No account-gated downloads, ever.** The upstream `pyannote/segmentation-3.0` Hugging Face repo is gated and must never be used directly. Use only the public, ungated GitHub release assets listed below.
- **Model source candidates (verify before writing exact URLs into `fetch-models.mjs`; a 404 is expected and handled, not a blocker):**
  - VAD: `https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx` (MIT, upstream `snakers4/silero-vad`).
  - Diarization segmentation: `https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2` (MIT; sherpa-onnx's own ONNX conversion of pyannote segmentation-3.0, extract `model.onnx`).
  - Diarization embedding: try, in order, `.../speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx` then `.../speaker-recongition-models/wespeaker_en_voxceleb_CAM++.onnx` (note: upstream GitHub tag is misspelled `speaker-recongition-models`, not a typo to fix). Apache-2.0/MIT.
  - Denoise: `https://github.com/Rikorose/DeepFilterNet/releases/download/<latest-tag>/DeepFilterNet3_onnx.tar.gz` (MIT/Apache-2.0; check the repo's Releases page for the tag currently carrying this asset — the asset name is stable even though the tag changes).
  - If any candidate 404s, list that release's real assets (`curl -s https://api.github.com/repos/<owner>/<repo>/releases/tags/<tag>`) and substitute the matching file, recording the substitution as a ledger `Ruling:` — same precedent as Phase 3 Task 1's `large-v3-turbo` repo substitution. Never guess a filename into the plan as if verified.
- One model loaded at a time per job (VAD, segmentation, embedding, or denoise graph); released when its job ends — same 4-core/8GB floor as Phase 3.
- FFmpeg remains the sole decode/encode authority for any audio format conversion (`decode_to_pcm` for input, a new `encode_pcm` for enhancement output) — never add a second audio codec library.
- `recordings.original_path` is never modified or deleted by enhancement or diarization. `enhanced_path` is fully regenerable derived data: re-running enhancement overwrites it outright (unlike transcription's edit-loss guard, there is no user-authored content in `enhanced_path` to lose).
- Diarization assigns `transcript_segments.speaker_id` by maximum temporal overlap against a diarization turn; `speaker_confidence` stores that overlap fraction (overlapping turn duration ÷ segment duration). A segment is `is_overlap = true` when two or more turns each cover at least 20% of it (the Review Focus section below pins a test to this value).
- Role suggestion (`roles.py`) uses a placeholder keyword vocabulary, not real Pilot/GCI rules (none exist yet — roadmap owner decision). Every AI suggestion is inserted with `source = "ai"`, `is_confirmed = false`; confirming flips `is_confirmed = true` on that same row; a user picking a different role inserts a new row with `source = "user"`, `is_confirmed = true` immediately. Unconfirmed roles must be visibly marked in the UI (roadmap acceptance criterion).
- Merging speaker B into A reassigns B's segments to A and sets `B.is_merged_into = A.id`; B's row is never deleted (so the merge is inspectable/reversible later). If B had a confirmed role different from A's, A keeps its own role assignment unchanged and B's role assignment is left as-is (orphaned, pointing at a merged-away speaker) — the UI surfaces this rather than silently picking one.
- `model_registry`'s kind allowlist (`install.py`'s `_SUPPORTED_KINDS`) gains `vad`, `denoise`, `diarization` — each still validated the same way `asr` is today (manifest hash-before-copy, atomic rename, path containment).

## Review Focus

1. **A recording with only one speaker:** diarization must still produce exactly one `Speaker` row and assign every segment to it with no spurious overlaps, not error out or fabricate a second speaker. Test in Task 5.
2. **Re-running enhancement or diarization on a recording that already has an `enhanced_path` or `Speaker` rows:** enhancement must cleanly overwrite the old `enhanced_path` file (no orphaned file left behind); diarization must not duplicate `Speaker` rows or leave the old assignment partially applied — same replace-safety lesson as Phase 3's transcription. Tests in Tasks 3 and 5.
3. **Merging two speakers that both already have confirmed, different roles:** per the Global Constraints ruling above, the target keeps its own role and the merged-away speaker's role assignment is left untouched but orphaned; the Speakers screen must show this state clearly rather than hide it. Test in Tasks 5 and 8.
4. **A corrupted or silent audio file fed into enhancement/diarization:** must fail with a clear `EngineError`, not crash the job worker or produce a fabricated result — same pattern as Phase 3's `CORRUPT_FILE` handling. Test in Tasks 3 and 5.
5. **An unconfirmed AI role suggestion must never override a user's own prior confirmed choice:** re-running `speakerRoles.suggest` after a user already confirmed a role for a speaker must not insert a competing unconfirmed row that could confuse the UI — it skips speakers that already have a confirmed assignment. Test in Task 6.

---

### Task 1: Model catalog extension — VAD, denoise, diarization kinds

**Files:**
- Modify: `services/ai-engine/app/model_registry/catalog.py`
- Modify: `services/ai-engine/app/model_registry/install.py:14` (`_SUPPORTED_KINDS`)
- Modify: `scripts/fetch-models.mjs`
- Test: `services/ai-engine/tests/test_model_catalog.py`

**Interfaces:**
- Produces: `catalog.VAD_MODELS["silero"] -> ModelSpec`, `catalog.DENOISE_MODELS["deepfilternet3"] -> ModelSpec`, `catalog.DIARIZATION_MODELS["pyannote-3dspeaker"] -> ModelSpec` (reuse the existing `ModelSpec` dataclass from Task 1 of Phase 3; add a `kind: str` field to it since models now span four kinds, not just `"asr"`).
- Produces: `fetch-models.mjs` CLI gains `--kind vad|denoise|diarization|asr` (default `asr`, preserving the existing Phase 3 invocations); for `diarization`, writes two manifests under `vendor/models/diarization/segmentation-<version>/` and `vendor/models/diarization/embedding-<version>/` (two installable packages, since `model_registry` rows are one-model-per-row); for `denoise`/`vad`, extracts the tarball (`denoise`) or copies the single file (`vad`) into `vendor/models/<kind>/<name>-<version>/manifest.json` + files, same manifest shape Phase 3 established (`id, kind, name, version, licence, files: [{name, sha256, sizeBytes}]`).

- [ ] **Step 1: Write the failing test**

```python
def test_catalog_has_four_kinds():
    from app.model_registry.catalog import ASR_MODELS, VAD_MODELS, DENOISE_MODELS, DIARIZATION_MODELS
    assert ASR_MODELS["small"].kind == "asr"
    assert VAD_MODELS["silero"].kind == "vad"
    assert DENOISE_MODELS["deepfilternet3"].kind == "denoise"
    assert DIARIZATION_MODELS["pyannote-segmentation"].kind == "diarization"
    assert DIARIZATION_MODELS["3dspeaker-embedding"].kind == "diarization"

def test_install_accepts_new_kinds():
    from app.model_registry.install import _SUPPORTED_KINDS
    assert set(_SUPPORTED_KINDS) == {"asr", "vad", "denoise", "diarization"}
```

- [ ] **Step 2: Run test to verify it fails** — `uv run pytest tests/test_model_catalog.py -v` — expect FAIL, `ImportError`/`KeyError`.

- [ ] **Step 3: Verify real download URLs for all four new model files**, one at a time, with `curl -sI -L -o /dev/null -w '%{http_code}\n' <url>` against each candidate in Global Constraints, in order, before writing any URL into `fetch-models.mjs`. Record which candidate worked (or its substitution) as a ledger ruling.

- [ ] **Step 4: Add `kind: str` to the `ModelSpec` dataclass** (default nothing — make every existing `ASR_MODELS` entry pass it explicitly as `"asr"`) and add `VAD_MODELS`, `DENOISE_MODELS`, `DIARIZATION_MODELS` dicts with one entry each per the Interfaces block (`"pyannote-segmentation"` and `"3dspeaker-embedding"` as two separate `DIARIZATION_MODELS` entries, since they install as two separate `model_registry` rows).

- [ ] **Step 5: Extend `install.py`'s `_SUPPORTED_KINDS`** to `("asr", "vad", "denoise", "diarization")`.

- [ ] **Step 6: Extend `scripts/fetch-models.mjs`** with the `--kind` flag and the download/extract logic described in Interfaces, using the URLs verified in Step 3. Tarball extraction: use Node's built-in `node:zlib`/`tar` handling or shell out to the system `tar` (already a dev-machine assumption elsewhere in this repo's fetch scripts — check `fetch-ffmpeg.mjs` for precedent before adding a new npm dependency).

- [ ] **Step 7: Run test to verify it passes.**

- [ ] **Step 8: Commit.**

```bash
git add services/ai-engine/app/model_registry/catalog.py services/ai-engine/app/model_registry/install.py services/ai-engine/tests/test_model_catalog.py scripts/fetch-models.mjs
git commit -m "feat(engine): extend model catalog to vad, denoise, diarization kinds"
```

---

### Task 2: Noise suppression module (DeepFilterNet3 ONNX)

**Files:**
- Create: `services/ai-engine/app/enhancement/__init__.py`
- Create: `services/ai-engine/app/enhancement/denoiser.py`
- Modify: `services/ai-engine/pyproject.toml` (add `onnxruntime`)
- Test: `services/ai-engine/tests/test_denoiser.py`

**Interfaces:**
- Consumes: nothing from earlier Phase 4 tasks; takes raw model file paths directly (install wiring happens in Task 3).
- Produces: `IntensityLevel = Literal["low", "medium", "high"]`; `denoiser.enhance(pcm: np.ndarray, sample_rate: int, intensity: IntensityLevel, model_dir: Path) -> np.ndarray` — same dtype/shape contract as `decode_to_pcm`'s output (mono `float32`, `sample_rate` Hz). `model_dir` holds the three ONNX graphs extracted from the `DeepFilterNet3_onnx.tar.gz` asset (`enc.onnx`, `erb_dec.onnx`, `df_dec.onnx`) plus `config.ini`.
- Produces: `denoiser.ATTEN_LIM_DB: dict[IntensityLevel, float] = {"low": 12.0, "medium": 30.0, "high": 100.0}` (DeepFilterNet's own `atten_lim_db` parameter — low lets more of the original ambience through, high suppresses as much as the model allows).

- [ ] **Step 1: Write the failing test**

```python
def test_enhance_reduces_noise_rms(tmp_path):
    # fixture: 2s of synthetic white noise + a 440Hz tone, sampled at 16kHz
    noisy = make_noisy_tone_fixture()
    clean = denoiser.enhance(noisy, 16000, "medium", DEEPFILTERNET_FIXTURE_DIR)
    assert clean.shape == noisy.shape
    assert clean.dtype == np.float32
    assert rms(clean) < rms(noisy)

def test_enhance_rejects_unknown_intensity(tmp_path):
    with pytest.raises(ValueError):
        denoiser.enhance(np.zeros(16000, dtype=np.float32), 16000, "ultra", DEEPFILTERNET_FIXTURE_DIR)
```

- [ ] **Step 2: Run test to verify it fails** — `uv run pytest tests/test_denoiser.py -v` — expect FAIL, `ModuleNotFoundError`.

- [ ] **Step 3: Add `onnxruntime` and resolve the lockfile.** Run: `cd services/ai-engine && uv add onnxruntime`.

- [ ] **Step 4: Implement `denoiser.enhance()`.** DeepFilterNet3's STFT/ERB-banded frame pipeline is a published algorithm, not an implementer judgment call — port it from `Rikorose/DeepFilterNet`'s own Python/Rust inference reference (the three ONNX graphs correspond 1:1 to that reference's `enc`/`erb_dec`/`df_dec` stages), loading each graph once per call via `onnxruntime.InferenceSession` and applying `atten_lim_db` from the `ATTEN_LIM_DB` table as the post-filter mixing limit the reference exposes.

- [ ] **Step 5: Run test to verify it passes.**

- [ ] **Step 6: Commit.**

```bash
git add services/ai-engine/pyproject.toml services/ai-engine/uv.lock services/ai-engine/app/enhancement services/ai-engine/tests/test_denoiser.py
git commit -m "feat(engine): DeepFilterNet3 ONNX noise suppression module"
```

---

### Task 3: Enhancement job handler + RPC + `enhanced_path` wiring

**Files:**
- Create: `services/ai-engine/app/enhancement/handlers.py`
- Modify: `services/ai-engine/app/audio/ffmpeg.py` (add `encode_pcm`)
- Modify: `services/ai-engine/app/audio/storage.py` (add `enhanced_rel_path`)
- Modify: `services/ai-engine/app/database/repositories/model_registry.py` (add `find_by_kind_and_name`)
- Modify: `services/ai-engine/app/database/repositories/recordings.py` (`set_enhanced_path`, `"enhanced"` variant in `file_path`, `hasEnhancedAudio` in `recording_to_dto`)
- Modify: `services/ai-engine/app/processing/registry.py` (register `"enhance"` job type)
- Modify: `services/ai-engine/app/api/methods.py` (`audio.enhance` RPC)
- Test: `services/ai-engine/tests/test_enhancement_handler.py`

**Interfaces:**
- Consumes: `denoiser.enhance(pcm, sample_rate, intensity, model_dir)` from Task 2; `decode_to_pcm(path, sample_rate)` from Phase 3's `app/transcription/whisper_engine.py`.
- Produces: `storage.enhanced_rel_path(project_id: str, recording_id: str) -> str` → `"projects/<pid>/audio/derived/<rid>.enhanced.wav"`.
- Produces: `ffmpeg.encode_pcm(pcm: np.ndarray, sample_rate: int, dest_path: Path) -> None` — pipes `f32le` mono PCM into FFmpeg via `popen_ffmpeg`'s stdin, writing a 16-bit PCM WAV at `dest_path`.
- Produces: job type `"enhance"`, params `{"recordingId": id, "intensity": "low"|"medium"|"high"}`; handler `make_enhance_handler(enhance_fn: Callable[[np.ndarray, int, str, Path], np.ndarray] = denoiser.enhance) -> Handler` (defaults to Task 2's real function; tests inject a fake callable — no class/factory layer needed since, unlike Whisper's or the diarizer's heavy multi-call engine objects, `enhance_fn` is a single pure call per job).
- Produces: `ModelRegistryRepo.find_by_kind_and_name(kind: str, name: str) -> ModelRegistryEntry | None` (new method, alongside the existing `find_by_path`) — the handler uses it to resolve the installed `"denoise"` model's directory by the catalog name from Task 1, raising `EngineError("MODEL_NOT_INSTALLED", ...)` if it returns `None`. Task 5 reuses this same method for its three diarization-family models.
- Produces: RPC `audio.enhance(recordingId: str, intensity: str) -> JobDto` (submits the job; no replace-guard needed per Global Constraints — enhancement output is derived, not user-authored).

- [ ] **Step 1: Write the failing test**

```python
def test_enhance_handler_writes_enhanced_path_and_overwrites_on_rerun(tmp_env):
    job = submit_enhance_job(recording_id, intensity="medium")
    run_job_to_completion(job)
    rec = get_recording(recording_id)
    assert rec.enhanced_path is not None
    first_mtime = file_mtime(rec.enhanced_path)
    job2 = submit_enhance_job(recording_id, intensity="high")
    run_job_to_completion(job2)
    rec2 = get_recording(recording_id)
    assert rec2.enhanced_path == rec.enhanced_path  # same slot, overwritten
    assert file_mtime(rec2.enhanced_path) > first_mtime

def test_enhance_handler_fails_clearly_on_corrupt_file(tmp_env):
    job = submit_enhance_job(corrupt_recording_id, intensity="low")
    result = run_job_to_completion(job)
    assert result["status"] == "failed"
    assert "CORRUPT_FILE" in result["errorMessage"] or result["errorMessage"]
```

- [ ] **Step 2: Run test to verify it fails.**

- [ ] **Step 3: Implement `ffmpeg.encode_pcm`, `storage.enhanced_rel_path`, `ModelRegistryRepo.find_by_kind_and_name`, `recordings.py`'s additions**, following the exact patterns of `decode_to_pcm`/`original_rel_path`/`find_by_path`/`recording_to_dto` already in the codebase.

- [ ] **Step 4: Implement `make_enhance_handler`** in `app/enhancement/handlers.py`: look up the installed `"denoise"` model via `ModelRegistryRepo.find_by_kind_and_name("denoise", <catalog name from Task 1>)`, raising `EngineError("MODEL_NOT_INSTALLED", ...)` if absent; decode original via `decode_to_pcm`; call `enhance_fn(pcm, sample_rate, intensity, model_dir)`; encode via `ffmpeg.encode_pcm` to `storage.enhanced_rel_path(...)`; then `recordings.set_enhanced_path(...)` inside the same `session_scope`. On any decode/encode failure, propagate the `EngineError` (no partial file left — write to a temp path and rename on success, mirroring `install_from_directory`'s atomic-rename pattern).

- [ ] **Step 5: Wire `"enhance"` into `registry.py`'s `handlers`/`cleanups` dicts** and add `audio.enhance` to `methods.py` (`ctx.jobs.submit("enhance", project_id, {...}, recording_id=recording_id)`).

- [ ] **Step 6: Run test to verify it passes.**

- [ ] **Step 7: Commit.**

```bash
git add services/ai-engine/app/enhancement/handlers.py services/ai-engine/app/audio/ffmpeg.py services/ai-engine/app/audio/storage.py services/ai-engine/app/database/repositories/recordings.py services/ai-engine/app/processing/registry.py services/ai-engine/app/api/methods.py services/ai-engine/tests/test_enhancement_handler.py
git commit -m "feat(engine): enhance job handler, enhanced_path storage and RPC"
```

---

### Task 4: VAD + diarization module (sherpa-onnx)

**Files:**
- Create: `services/ai-engine/app/diarization/__init__.py`
- Create: `services/ai-engine/app/diarization/diarizer.py`
- Modify: `services/ai-engine/pyproject.toml` (add `sherpa-onnx`)
- Test: `services/ai-engine/tests/test_diarizer.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) SpeakerTurn: start_ms: int; end_ms: int; speaker_label: str` (label is an opaque cluster id like `"0"`, `"1"` — never a display name).
- Produces: `DiarizerLike(Protocol): def process(self, pcm: np.ndarray) -> list[SpeakerTurn]: ...`
- Produces: `make_diarizer(vad_model_path: Path, segmentation_model_path: Path, embedding_model_path: Path, sample_rate: int = 16000) -> DiarizerLike` — loads Silero VAD (via `sherpa_onnx.VoiceActivityDetector`) to trim leading/trailing silence from `pcm` before diarizing, then runs `sherpa_onnx.OfflineSpeakerDiarization` (segmentation + embedding + clustering) on the trimmed audio, converting its result into `SpeakerTurn`s with timestamps offset back into the original (untrimmed) timeline.
- `DiarizerFactory = Callable[[Path, Path, Path], DiarizerLike]`, matching Phase 3's `WhisperFactory` shape for Task 5's handler to inject a fake in tests.

- [ ] **Step 1: Write the failing test**

```python
def test_diarize_single_speaker_fixture_returns_one_label():
    turns = FakeDiarizer(fixture="single-speaker").process(load_fixture_pcm("single-speaker"))
    assert len({t.speaker_label for t in turns}) == 1

def test_diarize_two_speaker_fixture_returns_two_labels_no_gaps_exceed_fixture():
    turns = FakeDiarizer(fixture="two-speaker").process(load_fixture_pcm("two-speaker"))
    assert len({t.speaker_label for t in turns}) == 2
    assert all(t.end_ms > t.start_ms for t in turns)
```

(`FakeDiarizer` is a test-only stand-in implementing `DiarizerLike`, mirroring Phase 3's `WhisperEngineLike` fakes — the real `make_diarizer` is exercised only by Task 10's non-gating DER evaluation script, never by the unit suite, since it needs the real multi-hundred-MB model files.)

- [ ] **Step 2: Run test to verify it fails.**

- [ ] **Step 3: Add `sherpa-onnx` and resolve the lockfile.** Run: `cd services/ai-engine && uv add sherpa-onnx`.

- [ ] **Step 4: Implement `SpeakerTurn`, `DiarizerLike`, `make_diarizer`** per the Interfaces block, consulting `sherpa-onnx`'s own Python API docs/examples for `VoiceActivityDetector` and `OfflineSpeakerDiarization`'s exact constructor/config shape (the class names above are fixed by the library; the config field names are the implementer's to look up, not to guess).

- [ ] **Step 5: Run test to verify it passes.**

- [ ] **Step 6: Commit.**

```bash
git add services/ai-engine/pyproject.toml services/ai-engine/uv.lock services/ai-engine/app/diarization/diarizer.py services/ai-engine/app/diarization/__init__.py services/ai-engine/tests/test_diarizer.py
git commit -m "feat(engine): sherpa-onnx VAD + offline speaker diarization module"
```

---

### Task 5: Diarize job handler, segment alignment, Speaker repo

**Files:**
- Create: `services/ai-engine/app/diarization/handlers.py`
- Create: `services/ai-engine/app/database/repositories/speakers.py`
- Modify: `services/ai-engine/app/processing/registry.py` (register `"diarize"`)
- Modify: `services/ai-engine/app/api/methods.py` (`diarization.start`, `speakers.list`, `speakers.rename`, `speakers.merge`, `speakers.reassignSegment`)
- Test: `services/ai-engine/tests/test_diarization_handler.py`, `services/ai-engine/tests/test_speakers_repo.py`

**Interfaces:**
- Consumes: `make_diarizer`/`DiarizerFactory`/`SpeakerTurn` from Task 4; `ModelRegistryRepo.find_by_kind_and_name` from Task 3.
- **Process-isolation requirement (added after Task 4's review — read before writing the handler):** Task 4's review confirmed, by reproducing it, that sherpa-onnx's native library calls `exit(255)` directly (no Python exception, not caught by `try`/`except`, not caught by a worker thread) when a model file parses as valid ONNX but is the wrong kind of model for the config it's loaded into (e.g. a non-Silero graph handed to `SileroVadModelConfig`, or a segmentation model missing expected metadata). Since this app's job handlers run in-process (not as OS subprocesses) and a hard process exit would kill the entire engine — every in-flight job, the whole RPC server — this handler MUST run `diarizer_factory(...).process(pcm)` inside a child process it spawns itself (`multiprocessing.get_context("spawn").Process`, not `fork`, since forking after native libraries have loaded shared state is its own risk), communicating the resulting `list[SpeakerTurn]` back via a `multiprocessing.Queue` or a pipe. If the child process exits non-zero or dies without sending a result, raise `EngineError("DIARIZATION_FAILED", "The diarization model crashed; it may be corrupted or incompatible")`. This is a new pattern in this codebase (the existing `decode_to_pcm` only subprocess-isolates the external `ffmpeg` binary, not an in-process Python/native library call) — write it as a small, self-contained helper (e.g. `_run_diarizer_isolated(diarizer_factory, vad_path, seg_path, emb_path, pcm) -> list[SpeakerTurn]`) rather than threading `multiprocessing` concerns through the rest of the handler.
- Produces: `assign_segments(turns: list[SpeakerTurn], segments: list[TranscriptSegment], speaker_for_label: dict[str, str]) -> None` (mutates `speaker_id`, `speaker_confidence`, `is_overlap` in place; `speaker_for_label` maps a turn's opaque `speaker_label` to the real `Speaker.id` it was persisted as, since `SpeakerTurn` itself carries no DB id — corrected during Task 5's review from the plan's original signature, which omitted this necessary parameter). The ≥20% "two or more turns" overlap rule from the Global Constraints is evaluated **per speaker label, not per raw turn** — a single speaker's speech split into two turns by a pause does not count toward the threshold on its own (confirmed during Task 5's review as the correct reading: the literal per-turn wording would flag the Review Focus 1 single-speaker case as a spurious overlap, which the plan explicitly forbids).
- Produces: `SpeakersRepo.create_from_turns(recording_id: str, labels: set[str]) -> dict[str, Speaker]`, `.list(recording_id) -> list[Speaker]`, `.rename(speaker_id, display_name) -> Speaker`, `.merge(source_id, target_id) -> None`, `.reassign_segment(segment_id, speaker_id) -> None`, `.split(speaker_id: str, segment_ids: list[str]) -> Speaker` (creates a new `Speaker` row on the same recording with a fresh `label`, reassigns exactly the given `segment_ids` — which must all currently belong to `speaker_id` — to the new speaker's id, leaves every other segment of `speaker_id` untouched).
- Produces: job type `"diarize"`, params `{"recordingId": id}`; RPC `diarization.start(recordingId) -> JobDto`, `speakers.list(recordingId) -> list[SpeakerDto]`, `speakers.rename(id, displayName) -> SpeakerDto`, `speakers.merge(sourceId, targetId) -> void`, `speakers.reassignSegment(segmentId, speakerId) -> void`, `speakers.split(speakerId, segmentIds) -> SpeakerDto`.

- [ ] **Step 1: Write the failing test**

```python
def test_assign_segments_single_speaker_no_overlap_flags():
    turns = [SpeakerTurn(0, 10000, "0")]
    segs = [make_segment(start_ms=1000, end_ms=3000), make_segment(start_ms=5000, end_ms=8000)]
    assign_segments(turns, segs)
    assert all(s.speaker_id == speaker_for_label["0"] for s in segs)
    assert all(not s.is_overlap for s in segs)

def test_assign_segments_flags_overlap_when_two_turns_each_cover_20pct():
    turns = [SpeakerTurn(0, 2500, "0"), SpeakerTurn(1500, 4000, "1")]  # overlap 1500-2500
    seg = make_segment(start_ms=0, end_ms=4000)  # 4000ms total; turn0 covers 2500 (62%), turn1 covers 2500 (62%)
    assign_segments(turns, [seg])
    assert seg.is_overlap is True

def test_diarize_handler_rerun_does_not_duplicate_speakers(tmp_env):
    run_job_to_completion(submit_diarize_job(recording_id))
    first_count = len(speakers_repo.list(recording_id))
    run_job_to_completion(submit_diarize_job(recording_id))
    assert len(speakers_repo.list(recording_id)) == first_count

def test_diarize_handler_maps_child_process_crash_to_diarization_failed():
    # inject a diarizer_factory whose fake .process() calls os._exit(1) inside the child
    # (simulating sherpa-onnx's hard-exit behavior) and assert the job fails with
    # EngineError("DIARIZATION_FAILED", ...), not a hung job or a killed test process.
    ...

def test_merge_reassigns_segments_and_marks_merged():
    speakers_repo.merge(source_id, target_id)
    assert all(s.speaker_id == target_id for s in segments_for(source_id_originally))
    assert speakers_repo.list(recording_id_of(source_id))[source_index].is_merged_into == target_id

def test_split_moves_only_the_given_segments_to_a_new_speaker():
    original_segments = segments_for(speaker_id)  # 4 segments
    new_speaker = speakers_repo.split(speaker_id, segment_ids=[original_segments[0].id, original_segments[1].id])
    assert new_speaker.id != speaker_id
    assert segments_for(speaker_id) == original_segments[2:]
    assert segments_for(new_speaker.id) == original_segments[:2]
```

- [ ] **Step 2: Run test to verify it fails.**

- [ ] **Step 3: Implement `assign_segments`** in `handlers.py`: for each segment, compute each turn's overlap in ms (`max(0, min(seg.end_ms, turn.end_ms) - max(seg.start_ms, turn.start_ms))`); assign the turn with the largest overlap (`speaker_id`, `speaker_confidence = overlap_ms / (seg.end_ms - seg.start_ms)`); set `is_overlap = true` iff at least two distinct turns each cover ≥20% of the segment's duration. A segment with zero overlapping turns keeps `speaker_id = None`.

- [ ] **Step 4: Implement `SpeakersRepo`** per the Interfaces block. `merge(source_id, target_id)`: update every `TranscriptSegment.speaker_id == source_id` to `target_id`, then set `source.is_merged_into = target_id`; never delete the source row; never touch either speaker's `SpeakerRoleAssignment` rows (Global Constraints ruling 3). `split(speaker_id, segment_ids)`: validate every id in `segment_ids` currently has `speaker_id == speaker_id` (raise `EngineError("INVALID_PARAMS", ...)` otherwise), create a new `Speaker` row on the same `recording_id` with a fresh `label` (e.g. next unused integer suffix) and no role assignment, then update only those segments' `speaker_id` to the new row's id.

- [ ] **Step 5: Implement `make_diarize_handler(diarizer_factory)`**: resolve the three installed models via `ModelRegistryRepo.find_by_kind_and_name("vad", <name>)`, `("diarization", "pyannote-segmentation")`, `("diarization", "3dspeaker-embedding")` (Task 1's catalog names), raising `EngineError("MODEL_NOT_INSTALLED", ...)` naming the first missing one; decode original (or `enhanced_path` if set — diarization should run on the cleanest available audio) via `decode_to_pcm`, call `diarizer_factory(vad_path, segmentation_path, embedding_path).process(pcm)`, delete any existing `Speaker` rows for this recording first (full replace, same as transcription's `replace` path but unconditional since diarization has no user-edited content to lose), create new `Speaker` rows via `create_from_turns`, call `assign_segments` against the recording's existing `TranscriptSegment` rows, commit.

- [ ] **Step 6: Wire `"diarize"` into `registry.py`** and add the four RPC methods to `methods.py`.

- [ ] **Step 7: Run tests to verify they pass.**

- [ ] **Step 8: Commit.**

```bash
git add services/ai-engine/app/diarization/handlers.py services/ai-engine/app/database/repositories/speakers.py services/ai-engine/app/processing/registry.py services/ai-engine/app/api/methods.py services/ai-engine/tests/test_diarization_handler.py services/ai-engine/tests/test_speakers_repo.py
git commit -m "feat(engine): diarize job handler, segment-speaker alignment, speaker management RPCs"
```

---

### Task 6: Role suggestion (placeholder keyword vocabulary)

**Files:**
- Create: `services/ai-engine/app/diarization/roles.py`
- Modify: `services/ai-engine/app/api/methods.py` (`speakerRoles.suggest`, `speakerRoles.confirm`)
- Test: `services/ai-engine/tests/test_roles.py`

**Interfaces:**
- Produces: `PILOT_KEYWORDS: frozenset[str]`, `GCI_KEYWORDS: frozenset[str]` — explicitly documented in the module docstring as a placeholder demo vocabulary, not a real rule set (roadmap §6 item 1: no Pilot/GCI rules exist yet).
- Produces: `suggest_roles(recording_id: str, segments: list[TranscriptSegment], existing_assignments: list[SpeakerRoleAssignment]) -> list[dict]` — for each speaker with no existing *confirmed* assignment, counts keyword hits across that speaker's segment text (`edited_text or original_text`, case-insensitive); if a side's keyword count strictly exceeds the other's and is `> 0`, suggests that role; otherwise suggests `"unknown"`. Returns `[{"speakerId", "role", "confidence", "evidenceJson"}]` ready for `SpeakerRoleAssignment` rows with `source="ai"`, `is_confirmed=False`.
- Produces: RPC `speakerRoles.suggest(recordingId) -> list[SpeakerRoleAssignmentDto]`, `speakerRoles.confirm(assignmentId) -> SpeakerRoleAssignmentDto` (sets `is_confirmed = true`), and a third path already covered by a plain insert for "user picks a different role" (reuse an existing generic create, no new RPC needed beyond confirm).

- [ ] **Step 1: Write the failing test**

```python
def test_suggest_roles_picks_pilot_when_pilot_keywords_dominate():
    segs = [seg_for(speaker="s1", text="Roger, wilco, copy that")]
    result = suggest_roles("rec1", segs, existing_assignments=[])
    assert result[0]["role"] == "pilot"
    assert result[0] not in_confirmed  # is_confirmed False by construction

def test_suggest_roles_skips_speaker_with_confirmed_assignment():
    existing = [make_confirmed_assignment(speaker_id="s1", role="gci")]
    segs = [seg_for(speaker="s1", text="Roger, wilco, copy that")]  # would otherwise suggest pilot
    result = suggest_roles("rec1", segs, existing_assignments=existing)
    assert not any(r["speakerId"] == "s1" for r in result)
```

- [ ] **Step 2: Run test to verify it fails.**

- [ ] **Step 3: Implement `PILOT_KEYWORDS`/`GCI_KEYWORDS`** (small, clearly-demo lists — e.g. `{"wilco", "roger", "copy", "mayday"}` / `{"bogey", "vector", "bullseye", "picture"}`) and `suggest_roles` per the Interfaces block.

- [ ] **Step 4: Add `speakerRoles.suggest`/`speakerRoles.confirm` to `methods.py`**, backed by a small repo function (or inline query, matching the file's existing style) that filters speakers by "has a confirmed `SpeakerRoleAssignment`" before calling `suggest_roles`.

- [ ] **Step 5: Run test to verify it passes.**

- [ ] **Step 6: Commit.**

```bash
git add services/ai-engine/app/diarization/roles.py services/ai-engine/app/api/methods.py services/ai-engine/tests/test_roles.py
git commit -m "feat(engine): placeholder keyword-based Pilot/GCI role suggestion"
```

---

### Task 7: Shared contracts + desktop main wiring

**Files:**
- Modify: `packages/shared-contracts/src/models.ts` (`jobTypeSchema`, `transcriptSegmentSchema.speakerConfidence`, `recordingSchema.hasEnhancedAudio`, new `speakerSchema`, `speakerRoleAssignmentSchema`)
- Modify: `packages/shared-contracts/src/channels.ts` (new channels + `ENGINE_METHOD` entries)
- Modify: `apps/desktop/src/main/media-protocol.ts` (`VARIANTS`, `MediaVariant` add `'enhanced'`)
- Modify: `apps/desktop/src/main/ipc/register-ipc.ts` (wire new channels through `callEngine`)

**Interfaces:**
- Produces: `jobTypeSchema = z.enum([...existing, 'enhance', 'diarize'])`.
- Produces: `speakerSchema = z.object({ id: uuid, recordingId: uuid, label: z.string(), displayName: z.string().nullable(), color: z.string().nullable(), isMergedInto: uuid.nullable() })`.
- Produces: `speakerRoleAssignmentSchema = z.object({ id: uuid, speakerId: uuid, role: z.enum(['pilot','gci','unknown','other']), customRole: z.string().nullable(), source: z.enum(['ai','user','mapping']), confidence: z.number().nullable(), isConfirmed: z.boolean(), createdAt: isoString })`.
- Produces: channels `'audio:enhance'` (request `{recordingId, intensity: z.enum(['low','medium','high'])}`, response `jobSchema`), `'diarization:start'` (request `{recordingId, replace: z.boolean().optional()}` — Task 5's review found that an unconditional replace silently destroys confirmed roles and manual speaker edits; Task 5 added the same `ALREADY_TRANSCRIBED`-style guard as transcription, raising `EngineError("ALREADY_DIARIZED", ..., data={confirmedRoles, renamedSpeakers, mergedSpeakers, reassignedSegments})`, so the renderer needs this error shape too, response `jobSchema`), `'speakers:list'`/`'speakers:rename'` (accepts `displayName: z.string().nullable()` — null clears the name)/`'speakers:merge'`/`'speakers:reassign-segment'` (these two respond `z.object({ok: z.literal(true)})`, matching the existing `models:remove` convention, not `void`)/`'speakers:split'` (request `{speakerId, segmentIds: z.array(uuid).min(1)}`, response `speakerSchema`), `'speaker-roles:suggest'`/`'speaker-roles:confirm'` — same `.strict()` request-schema convention as every existing channel in this file.
- Produces: `transcriptSegmentSchema` gains `speakerConfidence: z.number().nullable()` (Task 5 added this field to the engine's `segment_to_dto`, ahead of this task — add the matching schema field).
- Consumes: Phase 3's `IpcErrorBody`, `ENGINE_METHOD` mapping pattern (`channels.ts`'s existing table — add one row per new channel, mapping to the RPC method name from Tasks 3/5/6).

- [ ] **Step 1: Add the schema and channel changes above**, following the exact existing patterns in both files (every new request schema `.strict()`; every new channel gets an `ENGINE_METHOD` row).

- [ ] **Step 2: Extend `media-protocol.ts`**: add `'enhanced'` to `VARIANTS` and the `MediaVariant` union. No handler logic change needed — `lookup()` already receives the variant string and the engine's `file_path(data_dir, recording_id, variant)` (Task 3) already understands `"enhanced"`.

- [ ] **Step 3: Wire the new channels through `register-ipc.ts`**, following the existing `callEngine(channel, params)` registration pattern used for every other channel in that file.

- [ ] **Step 4: Run the existing contract/unit test suites to verify nothing broke.** Run: `npm test --workspace=packages/shared-contracts && npm test --workspace=apps/desktop -- --run media-protocol`.

- [ ] **Step 5: Commit.**

```bash
git add packages/shared-contracts/src/models.ts packages/shared-contracts/src/channels.ts apps/desktop/src/main/media-protocol.ts apps/desktop/src/main/ipc/register-ipc.ts
git commit -m "feat(contracts,desktop): channels and schemas for enhancement, diarization, speakers"
```

---

### Task 8: Renderer — Speakers screen

**Files:**
- Create: `apps/desktop/src/renderer/app/modules/speakers/speakers-panel.component.{ts,html,scss,spec.ts}`
- Modify: `apps/desktop/src/renderer/app/modules/projects/project-detail/project-detail.component.{ts,html}` (mount the panel, add a "Diarize" trigger button)

**Interfaces:**
- Consumes: `speakers:list`, `speakers:rename`, `speakers:merge`, `speaker-roles:suggest`, `speaker-roles:confirm`, `diarization:start` channels from Task 7.
- Produces: `SpeakersPanelComponent` — inputs `recordingId: InputSignal<string>`; lists speakers with inline rename, a "Merge into…" picker (any other speaker on the same recording), a role chip (shows `role` + an "unconfirmed" visual marker when `!isConfirmed`, with a confirm button), and a visible note on a speaker whose `isMergedInto` is set pointing at a role assignment that no longer matches the merge target's role (Review Focus item 3).

- [ ] **Step 1: Write the failing test**

```typescript
it('shows an unconfirmed marker on an AI-suggested role until confirmed', () => {
  // render with a speaker whose role assignment has source 'ai', isConfirmed false
  expect(screen.getByText(/unconfirmed/i)).toBeTruthy();
});

it('surfaces a note when a merged speaker had a different confirmed role', () => {
  // speaker A (confirmed 'pilot'), speaker B merged into A with a confirmed 'gci' assignment
  expect(screen.getByText(/had a different confirmed role/i)).toBeTruthy();
});
```

- [ ] **Step 2: Run test to verify it fails.**

- [ ] **Step 3: Implement `SpeakersPanelComponent`** per the Interfaces block, following the existing `model-manager.component.ts`'s chip/table/confirm-dialog idioms from Phase 3.

- [ ] **Step 4: Mount it in `project-detail.component.html`** behind the existing `nav-speakers` route stub (replacing whatever planned-empty-state placeholder currently renders there — check `launch.spec.ts`'s current `speakers` planned-state assertion before removing it; Task 10 updates that e2e expectation), with a "Diarize" button that calls `diarization:start` and disables itself while a `diarize` job for this recording is active (same `jobsSvc.jobs()` pattern Phase 3's `transcribing()` helper used).

- [ ] **Step 5: Run test to verify it passes.**

- [ ] **Step 6: Commit.**

```bash
git add apps/desktop/src/renderer/app/modules/speakers apps/desktop/src/renderer/app/modules/projects/project-detail
git commit -m "feat(desktop): Speakers screen with rename, merge, role confirmation"
```

---

### Task 9: Renderer — enhancement dialog, A/B playback, per-segment reassignment

**Files:**
- Create: `apps/desktop/src/renderer/app/modules/audio/enhance-dialog.component.{ts,html,scss}`
- Modify: `apps/desktop/src/renderer/app/modules/audio/audio-player/audio-player.component.{ts,html}` (A/B source toggle)
- Modify: `apps/desktop/src/renderer/app/modules/transcription/transcript-panel.component.{ts,html}` (per-segment speaker dropdown)
- Modify: `apps/desktop/src/renderer/app/modules/projects/project-detail/project-detail.component.{ts,html}` (mount enhance dialog trigger)

**Interfaces:**
- Consumes: `audio:enhance` channel (Task 7); `recording.hasEnhancedAudio` field (Task 7); `ovi-media://recording/<id>/enhanced` URL (Task 7's media-protocol variant); `speakers:reassign-segment`, `speakers:split` channels (Task 7); `SpeakersPanelComponent`'s speaker list (Task 8) for the dropdown's options.
- Produces: `EnhanceDialogComponent` — radio choice of `"low"|"medium"|"high"`, calls `audio:enhance`, closes on job completion (poll `jobsSvc.jobs()` same as the existing transcribe-dialog pattern).
- Produces: `AudioPlayerComponent` gains an `sourceVariant: InputSignal<'original'|'enhanced'>`-driven toggle control, swapping the underlying `<audio>` `src` between the two `ovi-media://` URLs without losing playback position (read `currentTimeMs` before swap, seek back after `loadedmetadata`).
- Produces: `TranscriptPanelComponent` gains a speaker-name dropdown per segment row (options from the recording's speaker list), calling `speakers:reassign-segment` on change; and a segment multi-select mode with a "Split into new speaker" action that calls `speakers:split` with the selected segments' ids and the speaker they currently share (disabled unless every selected segment shares one speaker).

- [ ] **Step 1: Write the failing test**

```typescript
it('toggling A/B preserves playback position', () => {
  // seek to 5000ms on 'original', toggle to 'enhanced', assert currentTimeMs stays ~5000
});

it('reassigning a segment speaker calls speakers:reassign-segment with the segment and chosen speaker', () => {
  // select a different speaker in the dropdown for segment 0, assert the ipc call args
});

it('splitting selected same-speaker segments calls speakers:split with their ids', () => {
  // multi-select segments 0 and 1 (same speaker), click "Split into new speaker", assert ipc call args
});
```

- [ ] **Step 2: Run test to verify it fails.**

- [ ] **Step 3: Implement `EnhanceDialogComponent`**, the A/B toggle, and the per-segment dropdown per the Interfaces block, reusing Phase 3's `transcribe-dialog.component.ts` and `audio-player.component.ts`'s existing `computed`/`viewChild` idioms.

- [ ] **Step 4: Mount `EnhanceDialogComponent`'s trigger** in `project-detail.component.html` next to the existing "Transcribe" button; disable the A/B toggle control when `!recording.hasEnhancedAudio`.

- [ ] **Step 5: Run test to verify it passes.**

- [ ] **Step 6: Commit.**

```bash
git add apps/desktop/src/renderer/app/modules/audio apps/desktop/src/renderer/app/modules/transcription apps/desktop/src/renderer/app/modules/projects/project-detail
git commit -m "feat(desktop): enhancement dialog, A/B playback, per-segment speaker reassignment"
```

---

### Task 10: E2E coverage, DER evaluation, DEVELOPMENT_STATUS.md

**Files:**
- Modify: `apps/desktop/test/fixtures/fake-engine/app/main.py` (fake `audio.enhance`, `diarization.start`, `speakers.*`, `speakerRoles.*`)
- Create: `apps/desktop/e2e/speakers.spec.ts`
- Modify: `apps/desktop/e2e/launch.spec.ts` (repoint the `nav-speakers` planned-state assertion now that Task 8 replaces it with the real screen)
- Create: `services/ai-engine/scripts/evaluate_der.py` (dev-only, non-gating, mirrors Phase 3's WER/CER script)
- Modify: `DEVELOPMENT_STATUS.md`

**Interfaces:**
- Consumes: everything from Tasks 1-9.
- Produces: an e2e flow — transcribe a fixture recording (reusing Phase 3's fixture), enhance it, diarize it, assert the Speakers panel shows the fake engine's canned 2-speaker result, rename one speaker, merge the other into it, confirm a suggested role, reload and assert persistence.
- Produces: `evaluate_der.py` — downloads (or reuses already-vendored) a small public multi-speaker dataset (e.g. a CC-licensed AMI or VoxConverse excerpt — verify an ungated, commercially-redistributable source before writing it into the script, same diligence as Task 1), runs the real `diarizer.make_diarizer`, computes DER via `pyannote.metrics` or an equivalent small DER formula, and prints a report — never gates the test suite, exactly like Phase 3's `evaluate_asr.py`.

- [ ] **Step 1: Extend the fake engine** with stateful handlers for the five new RPCs, following the exact style of the existing `transcription.start`/`transcripts.*` fakes (canned 2-speaker diarization result, synchronous "completed" job).

- [ ] **Step 2: Write `speakers.spec.ts`** covering the flow in the Interfaces block.

- [ ] **Step 3: Run the e2e suite to verify it fails**, then implement any gaps it surfaces in earlier tasks' code (expected to be minor wiring, not new features — if it reveals a real gap in an earlier task, fix it there and note it in that task's ledger entry, not here).

- [ ] **Step 4: Fix `launch.spec.ts`'s `nav-speakers` planned-state assertion** to match the real Speakers screen's empty state (same fix Phase 3 Task 10 made for `nav-transcription`).

- [ ] **Step 5: Run the e2e suite to verify it passes.**

- [ ] **Step 6: Verify a real, ungated, commercially-redistributable DER evaluation dataset source exists** before writing `evaluate_der.py`; if none is confirmed within a reasonable search, write the script against a small synthetic multi-speaker fixture instead and record that as a ledger ruling (same non-blocking posture as any other model-source ambiguity in this plan).

- [ ] **Step 7: Write and run `evaluate_der.py`**, record its output in `DEVELOPMENT_STATUS.md`'s accuracy section (same section Phase 3's FLEURS WER/CER lives in).

- [ ] **Step 8: Update `DEVELOPMENT_STATUS.md`** — mark Phase 4 features implemented, list any known limitations surfaced during the plan (e.g. role-suggestion vocabulary is a placeholder, not real Pilot/GCI rules; DER evaluation dataset choice, if substituted in Step 6).

- [ ] **Step 9: Commit.**

```bash
git add apps/desktop/test/fixtures/fake-engine apps/desktop/e2e services/ai-engine/scripts/evaluate_der.py DEVELOPMENT_STATUS.md
git commit -m "test(desktop,engine): e2e speakers flow, DER evaluation, Phase 4 status docs"
```
