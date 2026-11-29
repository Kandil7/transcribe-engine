# Transcribe Engine

[![CI](https://github.com/Kandil7/transcribe-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/Kandil7/transcribe-engine/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)

**An Arabic batch speech-to-text platform, built Egyptian-dialect first.**

Submit an audio or video file and get a word-level transcript as JSON, with subtitles (SRT, VTT), plain
text, Markdown and CSV. Jobs run on a Postgres-backed queue. Everything runs on one machine; no cloud
account is needed.

| | |
|---|---|
| 📈 [Status](#status) | What is built, what is partial, what waits for an owner decision |
| 🚀 [Quick start](#quick-start-local) | Run it locally in five commands |
| 🔌 [API](#using-the-api) | Routes, a curl walkthrough, status codes |
| ⚙️ [Configuration](#configuration) | Every `TE_` setting, grouped |
| 🧭 [Design](docs/design.md) · [Decisions](docs/DECISIONS.md) · [ADRs](docs/adr/) | Why it is built this way |

> [!IMPORTANT]
> The local pipeline runs end to end on a real Arabic clip. **Accuracy is not measured yet:** there are no
> human reference transcripts (R-001). Several slices are partial. See [Status](#status).

## Contents

| Read | To learn |
|---|---|
| [Features](#features) · [Status](#status) | What works today and what does not |
| [Architecture](#architecture) · [Requirements](#requirements) | How it fits together and what you need |
| [Quick start](#quick-start-local) · [Command line](#command-line-te) · [Using the API](#using-the-api) | Running it, the `te` commands, and calling the API |
| [Output formats](#output-formats-and-subtitle-profiles) · [Configuration](#configuration) | What comes back, and every switch |
| [ASR engines](#asr-engines-and-models) · [Make targets](#make-targets) · [Testing](#testing-and-quality-gates) | Models, commands and the quality gate |
| [Repository](#repository-layout) · [Models and licences](#models-licences-and-access) | Where things live and what is licensed |
| [Privacy](#data-handling-and-privacy) · [Limitations](#known-limitations) · [Contributing](#contributing-and-workflow) | Data handling, open gaps and workflow |

## Features

- **Async jobs:** submit a file, poll the job, fetch the result. Idempotency keys on submission, and cancel
  and delete on jobs.
- **Word-level transcripts:** every word has integer millisecond times and, when diarization is on, a speaker.
- **Subtitles:** SRT and VTT with right-to-left marks and a byte-order mark, in broadcast, YouTube and
  social-vertical profiles, with Arabic or Western numerals.
- **Other outputs:** canonical JSON, plain text, Markdown and CSV. Chapters by rule (the pauses in the
  transcript) are served as JSON or as YouTube chapter lines.
- **Search (off by default):** a hybrid search over indexed transcripts: full-text on normalized Arabic plus
  bge-m3 vectors, fused by reciprocal rank. Each hit carries the media id, the span and a player deep link.
  Enable with `TE_SEARCH_ENABLED`.
- **Versioned transcripts:** human corrections are saved as new versions with optimistic concurrency
  (a stale edit gets `409`). Versions can be deleted.
- **Webhooks:** outbox-based delivery, HMAC-SHA256 signed, to HTTPS destinations only, with an SSRF guard,
  pinned-address delivery, retries over 24 hours and two active secrets for rotation.
- **Deletion and retention:** deleting a job removes its audio, rows and unshared results, and writes a
  content-free audit record. A retention sweep removes expired audio per tenant.
- **Observability:** JSON logs, Prometheus metrics (queue depth, queue wait, job outcomes), per-stage spans
  linked by job id, and alert rules with `promtool` tests in CI.
- **Pluggable ASR:** every engine sits behind one port. Local Whisper, a vLLM service, or a plumbing
  engine for tests.

## Status

Each slice (S00–S22) is in [`specs/`](specs/). The tracked state is in
[`.autopilot/state.json`](.autopilot/state.json) and [`docs/PROGRESS.md`](docs/PROGRESS.md).

| Area | State |
|---|---|
| Foundation, upload, ingest, queue, leases, reconciler (S01–S09) | Done |
| Chunking, merge and fan-out (S10, S11) | Done |
| Local ASR (Whisper large-v3-turbo) and the local demo (S12) | Working locally; verified on a real clip |
| Production ASR on vLLM (Cohere Transcribe Arabic) | Built and tested with mocks; not run on a GPU yet |
| Forced alignment (Arabic wav2vec2 ONNX aligner) | Adapter and placement tested; word-error accuracy not measured |
| Subtitles, formats, profiles (S15) | Done except the render cache and a viewer test of reading speed |
| Accuracy evaluation (S16) | Harness built; **no human reference transcripts yet**, so accuracy is unmeasured |
| Diarization (S17) | Port, assignment and Sortformer adapter built; NeMo not installed; accuracy unmeasured |
| RAG search (S18) | Built and tested on Postgres (pgvector, RLS). Embedder bge-m3 runs locally behind `TE_SEARCH_ENABLED`. **No transcript is indexed yet** (the index is empty), and search is off on this machine. Retrieval quality on real Arabic questions is unmeasured (R-009) |
| Folders, links and operations (repo) | `te transcribe-dir`, `te fetch` (yt-dlp, Unlicense), output checksums with `te outputs --verify`, and a worker that waits out database outages and a `make dev` that restarts a crashed process. Described below and in [`docs/BUILD_LOG.md`](docs/BUILD_LOG.md) |
| Analytics and chapters (S19) | Speaker analytics and chapters by rule served by the API. Summaries, entities and questions need an LLM, which is not built (D-081) |
| Outbox, webhooks, observability (S20) | Done, with stage spans for the main stages |
| Deletion and retention (S21) | Built and tested; legal review and region pinning open |
| Corrections and versions (S22) | API built. Edits that change a segment are re-aligned with the wav2vec2 aligner behind `TE_REALIGN_ENABLED` (off by default). Training export waits for a privacy decision |

Open decisions are in [`docs/REVIEW_QUEUE.md`](docs/REVIEW_QUEUE.md). The most important ones: a human reference
hour to measure accuracy (R-001), the Egyptian data protection review (R-011), the privacy rules for the
training export (R-013), and the NeMo dependency for Sortformer (R-008).

## Architecture

Layers follow a strict dependency direction, enforced by import-linter:

```mermaid
flowchart LR
    P[presentation<br/>FastAPI] --> A
    I[infrastructure<br/>DB, S3, ASR, ML, HTTP] --> A
    M[main.py<br/>composition root] -.wires.-> P
    M -.wires.-> I
    A[application<br/>use cases and ports] --> D[domain<br/>pure logic]
```

- **`domain/`** imports only the standard library. It holds the job state machine (`JobState.transition()`
  is the only way to change state), time handling (integer samples inside the pipeline, integer milliseconds
  at boundaries), text normalization, merge, CTC alignment, subtitle cues and the canonical transcript.
- **`application/`** holds use cases (ingest, prepare chunks, process job, publish outbox, delete job data,
  save correction and others) and the **ports**: `typing.Protocol` interfaces for ASR, VAD, aligner,
  diarizer, storage, queue, clock and media probe. Every port has a fake in `tests/fakes/` and a contract
  test run against both the fake and the real adapter.
- **`infrastructure/`** holds the adapters: SQLAlchemy and Postgres (with row-level security), S3 (MinIO
  locally), Whisper through transformers, vLLM over HTTP, ONNX aligner, Sortformer, the webhook sender,
  Silero VAD and FFmpeg. Adapters translate library errors into `TransientError` (retry) or
  `PermanentError` (fail).
- **Pipeline:** `IngestJob` (validate, normalize to 16 kHz mono WAV, hand off) → `PrepareChunks` (VAD, then a
  chunk plan) → `ProcessJob` on the GPU queue (ASR per chunk, saved as it completes, then merge) →
  `save_transcript`. Workers claim jobs with `SELECT … FOR UPDATE SKIP LOCKED` under a lease; a reconciler
  reclaims expired leases.
- **Worker roles:** `cpu` (ingest and chunk planning), `gpu` (ASR; the only role that loads models), `publisher`
  (webhook delivery) and `sweeper` (deletions and retention).

## Requirements

- Windows 10/11, macOS or Linux.
- **Python 3.12** and **[uv](https://docs.astral.sh/uv/)**.
- **Docker** (Docker Desktop on Windows or macOS) for Postgres and MinIO, and for the integration tests
  (Testcontainers).
- **FFmpeg** and `ffprobe` on the path, for media probing and normalization.
- **Optional, for GPU:** an NVIDIA GPU with a recent driver. The local ASR works on CPU, slowly.

## Quick start (local)

```bash
make setup        # uv sync and git hooks
make setup-ml     # the ML extra (torch and friends): needed by the gpu worker in make dev
make up           # Postgres (pgvector) and MinIO in Docker
make check        # the gate: lint, types, import rules, unit tests
make migrate      # apply database migrations
make seed         # create a local tenant and API key (printed once, saved to .env.local)
make dev          # run the API and the cpu and gpu workers (Ctrl-C stops)
```

In a second terminal, with the key from `make seed` in `TE_API_KEY`:

```bash
make demo FILE=path/to/arabic-audio.mp3
```

This uploads the file, waits for the job, and writes every format into `out/<clip>--<job>/`, the same layout as
`uv run te transcribe FILE --formats json,txt,srt,vtt --chapters` (see [Command line](#command-line-te)).

> [!NOTE]
> **Windows:** use Git Bash or PowerShell with `make` available. `make seed` keeps the key in `.env.local`,
> which is git-ignored and never read back by the tools.

### Running a folder or a playlist on this machine

This is the setup that transcribed a full 81-minute lecture and a 160-video playlist. The API and the CPU
worker run on Windows; the GPU worker runs in WSL2 (D-078), and both use the same Postgres and MinIO containers.

1. **Memory.** Set the page file to 32 GB initial and 48 GB maximum (System, Advanced, Performance, Virtual memory)
   and restart. Check with `Get-CimInstance Win32_PageFileSetting`.
2. **Containers.** Start Docker Desktop, then `docker compose up -d --wait` in the repo. Postgres and MinIO should
   report healthy.
3. **API and CPU worker** (two terminals, or background tasks):
   `uv run python -m uvicorn transcribe_engine.api_server:create --factory --host 127.0.0.1 --port 8000 --no-access-log`
   and `uv run python -m transcribe_engine.worker cpu`.
4. **GPU worker in WSL.** The WSL copy of the repo must be on the same commit, with `uv sync` done, the CUDA torch
   build installed, and the Whisper turbo model in its Hugging Face cache (copy it from the Windows cache, which avoids
   symlink problems). FFmpeg comes from the conda environment. Start it with a short, explicit PATH, so the Windows
   PATH (which contains `Program Files (x86)`) is not passed through:
   `wsl -d Ubuntu-24.04 -- /usr/bin/env -i HOME=$HOME PATH=$HOME/.local/bin:$HOME/miniconda3/envs/transcribe-engine/bin:/usr/bin:/bin bash -c "cd ~/transcribe-engine && exec uv run python -m transcribe_engine.worker gpu"`
   (with `MSYS_NO_PATHCONV=1` in Git Bash, so the paths are not rewritten).
5. **Run.** With the key in `TE_API_KEY` (from `te seed`; do not paste it into logs or commands you share):
   `uv run te transcribe-dir <folder> --formats json,txt,srt,vtt --chapters --out out`, or
   `uv run te fetch "<link>" --to downloads` and then the same command on `downloads/`.
6. **Watch.** The batch prints one line per file and a summary. Job states are in the `jobs` table
   (`docker exec transcribe-engine-postgres-1 psql -U te -d transcribe`). A failed job shows `INTERNAL`
   and, since PR #103, its reason is in the worker log.
7. **Check the results.** `uv run te outputs --verify` should report every folder OK.

A batch can be stopped between files, and a rerun skips every file whose output folder has a completed manifest.
A job that finished on the server while its client was stopped has no output folder, so it is transcribed again.

### Running the GPU stack on Windows: use WSL2 (D-078)

> [!IMPORTANT]
> On native Windows, the GPU worker crashed when the CPU worker ran alongside it. Under WSL2, with the same GPU,
> the stack runs reliably. Run the GPU worker in WSL2 (Ubuntu 24.04):

1. Clone the repo inside WSL, then `uv sync --all-groups`.
2. Install torch from the CUDA index: `uv pip install --index-url https://download.pytorch.org/whl/cu126 "torch==2.14.1"`.
3. Install FFmpeg without `sudo`: `conda install -c conda-forge ffmpeg` into a conda environment on the PATH.
4. Postgres and MinIO keep running on Windows (`make up`); WSL reaches them through localhost.
5. Point `HF_HOME` at the Windows model cache, for example `/mnt/d/AI/Models/HuggingFace`.

### Optional: CUDA torch on this machine

The default `uv sync` installs the CPU build of torch, so the local ASR runs on CPU. For an NVIDIA GPU on
Windows, a CUDA build can be installed into the local environment only (not the shared lock file):

```bash
make gpu-torch    # CUDA 12.6 build of torch 2.14.1 (see D-073)
make gpu-check    # prints the GPU name and runs a small half-precision product on it
```

Run `make gpu-torch` again after any `uv sync`, because sync restores the lock file's CPU build. The
Whisper adapter uses CUDA automatically when torch sees a GPU (`TE_ASR_DEVICE` overrides this).

## Offline operation

Once the machine is set up, transcription, search, the database and the object store run with no network.
Setup itself needs the network, once.

**One-time setup (online):**

1. `make setup-ml` and `make gpu-torch`: the ML packages and the CUDA torch build (D-073).
2. `docker compose pull`: the Postgres (pgvector) and MinIO images. Check with `te doctor`.
3. Download the models into the Hugging Face cache: Whisper large-v3-turbo (`openai/whisper-large-v3-turbo`),
   `BAAI/bge-m3` for search, and the Arabic aligner (`parseh/aligner-ar`). Silero VAD ships inside its package.
4. In WSL (for the GPU worker), do the same steps in the WSL copy of the repo, and copy the Whisper turbo model into
   its cache (D-078).

**Then, with no network:**

- `make offline-sync` rebuilds the Windows environment from the local caches, and restores the CUDA torch build. It is
  the offline form of `make setup-ml` followed by `make gpu-torch`. Verified on Windows.
- **WSL is not rebuilt offline.** The CUDA 12.6 torch build needs `cuda-toolkit` metadata that the uv cache does not
  hold, so the WSL environment is refreshed online only (`uv sync --frozen --all-groups --extra ml`, then the cu126
  torch install). Do not run `uv sync --offline` inside WSL: it swaps torch for a build without the CUDA runtime.
- `uv run te doctor` lists each dependency as OK or WARN. Offline, the expected result is OK for the tools, the
  models, and both images. Services show WARN until `te up` or `te dev` starts them.
- Every model loader reads only from the local cache (`local_files_only`), so a missing model is a clear error and
  not a download attempt. A test checks the aligner (`tests/unit/infrastructure/test_offline_loaders.py`).

**Not offline, by design:**

- `te fetch` downloads from YouTube (or any site yt-dlp supports). It needs the network.
- Webhooks (outbound HTTPS to the destinations you configure).
- First-time setup, and any model you have not downloaded.

**Verified:** the offline sync and the CUDA restore were run on Windows with no network (`make offline-sync`, exit 0;
the GPU is visible afterwards). A full transcription with the network physically disconnected was not run.

## Command line (`te`)

`make setup` installs a `te` command in the project's environment. Run it with `uv run te …`, or activate
the environment first. It calls the local API and nothing else.

```bash
uv run te doctor                         # what is missing, and the next step for each item
uv run te up && uv run te migrate        # Docker services, then the schema (once)
uv run te seed                           # prints the key once; export it as TE_API_KEY
uv run te dev                            # in a second terminal: the API and the workers
uv run te transcribe clip.mp3 --formats json,srt,vtt --chapters --out out
uv run te transcribe-dir recordings/ --recursive --formats json,srt --chapters   # every media file, one at a time
uv run te fetch "https://www.youtube.com/watch?v=…" --to downloads --transcribe   # audio of a link, then transcribe
uv run te search "كرة" --limit 5
uv run te subtitles <job id> --format vtt --profile youtube --numerals arabic_indic -o out/job.vtt
```

| Command | What it does |
|---|---|
| `doctor` | Checks Python, uv, FFmpeg, Docker, Postgres, MinIO, the API, the key and the model caches. Exit 1 only on a failure. |
| `up`, `down`, `migrate`, `seed`, `dev` | The local stack, as in `make`. |
| `transcribe FILE` | Uploads, waits (with progress), and saves the formats you ask for. Options: `--formats`, `--profile`, `--numerals`, `--chapters`, `--out`, `--language`, `--engine`, `--diarization`, `--speakers`, `--no-wait`. |
| `transcribe-dir FOLDER` | Transcribes every audio or video file in the folder, one job at a time, in name order. `--recursive` for subfolders, `--force` to redo files that are already complete, `--stop-on-error` to stop at the first failure. Same options as `transcribe`. Exits 1 if any file failed. |
| `fetch URL` | Downloads the audio of a video or playlist with yt-dlp into `--to` (default `downloads/`). `--single` takes only the video; `--transcribe` runs `transcribe-dir` on the folder afterwards. |
| `outputs` | Lists the job folders. `--verify` checks every file against its SHA-256 and exits 1 on a missing or changed file. `--index` rewrites `out/INDEX.md`. |
| `status`, `wait`, `cancel`, `delete` | Job state, waiting, cancelling, and deletion (asks first unless `--yes`). |
| `result`, `subtitles`, `chapters` | The transcript (`json`, `canonical`, `txt`, `md`, `csv`), subtitles (`srt`, `vtt`), and chapters (`json`, `youtube`). Print to stdout, or save with `-o`. |
| `search`, `index`, `chunks` | Search the indexed transcripts (the search switch must be on), index a job, and list its chunks. |

The key comes from `TE_API_KEY`. The API address comes from `TE_API_URL` (default `http://127.0.0.1:8000`).
A failure prints one line on stderr, with the API's error code, and exits 1.

**Where the output goes.** `te transcribe` writes one folder per job, named after the clip and the first eight
characters of the job id, for example `out/chapter8_001--01234567/`. Inside are `transcript.json`, `transcript.txt`,
`subtitles.srt`, `subtitles.vtt` (and `chapters.json` with `--chapters`), plus `manifest.json` with the job id, the
source file name, the state, and a SHA-256 checksum for each file. `out/INDEX.md` lists every job, newest first.
`uv run te outputs` lists the job folders; `uv run te outputs --verify` checks each file against its checksum and
exits 1 when a file is missing or changed; `uv run te outputs --index` rewrites `INDEX.md`. Older loose files are in
`out/_legacy/`. `python -m transcribe_engine.cli` runs the same command.

**Folders.** `te transcribe-dir <folder>` transcribes every audio or video file in the folder, in name order, one
job at a time. It takes `--recursive` for subfolders. A file that already has a completed job in the output folder
is skipped, unless you pass `--force`. A failed file is reported and the run goes on; `--stop-on-error` ends the run
at the first failure. The run exits 1 if any file failed.

**Links.** `te fetch <link>` downloads the audio of a video, or of every video in a playlist, with
[yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense), into `--to` (default `downloads/`). The audio is converted
to MP3 with FFmpeg. `--single` takes only the video of a link that also names a playlist; `--transcribe` runs
`transcribe-dir` on the folder afterwards. **You must have the right to download what you fetch.** The command does
not check rights, and downloading some sites' content can break their terms of service.

## Using the API

All routes need an API key in the `Authorization` header: `Authorization: Bearer <key>`. Keys are created by
`make seed`. Errors are JSON.

| Method and path | What it does |
|---|---|
| `POST /v1/uploads` | Create an upload ticket: a presigned `url`, form `fields`, `upload_id` and `max_bytes` (`201`). |
| `POST /v1/transcriptions` | Create a job from `upload_id` and `language`; optional `engine`, `diarization` and HTTPS `webhook_url` (`202`). Accepts `Idempotency-Key`. |
| `GET /v1/transcriptions/{job_id}` | Job state, stage, progress, warnings and error code. |
| `GET /v1/transcriptions/{job_id}/result` | The transcript. `format`: `json` (default), `canonical`, `txt`, `md`, `csv`, `srt`, `vtt`. |
| `GET /v1/transcriptions/{job_id}/subtitles` | Subtitles. `format`: `srt` (default) or `vtt`. `profile`, `numerals`. |
| `POST /v1/transcriptions/{job_id}:cancel` | Cancel a queued or running job (`202`). |
| `POST /v1/transcriptions/{job_id}/versions` | Save a corrected version. Send the base version; stale bases get `409` (`201` on success). |
| `GET /v1/transcriptions/{job_id}/chapters` | Chapters by rule. `format`: `json` (default) or `youtube` (`mm:ss title` lines; YouTube needs at least three, else `422`). |
| `POST /v1/transcriptions/{job_id}:index` | Index the job's latest version for search (`202`, manual; re-index after a correction). Needs `TE_SEARCH_ENABLED`, else `503`. |
| `GET /v1/search?q=` | Search the active versions of the tenant. `limit` up to 50. Each hit: `media_id`, `start_ms`, `end_ms`, `deeplink`. Needs `TE_SEARCH_ENABLED`. |
| `GET /v1/transcriptions/{job_id}/rag-chunks` | The indexed chunks of the active version, in time order. |
| `DELETE /v1/transcriptions/{job_id}` | Request deletion of the job's data (`202`). Deleting also removes the job's search text. |

Example, with the key in `$TE_API_KEY`:

```bash
# 1. Upload ticket: note upload_id, url and fields
curl -s -X POST http://localhost:8000/v1/uploads -H "Authorization: Bearer $TE_API_KEY"
# 2. Send the file to the ticket URL as a form: every key of "fields" first, then the file
curl -s -X POST "<url from the ticket>" -F "<key>=<value>" ... -F "file=@audio.mp3"
# 3. Create the job from the upload_id in the ticket
curl -s -X POST http://localhost:8000/v1/transcriptions  \
  -H "Authorization: Bearer $TE_API_KEY" -H "Content-Type: application/json"  \
  -H "Idempotency-Key: my-file-001" -d '{"upload_id": "<upload_id>", "language": "ar"}'
# 4. Poll until the state is COMPLETED
curl -s http://localhost:8000/v1/transcriptions/<job_id> -H "Authorization: Bearer $TE_API_KEY"
# 5. Subtitles
curl -s "http://localhost:8000/v1/transcriptions/<job_id>/subtitles?format=srt&profile=broadcast" -H "Authorization: Bearer $TE_API_KEY" -o out/<job_id>.srt
```

The OpenAPI schema is in [`docs/openapi.json`](docs/openapi.json); regenerate it with `make openapi`.

## Output formats and subtitle profiles

- **JSON (`format=json`):** the word-level body the pipeline produces, as stored for the job.
- **Canonical (`format=canonical`):** the versioned transcript that corrections build on. Its fields are
  `schema_version`, `transcript_id`, `version`, `source` (`asr` or `human`), `media`, `provenance` (engine,
  revision, pipeline version, configuration hash), `speakers`, `segments` (each with `start_ms`, `end_ms`,
  `speaker` and `words`, where a word has `text`, `start_ms`, `end_ms`, `lang` and `conf`), `events`
  and `warnings`. All times are integer milliseconds.
- **Subtitles:** cues are split without breaking Arabic prepositions and carry the right-to-left mark.
  Profiles set the limits:

| Profile | Characters per line | Maximum cue duration |
|---|---|---|
| `broadcast` (default) | 42 | 7 s |
| `youtube` | 42 | 6 s |
| `social_vertical` | 24 | 4 s |

Reading speed (17 characters per second) is an initial value, pending a viewer test (R-005 part b).

## Configuration

Settings come from environment variables with the `TE_` prefix. Defaults suit local development. The source of
truth is [`settings.py`](src/transcribe_engine/infrastructure/settings.py).

**Storage and database**

| Variable | Default | Purpose |
|---|---|---|
| `TE_DATABASE_URL` | local Postgres | Owner connection (migrations and workers). |
| `TE_S3_ENDPOINT_URL`, `TE_S3_ACCESS_KEY`, `TE_S3_SECRET_KEY`, `TE_S3_BUCKET` | local MinIO | Object storage. Local values are throwaway. |
| `TE_SCRATCH_DIR` | `.scratch` | Ingest and FFmpeg work files (git-ignored). |

**Speech recognition**

| Variable | Default | Purpose |
|---|---|---|
| `TE_ASR_ENGINE` | `whisper_local` | `whisper_local`, `cohere_local`, `vllm` or `plumbing` (tests only). |
| `TE_ASR_MODEL_ID` | `openai/whisper-large-v3-turbo` | Local Whisper model (a repository id, never a path). |
| `TE_ASR_DEVICE` | unset | `cuda` or `cpu`. Unset: CUDA when torch sees a GPU. |
| `TE_VLLM_URL` | `http://vllm:8000` | The vLLM service (compose profile `asr-gpu`). |
| `TE_VLLM_MODEL` | `CohereLabs/cohere-transcribe-arabic-07-2026` | Production model served by vLLM (D-067). |
| `TE_ALIGNER_MODEL_ID` | `parseh/aligner-ar` | Arabic forced aligner (D-070). |
| `TE_ALIGNER_REVISION` | pinned 40-character commit | Aligner revision; never a branch name. |

**Pipeline**

| Variable | Default | Purpose |
|---|---|---|
| `TE_CHUNK_MAX_MS` | `30000` | Longest chunk (ms). |
| `TE_CHUNK_PAD_MS` | `500` | Padding either side of a chunk. |
| `TE_CHUNK_OVERLAP_MS` | `1500` | Context shared by fixed windows. |
| `TE_ASR_CONCURRENCY` | `32` | Chunks in flight per job. |
| `TE_LEASE_SECONDS` | `120` | Job lease length. |
| `TE_POLL_SECONDS` | `1.0` | Idle wait between claim attempts. |

**Optional features** (off by default, so the models load only when you turn them on)

| Variable | Default | Purpose |
|---|---|---|
| `TE_SECRET_KEY` | unset | Base64 of 32 random bytes. Seals webhook signing secrets (D-082). Without it, no webhook is delivered. |
| `TE_SEARCH_ENABLED` | `false` | Loads the bge-m3 embedder from the local cache (D-079). Off, the search routes answer `503`. |
| `TE_REALIGN_ENABLED` | `false` | The API loads the wav2vec2 aligner, so a correction that changes a segment gets real word times (D-092). Off, such edits answer `503`. |

Create a webhook signing secret for a tenant with `uv run python scripts/webhook_secret.py <tenant_id>`; it prints the
secret once. Generate the key once, for example `python -c "import secrets,base64;print(base64.b64encode(secrets.token_bytes(32)).decode())"`.

> [!WARNING]
> Never commit `.env`, `.env.local` or any key. The token for gated model repositories is read from
> `HF_TOKEN` in the environment.

## ASR engines and models

Every engine implements the same port. Choosing one is configuration, never a code branch in the pipeline.

| Engine | Where it runs | Word times | Status |
|---|---|---|---|
| `whisper_local`: `openai/whisper-large-v3-turbo` via transformers | This machine (CPU, or CUDA when available) | Native | Default locally. Verified on a real clip. About 14 s per 2 s clip on CPU, so use the GPU for real volumes. |
| `cohere_local`: `CohereLabs/cohere-transcribe-arabic-07-2026` via transformers, pinned to `c3e911b…` | This machine (CUDA float16 when available) | None; placed by the aligner | Verified to load offline and transcribe on the GPU (D-076). Accuracy unmeasured (D-075). |
| `vllm`: `CohereLabs/cohere-transcribe-arabic-07-2026` | vLLM service, compose profile `asr-gpu`, BF16 on Ampere or newer | None; placed by the aligner | Production default (D-067). Needs an accepted model licence and a token. Not run here yet. |
| `plumbing` | Nowhere | None | Tests of the pipeline only. Produces no words. |

Forced alignment uses `parseh/aligner-ar` (ONNX, Apache-2.0) with our own CTC Viterbi (D-070). Diarization
uses NVIDIA Sortformer v2 (CC-BY-4.0) behind the diarizer port (D-072); its runtime, NeMo, is not installed.

To run the production engine:

```bash
docker compose --profile asr-gpu up vllm     # first run downloads the model; needs HF_TOKEN
TE_ASR_ENGINE=vllm make dev
```

The vLLM service is pinned to a reviewed commit and runs with `--trust-remote-code` (approved in R-014,
D-069). It is not verified on a GPU yet.

## Make targets

| Target | What it does |
|---|---|
| `make setup` | `uv sync --all-groups` and install git hooks. |
| `make fmt` | Format and auto-fix. |
| `make lint`, `make typecheck`, `make imports` | Ruff, mypy (strict on `src/`), import-linter. |
| `make test` | Unit tests (no Docker). |
| `make check` | The fast gate: lint, types, imports and unit tests. Must pass on every commit. |
| `make itest` | Integration and contract tests with Testcontainers (needs Docker). |
| `make cov` | Unit and integration tests with the coverage gate. |
| `make ci` | What CI runs on every pull request. |
| `make up` / `make down` | Start or stop Postgres and MinIO. |
| `make migrate` | Apply Alembic migrations. |
| `make seed` | Create the local tenant and API key. |
| `make dev` | The API and the cpu and gpu workers, with logs. Start the `publisher` and `sweeper` roles separately: `python -m transcribe_engine.worker publisher`. |
| `make demo FILE=…` | Upload a file and save every format (json, txt, srt, vtt, chapters) to `out/<clip>--<job>/`. |
| `make openapi` | Regenerate `docs/openapi.json`. |
| `make gpu-torch` / `make gpu-check` | CUDA torch for this machine, and a GPU check (see above). |
| `make eval` | Evaluation harness on the dev set (needs a reference set and a GPU; see R-001). |

## Testing and quality gates

- **Unit tests** run on fakes. Each acceptance criterion has a test that fails if the feature breaks.
- **Contract tests** run the same expectations against a fake and against each real adapter.
- **Integration tests** use real Postgres and MinIO through Testcontainers.
- **Strict xfail:** new acceptance tests start as `xfail(strict=True)` and the marker is removed in the
  commit that makes them pass. Tests are never edited to pass.
- **Architecture:** import-linter enforces the layer rules; `domain/` may not import third-party packages.
- **Alerts:** `promtool` rule tests run in the `alerts` CI job.
- **Commits:** conventional commits with the slice id as scope (for example `feat(S14): …`), checked by a
  hook. Every commit passes `make check`.

## Repository layout

```
src/transcribe_engine/
  domain/           pure logic (jobs, chunks, merge, CTC, subtitles, transcript, webhooks, …)
  application/     use cases and ports (Protocols)
  infrastructure/  adapters: db, storage, asr, alignment, diarization, http, observability, ml
  presentation/    FastAPI routes and schemas
  main.py          composition root (wiring)
  worker.py        worker roles: cpu, gpu, publisher, sweeper
tests/              unit, integration, contracts, fakes
migrations/         Alembic revisions (never edit an applied one)
specs/              one specification per slice, S00–S22
docs/               design, decisions, ADRs, build log, review queue, progress
evaluation/         metrics, gates and augmentation for the accuracy harness
deploy/observability/  alert rules and their tests
scripts/            dev, demo, seed, OpenAPI export, autopilot
```

## Models, licences and access

Check each licence before commercial use. Facts below are from the decision records; the model cards are
the authority.

| Component | Model or package | Licence (as recorded) | Access |
|---|---|---|---|
| Local ASR | `openai/whisper-large-v3-turbo` | Whisper card says Apache-2.0 for large-v3; turbo card not yet checked (D-068) | Public, cached locally |
| Production ASR | `CohereLabs/cohere-transcribe-arabic-07-2026` | Apache-2.0 | **Gated:** accept the terms on Hugging Face; set `HF_TOKEN` (D-069) |
| Aligner | `parseh/aligner-ar` | Apache-2.0 | Public, pinned commit (D-070) |
| Diarizer (planned) | `nvidia/diar_streaming_sortformer_4spk-v2` | CC-BY-4.0 | Public. NeMo not installed (D-072) |
| Runtime | `onnxruntime` | MIT | — (D-071) |
| Runtime | `protobuf` | BSD-3-Clause | — (transitive, D-071) |
| Runtime | `torch` | BSD-3-Clause | — |

Excluded on purpose: torchaudio MMS_FA (CC-BY-NC, non-commercial, D-070) and Sortformer v1 (CC-BY-NC, D-072).

## Data handling and privacy

- Audio and transcripts are stored per tenant, with row-level security in Postgres and tenant-scoped keys in S3.
- Logs carry identifiers and counts only: never transcript text, file names or audio.
- Deletion removes the job's audio, rows and unshared result, and writes a content-free audit record.
- Retention is per tenant. Webhook secrets are not stored yet; encryption at rest is a precondition of
  that writer (D-066).
- Production use under Egyptian data protection law, and where GPUs and data may run, is **not** decided
  (R-011). The training export is not built (R-013).

## Known limitations

- **Accuracy is unmeasured.** There are no human reference transcripts yet (R-001). Outputs are plausible,
  and the aligner and diarizer are placed correctly on a sample, but no word error rate or diarization error
  rate has been measured.
- **No production GPU run yet.** The vLLM path and the CUDA local path are built, but not verified on
  production hardware.
- **Word times for the production model depend on the aligner,** and the aligner is not yet tested on a
  reference set. Until it runs, the vLLM engine refuses text without word times rather than returning silence.
- **Diarization** has a port, assignment and an adapter, but no NeMo loader, no speaker-count input and no
  accuracy check.
- **Local speed:** on the GPU in WSL, about 6 to 7 minutes of processing per 20-minute lecture (measured on a
  YouTube playlist run). The model runs one call at a time (D-096), so batching chunks is the next speed step.
- **Windows memory:** the stack needs a page file of at least 32 GB initial and 48 GB maximum. With the default
  (8 to 16 GB), workers fail with `MemoryError`, and CUDA allocations fail while VRAM is free, because Windows
  backs GPU memory with committed memory.
- **Native Windows GPU:** the GPU worker crashes with an access violation when the CPU worker runs alongside it
  (D-078). Run the GPU worker in WSL.
- **Failed jobs:** a job that fails permanently is recorded as `INTERNAL`. The worker logs the job id, the error
  type and its message (PR #103), but a job that failed before that change has no logged reason.
- **Search** (S18): no reranker (D-080). Ranking needs the query's words to match, and vectors only reorder those
  matches (D-086), so a synonym with no shared word is not found. Topic boundaries are not detected in v1 (D-088).
  Indexing runs in the request (D-089). Retrieval quality is unmeasured (R-009).
- **Enrichment** (S19): summaries, entities and questions need an LLM, which is not built (D-081, R-010).
- **Render cache** for subtitles is not built; renders are computed on request.

## Contributing and workflow

- Read [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CLAUDE.md`](CLAUDE.md) before changing code. Each slice is
  built from its spec on a `feat/SXX-<slug>` branch, one commit per plan step, through a pull request.
- Decisions that the spec does not cover are recorded in `docs/DECISIONS.md`, with an ADR when they are
  architectural.
- The build history is in [`docs/BUILD_LOG.md`](docs/BUILD_LOG.md). The autopilot workflow is described in
  [`docs/WORKFLOW.ar.md`](docs/WORKFLOW.ar.md) (Arabic).
