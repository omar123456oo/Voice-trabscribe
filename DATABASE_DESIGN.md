# Database Design

## 1. Overview

- Engine: SQLite 3, file `<dataDir>/database/ovi.db`.
- Access: only the Python AI engine opens the database (ADR 0002). It uses SQLAlchemy 2 models in `services/ai-engine/app/database/models.py`.
- Migrations: Alembic, in `services/ai-engine/app/database/migrations/versions/`. The engine runs `alembic upgrade head` at every start. The upgrade is idempotent.
- Connection pragmas: `foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout=5000`.
- Identifiers: UUID version 4 strings (`TEXT(36)`).
- Timestamps: ISO 8601 UTC strings with microseconds, for example `2026-12-04T15:18:11.102458Z`.
- Audio and other large files are stored on disk. The database stores their paths relative to the data directory. No BLOBs.

## 2. Entity relationships

```
projects 1─* recordings 1─* speakers 1─* speaker_role_assignments
   │            │  │             │
   │            │  │             └─0..1 is_merged_into → speakers
   │            │  ├─* transcript_segments *─0..1 speakers
   │            │  └─* topics 1─* topic_summaries *─0..1 model_registry
   │            │        └─* topic_segments *─1 transcript_segments
   │            └─* processing_jobs (recording optional)
   ├─* processing_jobs 1─* processing_logs
   ├─* generated_reports
   └─* processing_logs
app_settings      (key/value, standalone)
model_registry    (standalone; referenced by topic_summaries)
```

Deleting a project deletes all its recordings, jobs, reports, logs and every row that depends on them (`ON DELETE CASCADE`). Deleting a speaker sets `transcript_segments.speaker_id` to NULL, so transcript text is never lost by a speaker change. Deleting a job sets `processing_logs.job_id` to NULL, so logs remain.

## 3. Tables

### projects
| Column | Type | Notes |
|---|---|---|
| id | TEXT(36) PK | |
| name | TEXT(200) NOT NULL | Trimmed, 1–200 characters, any Unicode |
| description | TEXT | Up to 2000 characters |
| status | TEXT NOT NULL | `active` or `archived` |
| created_at, updated_at | TEXT NOT NULL | `updated_at` indexed (recent projects) |

### recordings
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| project_id | FK → projects, CASCADE, indexed | |
| source | TEXT NOT NULL | `import` or `live` |
| original_path | TEXT NOT NULL | Relative path; the original file is never modified |
| enhanced_path | TEXT | Noise-reduced copy (Phase 4) |
| file_name, format, codec | TEXT | |
| duration_ms, sample_rate, channels, size_bytes | INTEGER | From ffprobe (Phase 2) |
| sha256 | TEXT(64) | Integrity of the original |
| status | TEXT NOT NULL | `imported`, `recording`, `processing`, `processed`, `failed` |
| created_at | TEXT NOT NULL | |

### processing_jobs
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| project_id | FK → projects, CASCADE, indexed | |
| recording_id | FK → recordings, CASCADE, nullable, indexed | |
| job_type | TEXT NOT NULL | For example `transcription`, `enhancement` |
| status | TEXT NOT NULL, indexed | `queued`, `running`, `completed`, `failed`, `cancelled` |
| progress | REAL NOT NULL | 0.0–1.0 |
| stage | TEXT | Current pipeline step |
| checkpoint_json | TEXT | Resume data |
| error_message | TEXT | |
| params_json | TEXT | Settings used for the job |
| created_at, started_at, finished_at | TEXT | |

### speakers
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| recording_id | FK → recordings, CASCADE, indexed | |
| label | TEXT NOT NULL | Diarization label, for example `SPEAKER_01` |
| display_name | TEXT | User-given name |
| color | TEXT | UI colour |
| is_merged_into | FK → speakers, SET NULL, indexed | Set when the user merges speakers |

