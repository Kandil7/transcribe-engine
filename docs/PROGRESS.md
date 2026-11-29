# Build progress

Kept in sync with `.autopilot/state.json` by the autopilot. Status: `todo` · `in_progress` · `partial` · `blocked` · `done`.

**Autopilot status:** blocked on owner decisions; see docs/FINAL_REPORT.md and docs/REVIEW_QUEUE.md   **Last update:** 2026-11-28

| Order | Slice | Title | Status | Branch | Merged (main) | Tag | Notes |
|---|---|---|---|---|---|---|---|
| 1 | S01 | Repo foundation and CI | done | — | 2985206 | v0.1.0 | Merged via PR #1 (rebase). CI green on check+integration. R-002 resolved by force-with-lease push. |
| 2 | S00 | Model selection spike | partial | spike/S00-model-selection | 6a2aae9 | — | Partial: guidelines (AC-1) and manifest validator + coverage gate done; no human reference hour (R-001), no audio in repo, no model runs. ADR-0007 Provisional. Dependents may proceed on partial. |
| 3 | S02 | Job state machine | done | — | 714136b | — | Merged via PR #5 (rebase). 35 unit tests; reviews applied (b264ac1). |
| 4 | S03 | Pipeline config, keys, time units | done | — | eb5dd15 | — | Merged via PR #7 (rebase). 71 unit tests; reviews applied (c395a56). |
| 5 | S04 | Arabic text normalization | done | — | c909f6c | — | Merged via PR #9 (rebase). 138 unit tests; reviews applied (646c856). |
| 6 | S07 | Object storage and presigned uploads | done | — | a29dd33 | — | Merged via PR #11 (rebase). 145 unit tests, 9 itest against MinIO; reviews applied (07b3904). |
| 7 | S05 | Schema, repositories, unit of work | done | — | 2af874b | — | Merged via PR #13 (rebase). 145 unit tests, 24 itest; reviews applied (4999a6e). |
| 8 | S06 | Postgres job queue, lease, fencing, reconciler | done | — | f216ccd | — | Merged via PR #15 (rebase). 150 unit tests, 40 itest incl. chaos; reviews applied (e10ecbd). |
| 9 | S08 | API, auth, job endpoints | done | — | f9eeca3 | — | Merged via PR #17 (rebase). 158 unit, 57 itest; reviews applied (150ac9b). |
| 10 | S09 | Ingest: probe, hash, dedupe, normalize | done | feat/S09-ingest-validation | 8e24311 | — | Merged via PR #21 and round-2 fixes PR #23 (rebase). make check 199 passed; make itest 64 passed. Architecture and test reviewers ran; findings fixed or listed in D-031 (fenced ref increment, worker wiring) for S10. |
| 11 | S10 | Chunk plan, fan-out, merge | done | feat/S10-result-refs | — | — | Parts 1-3 done. Planner, merge, ports, persistence (0005, 0006), PrepareChunks, ProcessJob, worker runtime, result endpoint, make dev and demo verified on this machine (demo output empty by design: plumbing ASR and VAD, D-035). Tags: v0.2.0 is due after S10 per the autopilot table. Fixes merged: prepared fence (D-064) and job-scoped chunk ids (D-065), found by the local demo. |
| 12 | S11 | VAD with cut and merge | done | feat/S11-vad-cut-merge | a8ad150 | — | Done and merged (PR #29 for the mypy fix). Cut and merge, Silero adapter, PrepareChunks wiring (D-039, D-040). Real speech check pending (R-001). |
| 13 | S12 | ASR adapters (local Whisper turbo) | partial | feat/S12-asr-adapters | 80e0ef3 | — | Local ASR merged (PRs #53, #54): whisper-large-v3-turbo from the local cache (D-063). Local demo verified on a real Arabic clip. Deferred: CUDA torch build, production vLLM model (R-003 part b), accuracy measurement (R-001). Production default chosen (D-067): Cohere Transcribe Arabic 07-2026 on vLLM; vLLM engine selectable (TE_ASR_ENGINE=vllm), refuses text without word times, compose service under asr-gpu. Not run on a GPU here. Word times need the aligner (R-005). Cohere model verified loading offline from the hub cache at the pinned revision and transcribing on the GPU (D-074); the vLLM service and the production adapter still need a run on a BF16-capable GPU; Cohere's own vLLM path is unverified here. Local Cohere engine (TE_ASR_ENGINE=cohere_local) built, aligned by the aligner; verified end to end on the GPU (D-076). |
| 14 | S15 | Canonical transcript and renderers | partial | feat/S15-canonical-transcript-renderers | — | — | Canonical JSON and schema, derived text, cues, SRT and VTT (RTL, BOM, golden), TXT, MD, CSV, result formats and /subtitles with profiles (D-045, D-046). Unit tests pass locally; integration AC-8 test runs in CI (Docker not available here). Pending: render cache (D-046), viewer test for cps (Q1), v0.3.0-local needs a real ASR (R-003). |
| 15 | S13 | Audio profiling and routing | partial | — | PR #85 (no-speech completion, D-093) | — | Routing domain (AC-1, AC-2). AC-3: a file with no speech completes with the no_speech warning and no ASR call (D-093; the rule is no speech region, not the 2 percent ratio). AC-4 (profiler contract) and AC-5 (feed the original audio) wait for profiler adapters (R-004). AC-6 (split a stereo file) needs a stereo path the normalizer does not have. |
| 16 | S14 | Forced alignment | partial | — | — | — | Partial. Verbalizer (D-047). CTC Viterbi forced alignment in the domain (D-070). Aligner port and wav2vec2 ONNX adapter for parseh/aligner-ar (Apache-2.0, pinned), wired into the vLLM engine (GPU worker only). Not built: AC-4 segment fallback, AC-5 mandatory-alignment test in ProcessJob. AC-3 needs the reference set (R-001). Fallback (AC-4) built: segment times on aligner failure, reported as alignment_fallback:<idx> (D-077). AC-5 covered at adapter and job level; the exact-name ProcessJob test is not added. |
| 17 | S16 | Evaluation harness | partial | — | 09d77ce | — | Merged via PR #39 (replaces #34, rebased without force). Metrics, SNR mixing, regression gate. Partial: needs S12 (partial, D-055) and the dev human reference hour (R-001); absolute accuracy unmeasured. |
| 18 | S17 | Speaker diarization | partial | — | (see PR #41) | — | Partial. Routing (earlier), assignment and wiring (D-056). Sortformer v2 adapter behind the Diarizer port (D-072): segment parsing and the file handling are tested with a fake model. NeMo not installed. Not built: the NeMo loader (needs approval), AC-4 speaker-count input, AC-5 DER test (needs R-001). |
| 19 | S18 | RAG chunks, embeddings, hybrid search | done | — | 6dcb2df (PR #80) | — | Search port and Postgres index (migration 0011, RLS), bge-m3 embedder (D-079), index and search use cases, routes behind TE_SEARCH_ENABLED. Chunk tails back-filled (D-088). Index is manual and in the request (D-085, D-089). Model choice provisional (R-009, ADR-0009); reranker none (D-080, ADR-0010). Retrieval quality on real Arabic unmeasured. |
| 20 | S20 | Outbox, webhooks, observability | partial | — | PR #86 (metrics, D-094) | — | Outbox, signed delivery, retries, logs, alert rules (AC-1 to AC-5, AC-7 in CI). Pipeline metrics now recorded through a port: segments, cache lookups and hits, ASR stage real-time factor (D-094). Suspect-segment metric not recorded (the hallucination rules are not wired into the pipeline). promtool is not run locally (R-006); the alerts CI job runs it. OpenTelemetry exporter not built (D-052). |
| 21 | S19 | Enrichment | partial | — | 8086ae8 (PR #81) | — | Speaker analytics, snapping, verified entities, failure isolation (AC-1 to AC-5, earlier). Chapters by rule at the pauses, artifacts table (migration 0012), GET chapters with a YouTube format (AC-6, D-090). Summaries, entities and questions need an LLM, not built (D-081, R-010); the Enricher port stays unwired. |
| 22 | S21 | Privacy, retention, deletion | partial | — | (see PR #47) | — | PR #47. DeleteJobData removes a job's audio, rows, unshared result and unused upload, with a content-free audit row (AC-1, AC-2, AC-3, AC-5 on Postgres and MinIO). Retention sweep per tenant (AC-4 on fakes and on Postgres). Sweeper worker role processes DELETE requests and the daily sweep. Per-job isolation (D-060). Legal review and region pinning open (R-011). Follow-ups: cross-tenant result reuse (pre-existing), embeddings deletion when RAG storage lands. |
| 23 | S22 | Corrections and training export | partial | — | a45c267 (PR #82) | — | Edit model, timing merge, diff, consented manifest, SQL versions and endpoint (earlier). Segment re-alignment with the wav2vec2 aligner behind TE_REALIGN_ENABLED (R-005, D-092). A corrected version is re-indexed by the caller (D-085). Events (S20) not wired. Training export waits for the privacy decision (R-013). |

## Since 2026-11-28: local operation

Merged to `main`, in order (see [`BUILD_LOG.md`](BUILD_LOG.md) for the reasons):

| PR | What |
|---|---|
| #93 | VAD runs over ten-minute windows, not the whole file |
| #94 | Upload streams close on failure; locked scratch files do not fail the job |
| #95 | Output checksums, `te outputs --verify`, `out/INDEX.md`, one demo path (D-095) |
| #96 | One model call at a time; workers wait out a database outage; `make dev` restarts a crashed process (D-096, D-097) |
| #97 | Test warning cleanup |
| #98 | S3 connection pool sized to the chunk reads; search port parameter named `query` |
| #99 | `te transcribe-dir`: folder runs (D-098) |
| #100 | Index table separator (markdownlint) |
| #101 | `te fetch`: yt-dlp links and playlists (D-099) |
| #102 | CLI output as UTF-8, so Arabic titles do not stop a folder run |
| #103 | A failed job's reason is logged with its job id |

- **Tag:** `v0.3.0-local` points at `ab8460e` and is pushed. It was created after the 81-minute clip transcribed.
- **Runs in progress (not yet complete):** a 160-video YouTube playlist (`downloads/playlist-PLuMb272uIN`), and a
  queued transcription of 111 files in `midad_ibn_khaldoun/audio`, into `out/midaa_ibn_khaldoun`.
- **Open:** one playlist file (`1ee2c9c0…`) failed with `INTERNAL` before the reason was logged; it will be rerun.
  Search is off, and no transcript is indexed (S18).
