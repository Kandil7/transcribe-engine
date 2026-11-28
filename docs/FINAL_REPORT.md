# Final report (autopilot closeout)

Status: **blocked on owner decisions.** No tag is cut. `v1.0.0-local` waits until the owner items in
[`REVIEW_QUEUE.md`](REVIEW_QUEUE.md) are answered, because the acceptance criteria that need them cannot be
met on this machine.

Date: 2026-11-28. Branch of record: `main` at the last merge (PR #86).

## 1. Measured numbers

**None.** Accuracy, word error rate, diarization error rate, and real-time factor on a reference set are
unmeasured, because no human-transcribed reference exists (R-001). The real-time factor that the pipeline
records (`transcribe_stage_rtf`) is measured per job at run time; it has not been summarised for a
benchmark.

What was run, and the result as recorded on the merged PRs:

| Gate | Result |
|---|---|
| `make check` (lint, types, import rules, unit tests) | 388 passed, 2 skipped (R-001 dev manifest; Windows GPU defect D-078) |
| `make itest` (integration and contract, Testcontainers Postgres and MinIO) | 128 passed locally at the last full run; CI `integration` passed on each merged PR |
| `promtool check rules` and `promtool test rules` | CI `alerts` job only; not run locally (R-006) |
| bge-m3 embedder contract (real model) | 8 passed locally |

## 2. Slices

Done (acceptance criteria covered by tests on `main`):

- **S01–S09:** repository foundation, job state machine, pipeline config and keys, Arabic normalization,
  object storage, Postgres queue with leases and a reconciler, API and auth, ingest and validation.
- **S10, S11:** chunk plan, fan-out, merge, VAD cut and merge.
- **S18:** search index and bge-m3 embedder behind `TE_SEARCH_ENABLED`; deletion removes search text;
  index writes are refused for a deleted job (D-087, D-088, D-089, D-086).

Partial (the acceptance criteria that can be met are met; the rest is listed in section 3):

- **S19:** speaker analytics, snapping, verified entities, failure isolation; chapters by rule served
  as JSON or YouTube lines (D-081, D-090). Summaries, entities and questions need an LLM (not built).
- **S21:** deletion of a job's data with an audit row without content; retention sweep. Legal review and
  region pinning are open (R-011).

- **S00:** guidelines and validator; no reference hour (R-001).
- **S12:** local Whisper and local Cohere engines verified on this machine; the production vLLM model is
  not run on a BF16 GPU (R-003 part b).
- **S13:** routing domain (AC-1, AC-2); no-speech completion (AC-3, D-093). Profiler adapters wait for
  licences (R-004); channel split needs a stereo path.
- **S14:** CTC forced alignment and the aligner adapter; segment fallback (D-077). Accuracy (AC-3) needs
  the reference set. AC-5 is tested at the adapter boundary (D-091).
- **S15:** canonical JSON, SRT and VTT with right-to-left marks, TXT, Markdown, CSV. The render cache
  (optional, D-046) and the reading-speed viewer test (R-005 part b) are not done. The `v0.3.0-local`
  demo needs a real Arabic file run through the local pipeline; not run for this report.
- **S16:** metrics, SNR mixing and the regression gate. Absolute accuracy unmeasured (R-001).
- **S17:** speaker assignment, Sortformer adapter behind the diarizer port (D-072), speaker input
  (D-083), the warning when diarization is unavailable (D-084). NeMo is not installed; the loader and
  its licence check need approval (R-008); the DER test needs the reference set.
- **S20:** outbox, signed webhook delivery with an SSRF guard, retries to 24 hours, JSON logs, alert
  rules, pipeline metrics through a port (D-094). Not built: suspect-segment metric (its rules are not
  wired into the pipeline), OpenTelemetry exporter (D-052), promtool run locally (R-006).
- **S22:** corrections with optimistic concurrency and a version store; segment re-alignment behind
  `TE_REALIGN_ENABLED` (D-092). Training export waits for the privacy decision (R-013); events are not
  wired.

## 3. Open owner decisions

These block the acceptance items below. The autopilot does not decide them.

| Item | What is needed | Blocks |
|---|---|---|
| R-001 | At least one hour of Egyptian audio transcribed by a person | S00, S14 AC-3, S16 accuracy, S17 DER test, the accuracy claim in the README |
| R-003 (b) | Approval of the production model and a GPU run | S12 production path |
| R-004 | Licence check for Brouhaha, DNSMOS, DeepFilterNet, Demucs | S13 AC-4, AC-5 |
| R-005 (b) | A viewer test for reading speed | S15 reading-speed value |
| R-006 | Run promtool locally, or accept the CI `alerts` job | S20 AC-7 (CI covers it) |
| R-008 | Choose the default diarizer; approve NeMo | S17 loader, DER |
| R-009 | Embedding model comparison on real Arabic questions | S18 model choice (provisional, ADR-0009) |
| R-011 | Legal review (Personal Data Protection Law No. 151 of 2020) and region pinning | S21 production |
| R-012 | Where the webhook master key comes from | S20 deployment |
| R-013 | Privacy rules for the consent-gated training export | S22 training export |
| R-016 | Indexing in the request or in a worker | S18 operation (D-089) |

## 4. Known limits (stated, not hidden)

- Search ranks only chunks that contain the query words; a synonym with no shared word is not found
  (D-086). No reranker (D-080). Topic boundaries are not detected in v1 (D-088). Indexing runs in the
  request (D-089).
- Chapters come from pauses, not from meaning. Summaries, entities and questions need an LLM, which is
  not built (D-081).
- The local ASR on CPU is slow (about 14 seconds per two-second clip). Production volumes need the GPU.
- The API process loads no model by default. Search and correction re-alignment load models only when
  their switches are on.
- Native Windows cannot run the GPU worker alongside the CPU worker (D-078); WSL2 is the working setup.

## 5. Operational notes

- One unit test that loads the 2.2 GB bge-m3 model failed once with an out-of-memory error on this
  machine. The model-loading check was moved to the contract suite (`make itest`), and the unit gate no
  longer loads it. The contract suite passes when run.
- The local model store (`D:\AI\Models`) has duplicates and incomplete downloads. The pinned models the
  project uses are complete and verified (SHA-256 of the aligner; a valid header and file size for the
  Cohere weights; the bge-m3 contract run). Cleanup is listed in that folder's README and is an owner
  decision.

## 6. What the next run needs

The autopilot cannot continue without the owner decisions in section 3. When they arrive, the next
run starts from `.autopilot/state.json`, and the first items are R-001 (accuracy), then R-004 (licences),
then the rest in the order of impact.
