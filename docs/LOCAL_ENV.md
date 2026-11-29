# Local environment

Filled by the autopilot during bootstrap from read-only commands. Re-run discovery if hardware changes.

| Item | Value | Command |
|---|---|---|
| OS / version | Windows 11 Pro 10.0.26200 (Git Bash MSYS, MINGW64) | `uname -a`, `systeminfo` |
| CPU cores | 12 | `nproc` |
| RAM | 32 GB total (~10.7 GB free at bootstrap) | `systeminfo` |
| Free disk | 115 GB free on D: (82% used) | `df -h .` |
| GPU / VRAM | NVIDIA Quadro RTX 5000, 16384 MiB, driver 580.92 (Turing, no BF16) | `nvidia-smi` |
| Docker / Compose | Docker Engine 29.9.1 (Desktop, linux), Compose v5.6.0 | `docker version`, `docker compose version` |
| uv / Python | uv 0.12.13; Python 3.12.10 in `.venv` | `uv --version` |
| FFmpeg | 9.0.1 full build (gyan.dev) | `ffmpeg -version` |
| GitHub CLI | 2.97.0, logged in | `gh auth status` |

## Chosen local runtime profile
Profile: `local-gpu`, updated 2026-11-29. Whisper large-v3-turbo through transformers, FP16 on the Quadro RTX 5000,
run in WSL2 (D-078, D-063). The first table above is the bootstrap record; this section is what runs now.
ASR engine locally: `whisper_local` (`openai/whisper-large-v3-turbo`); one model call at a time (D-096).
Object storage locally: MinIO (Chainguard image) — see D-002
Database: Postgres 16 with pgvector in Docker (`make up`).
How to start: see the README, "Running a folder or a playlist on this machine". In short: `make up`, the API and
the CPU worker on Windows, the GPU worker in WSL, then `uv run te transcribe-dir <folder>`.
How to demo one file: `uv run te transcribe FILE --formats json,txt,srt,vtt --chapters --out out`, which writes
`out/<clip>--<job>/` with a manifest and checksums. `make demo FILE=...` runs the same command.

## Known local limitations
- Docker Desktop can't use the GPU for the vLLM BF16 path (Turing has no BF16); local ASR is FP16 instead.
- **Commit limit.** Windows commit is RAM plus page file. With the default page file (8 GB initial, 16 GB max) the
  stack hit the limit: CPU workers raised `MemoryError`, the ONNX aligner failed with `bad allocation`, and CUDA
  allocations failed with VRAM free. The page file was raised to 32 GB initial and 48 GB maximum, which fixed it.
- **Native Windows GPU** crashes with an access violation when the CPU worker runs alongside it (D-078).
- **Docker Desktop** must be started by hand after a restart; `docker compose up -d --wait` then brings Postgres
  and MinIO back.
- **Stray `_legacy` outputs** are in `out/_legacy/` (eight old demo files). Nothing was deleted.
- Pulls from `minio/minio` and `quay.io/minio/minio` are refused on this machine (D-002).
- The `nul` file at repo root is a stray HTML download (gitignored); not part of the build.