### transcript_segments
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| recording_id | FK → recordings, CASCADE, indexed | Composite index `(recording_id, start_ms)` |
| speaker_id | FK → speakers, SET NULL, indexed | |
| seq | INTEGER NOT NULL | Chronological order |
| start_ms, end_ms | INTEGER NOT NULL | |
| original_text | TEXT NOT NULL | AI output; never changed after creation |
| edited_text | TEXT | User edit; NULL when not edited |
| language | TEXT | `ar`, `en`, … |
| confidence | REAL | ASR confidence where available |
| is_overlap | BOOLEAN NOT NULL | Possible overlapping speech |
| speaker_confidence | REAL | Diarization confidence |
| is_user_modified | BOOLEAN NOT NULL | |
| updated_at | TEXT NOT NULL | |

### speaker_role_assignments
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| speaker_id | FK → speakers, CASCADE, indexed | |
| role | TEXT NOT NULL | `pilot`, `gci`, `unknown`, `other` |
| custom_role | TEXT | Name when `role = other` |
| source | TEXT NOT NULL | `ai`, `user` or `mapping` |
| confidence | REAL | Only where technically justified |
| evidence_json | TEXT | Why the role was suggested |
| is_confirmed | BOOLEAN NOT NULL | True only after user confirmation |
| created_at | TEXT NOT NULL | History is kept; the latest row is current |

### topics
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| recording_id | FK → recordings, CASCADE, indexed | |
| title_original | TEXT NOT NULL | AI-generated title |
| title_edited | TEXT | User title |
| display_order | INTEGER NOT NULL | User-reorderable |
| start_ms, end_ms | INTEGER NOT NULL | |

### topic_segments
| Column | Type | Notes |
|---|---|---|
| topic_id | FK → topics, CASCADE, PK part, indexed | |
| segment_id | FK → transcript_segments, CASCADE, PK part, indexed | |

### topic_summaries
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| topic_id | FK → topics, CASCADE, indexed | |
| language | TEXT NOT NULL | |
| version | INTEGER NOT NULL | Each regeneration or edit adds a version |
| content_json | TEXT NOT NULL | Summary, points, instructions, decisions, unresolved questions, cited segment IDs |
| is_ai_generated | BOOLEAN NOT NULL | |
| model_id | FK → model_registry, SET NULL, indexed | |
| created_at | TEXT NOT NULL | |

### generated_reports
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| project_id | FK → projects, CASCADE, indexed | |
| report_type | TEXT(1) NOT NULL | `A` verbatim, `B` topic summary, `C` comprehensive |
| template | TEXT | |
| file_path | TEXT NOT NULL | Export location |
| created_at | TEXT NOT NULL | |

### app_settings
| Column | Type | Notes |
|---|---|---|
| key | TEXT PK | Allowlisted keys only (`ui.language`, `ui.theme` in Phase 1) |
| value_json | TEXT NOT NULL | JSON-encoded value |
| updated_at | TEXT NOT NULL | |

### model_registry
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| kind | TEXT NOT NULL | `asr`, `vad`, `denoise`, `diarization`, `llm`, `embedding` |
| name, version | TEXT NOT NULL | |
| path | TEXT NOT NULL | Relative to the model directory |
| sha256 | TEXT NOT NULL | Integrity check |
| size_bytes | INTEGER NOT NULL | |
| licence | TEXT NOT NULL | Must allow commercial use |
| status | TEXT NOT NULL | `installed`, `verified`, `invalid` |
| installed_at | TEXT NOT NULL | |

### processing_logs
| Column | Type | Notes |
|---|---|---|
| id | PK | |
| job_id | FK → processing_jobs, SET NULL, indexed | |
| project_id | FK → projects, CASCADE, indexed | |
| level | TEXT NOT NULL | |
| message | TEXT NOT NULL | Must not contain transcript text |
| context_json | TEXT | |
| created_at | TEXT NOT NULL | |

## 4. Migration rules

- Never edit a migration that has been released. Add a new revision.
- Use `render_as_batch` (already configured) so column changes work on SQLite.
- The test `test_models_match_migration` fails when models and migrations differ.
- Back up the database file before a migration that changes or drops data (Phase 2 backup feature).
