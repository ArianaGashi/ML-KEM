# Reproducing the experiments

## Requirements
- macOS on Apple Silicon (study platform) or any OS supported by .NET (see Windows notes below)
- .NET SDK 11 (`dotnet --version` ≥ 11.0.100) and Python 3 (standard library only)
- `openssl` (for the throwaway localhost certificate) and `curl`

Repo-local tools (no system changes; everything lands in the git-ignored `artifacts/` folder):

```bash
curl -sSfL https://dot.net/v1/dotnet-install.sh -o artifacts/tools/dotnet-install.sh
bash artifacts/tools/dotnet-install.sh --version 9.0.23  --runtime aspnetcore --install-dir "$PWD/artifacts/dotnet9"  --no-path
bash artifacts/tools/dotnet-install.sh --version 10.0.15 --runtime aspnetcore --install-dir "$PWD/artifacts/dotnet10" --no-path
# k6: download k6-v2.4.0-macos-arm64.zip from https://github.com/grafana/k6/releases, verify against
# k6-v2.4.0-checksums.txt, and place the binary at artifacts/tools/k6
```
The scripts use `artifacts/dotnet9|dotnet10` and `artifacts/tools/k6` when present, otherwise the system `dotnet`/`k6`.

## Correctness tests
```bash
dotnet build tests/ML-KEM.Tests -c Release
artifacts/dotnet9/dotnet  tests/ML-KEM.Tests/bin/Release/net9.0/ML-KEM.Tests.dll
artifacts/dotnet10/dotnet tests/ML-KEM.Tests/bin/Release/net10.0/ML-KEM.Tests.dll
dotnet                    tests/ML-KEM.Tests/bin/Release/net11.0/ML-KEM.Tests.dll
```
(xUnit v3 test projects are executables, so each runtime's own host runs them; `dotnet test` works for the system runtime.)

## Running the experiments
Prepare the machine: AC power, Low Power Mode off, other applications closed, no Time Machine/Spotlight indexing,
lid open. The environment (model, cores, OS, power, thermal state, load average, runtimes, git commit) is captured
automatically into `results/raw/<session>/env.json`.

```bash
# ≈ 7 h; caffeinate prevents idle sleep, nohup keeps it running if the terminal closes
SESSION=study-2026-12 nohup caffeinate -i scripts/run-experiments.sh all > results/study-2026-12.out 2>&1 &
# or step by step:
SESSION=study-2026-12 scripts/run-experiments.sh publish
SESSION=study-2026-12 scripts/run-experiments.sh backend
SESSION=study-2026-12 scripts/run-experiments.sh e2e
SESSION=study-2026-12 scripts/run-experiments.sh load
```
All knobs are environment variables documented at the top of `scripts/run-experiments.sh` (runs, iterations, VU levels,
durations, cool-down). Runtime order is rotated per run and block/level order shuffled per run with recorded seeds.

Quick pipeline check (≈ 2 min, not experimental data):
```bash
SESSION=smoke RUNS=1 BACKEND_WARMUP=200 BACKEND_ITERATIONS=500 E2E_WARMUP=50 E2E_REQUESTS=200 \
LOAD_VUS="1 50" LOAD_WARMUP=3s LOAD_DURATION=5s LOAD_RUNS=1 LOAD_LEVELS=768 COOLDOWN=1 scripts/run-experiments.sh all
```

## Browser replication of the original end-to-end method (manual)
```bash
(cd ml-kem-frontend && npm ci && npx ng build --configuration production)   # once
SESSION=study-2026-12 scripts/run-experiments.sh serve net11.0 1             # one runtime + run at a time
```
1. In Chrome, open `https://127.0.0.1:7123/api/PostQuantumCrypto/algorithms` once and accept the self-signed certificate.
2. Open `http://localhost:4200`, tab **Benchmark**: set runtime label and run number, keep 3 pre-warm rounds,
   1000 warm-up / 5000 requests, click **Run** and leave the tab in the foreground until "Done." (background tabs are
   throttled). The pre-warm is required: without pauses, tiered JIT may not install optimized code (decision 14).
3. Move the downloaded `browser_<tfm>_run<k>_*.csv/.json` files into `results/raw/<session>/browser/<tfm>/run<k>/`.
4. Ctrl-C the script; repeat for each runtime (net9.0, net10.0, net11.0) and run 1–5, rotating the runtime order.
   Change the level order per run (e.g. run 1: 512,768,1024; run 2: 768,1024,512; ...).

## Analysis
```bash
python3 analysis/analyze.py results/raw/<session>      # -> results/analysis/<session>/
```
Outputs: `*_summary.csv`, `*_runtime_comparisons.csv`, `load_saturation.csv`, `historical_comparison.csv`,
`summary.json`, LaTeX tables in `tables/`, pgfplots figures in `figures/`. Raw data is never modified.

## Data layout
```
results/raw/<session>/env.json, session.log
  backend/backend_<tfm>_run<k>.csv.gz   every measured iteration (ns) + backend_<tfm>_run<k>.json (summary, env, block order)
  e2e/<tfm>/run<k>/ML-KEM-<lvl>.raw.csv.gz   k6 samples per request (+ Server-Timing), summary.json, metrics.csv, api.log
  load/<tfm>/ML-KEM-<lvl>/vus<N>/run<k>/summary.json, metrics.csv, timing.json, api.log, k6.log
```

## Windows x86-64 (rerunning the original platform)
The code and tests are platform-neutral. On Windows, install the 9.0.23 and 10.0.15 runtimes with
`dotnet-install.ps1 -Runtime aspnetcore -Version <v> -InstallDir artifacts\dotnet9|dotnet10` and k6 for Windows, then
run the same steps from Git Bash or WSL-less Bash (the orchestration script uses `bash`, `curl`, `openssl`, `python3`).
Kestrel on Windows negotiates TLS 1.3 (on macOS: TLS 1.2), which must be noted when comparing platforms.

## Known limitations of the setup
- Client (k6) and server share one machine; under high concurrency k6 competes for CPU with the server.
- macOS schedules threads across 4 performance and 6 efficiency cores; affinity cannot be pinned.
- Loopback networking only; no real network latency.
- `PrivateMemorySize64` is unavailable on macOS (reported as 0); working set and GC heap are used instead.
- Energy is not measured (`powermetrics` requires root).

## Building the paper
```bash
# Tectonic 0.17.0 (aarch64-apple-darwin, sha256 a3f1cac7c5678f01661a92212f58480ae3b0634115d880dbc59e2953ded45667)
# placed at artifacts/tools/tectonic; it downloads the TeX packages it needs on first use.
python3 analysis/analyze.py results/raw/study-2026-12          # regenerates tables/figures used by the paper
(cd paper && ../artifacts/tools/tectonic -X compile --outdir ../artifacts/paper main.tex)   # -> artifacts/paper/main.pdf
```
