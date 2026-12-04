#!/usr/bin/env bash
# Orchestrates the extended ML-KEM experiments on one machine.
#
#   scripts/run-experiments.sh <command> [options via env]
#
# Commands
#   env          capture the experimental environment            -> results/raw/$SESSION/env.json
#   publish      Release-publish the API for every runtime        -> artifacts/<tfm>/
#   backend      backend micro-benchmarks (RUNS x RUNTIMES processes)
#   e2e          sequential end-to-end HTTPS benchmark (k6)
#   load         concurrent workload sweep (k6)
#   all          env + publish + backend + e2e + load
#   serve <tfm> <run>   start one runtime's API + the Angular production build for the browser benchmark tab
#
# Environment (defaults follow the study design; reduce for smoke tests)
#   SESSION=<name>           results folder name (default: date-time)
#   RUNTIMES="net9.0 net10.0 net11.0"
#   LEVELS="512 768 1024"
#   RUNS=5                   independent runs (fresh process each)
#   BACKEND_WARMUP=1000  BACKEND_ITERATIONS=10000
#   E2E_WARMUP=1000      E2E_REQUESTS=5000   E2E_PREWARM_ROUNDS=3  E2E_SETTLE=5 (pre-warm bursts per level, then s idle)
#   LOAD_VUS="1 10 50 100 500"  LOAD_WARMUP=15s  LOAD_DURATION=60s
#   LOAD_RUNTIMES (default: $RUNTIMES)  LOAD_LEVELS (default: $LEVELS)  LOAD_RUNS (default: 5)
#   COOLDOWN=20              seconds idle between processes (thermal recovery)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SESSION="${SESSION:-$(date +%Y%m%d-%H%M%S)}"
OUT="$ROOT/results/raw/$SESSION"
RUNTIMES="${RUNTIMES:-net9.0 net10.0 net11.0}"
LEVELS="${LEVELS:-512 768 1024}"
RUNS="${RUNS:-5}"
BACKEND_WARMUP="${BACKEND_WARMUP:-1000}"
BACKEND_ITERATIONS="${BACKEND_ITERATIONS:-10000}"
E2E_WARMUP="${E2E_WARMUP:-1000}"
E2E_REQUESTS="${E2E_REQUESTS:-5000}"
E2E_PREWARM_ROUNDS="${E2E_PREWARM_ROUNDS:-3}"
E2E_SETTLE="${E2E_SETTLE:-5}"
LOAD_VUS="${LOAD_VUS:-1 10 50 100 500}"
LOAD_WARMUP="${LOAD_WARMUP:-15s}"
LOAD_DURATION="${LOAD_DURATION:-60s}"
LOAD_RUNTIMES="${LOAD_RUNTIMES:-$RUNTIMES}"
LOAD_LEVELS="${LOAD_LEVELS:-$LEVELS}"
LOAD_RUNS="${LOAD_RUNS:-5}"
COOLDOWN="${COOLDOWN:-20}"
PORT="${PORT:-7123}"
BASE_URL="https://127.0.0.1:$PORT"
CERT_DIR="$ROOT/artifacts/certs"
CERT="$CERT_DIR/localhost.pfx"
CERT_PASSWORD="mlkem-benchmark"   # throwaway local self-signed certificate, not a secret

# Repo-local tools (installed into artifacts/ without system changes) take precedence when present.
K6="${K6:-$([[ -x "$ROOT/artifacts/tools/k6" ]] && echo "$ROOT/artifacts/tools/k6" || echo k6)}"
# dotnet host per runtime. Policy: latest servicing release of each major version (all released 2026-11-10):
# 9.0.23 and 10.0.15 live in artifacts/dotnet9|dotnet10 (official dotnet-install.sh, runtime only); 11.0.0 is the
# system install. Falls back to the system dotnet when a repo-local runtime is absent.
dotnet_for() {
  local local_host="$ROOT/artifacts/dotnet${1#net}"; local_host="${local_host%.0}/dotnet"
  if [[ "$1" != net11.0 && -x "$local_host" ]]; then echo "$local_host"; else echo dotnet; fi
}

log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*" | tee -a "$OUT/session.log" >&2; }

# Rotate the runtime order per run (run 1: a b c, run 2: b c a, ...) so no runtime always runs first/last.
rotated() { local run=$1; shift; local arr=($@) n=$#; for ((i = 0; i < n; i++)); do printf '%s ' "${arr[$(((i + run - 1) % n))]}"; done; }

# Deterministic per-run shuffle of a word list (seeded by run number, recorded in the log).
shuffled() { local seed=$1; shift; printf '%s\n' "$@" | awk -v s="$seed" 'BEGIN{srand(s)}{print rand()"\t"$0}' | sort -n | cut -f2 | tr '\n' ' '; }

cooldown() { log "cool-down ${COOLDOWN}s"; sleep "$COOLDOWN"; }

capture_env() {
  mkdir -p "$OUT"
  # Later commands in an existing session (reruns, browser serving) must not overwrite the first env.json.
  local env_file="$OUT/env.json"
  [[ -e "$env_file" ]] && env_file="$OUT/env-${1:-capture}-$(date +%Y%m%d-%H%M%S).json"
  python3 -I - "$env_file" "$ROOT" "$K6" "$(dotnet_for net9.0)" "$(dotnet_for net10.0)" <<'PY'
import json, platform, subprocess, sys, datetime
def sh(*cmd):
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception as e: return f"unavailable: {e}"
out, root = sys.argv[1], sys.argv[2]
env = {
  "capturedUtc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
  "machineModel": sh("sysctl", "-n", "hw.model"),
  "cpu": sh("sysctl", "-n", "machdep.cpu.brand_string"),
  "performanceCores": sh("sysctl", "-n", "hw.perflevel0.physicalcpu"),
  "efficiencyCores": sh("sysctl", "-n", "hw.perflevel1.physicalcpu"),
  "logicalCpus": sh("sysctl", "-n", "hw.logicalcpu"),
  "memoryBytes": sh("sysctl", "-n", "hw.memsize"),
  "os": sh("sw_vers"),
  "kernel": platform.platform(),
  "power": sh("pmset", "-g", "batt"),
  "lowPowerMode": sh("pmset", "-g"),
  "thermal": sh("pmset", "-g", "therm"),
  "loadAverage": sh("sysctl", "-n", "vm.loadavg"),
  "dotnetRuntimes": sh("dotnet", "--list-runtimes"),
  "dotnetSdks": sh("dotnet", "--list-sdks"),
  "k6": sh(sys.argv[3], "version"),
  "dotnet9Host": sys.argv[4], "dotnet9Runtimes": sh(sys.argv[4], "--list-runtimes"),
  "dotnet10Host": sys.argv[5], "dotnet10Runtimes": sh(sys.argv[5], "--list-runtimes"),
  "gitCommit": sh("git", "-C", root, "rev-parse", "HEAD"),
  "gitDirty": sh("git", "-C", root, "status", "--porcelain"),
}
json.dump(env, open(out, "w"), indent=1)
PY
  log "environment -> $env_file"
}

publish() {
  for tfm in $RUNTIMES; do
    log "publish $tfm"
    dotnet publish "$ROOT/ML-KEM/ML-KEM.csproj" -c Release -f "$tfm" -o "$ROOT/artifacts/$tfm" -p:UseAppHost=false --nologo -v q
  done
}

ensure_cert() {
  [[ -f "$CERT" ]] && return
  mkdir -p "$CERT_DIR"
  log "creating self-signed RSA-2048 localhost certificate (same key type as the ASP.NET dev cert)"
  openssl req -x509 -newkey rsa:2048 -sha256 -days 365 -nodes -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
    -keyout "$CERT_DIR/localhost.key" -out "$CERT_DIR/localhost.crt" 2>/dev/null
  openssl pkcs12 -export -out "$CERT" -inkey "$CERT_DIR/localhost.key" -in "$CERT_DIR/localhost.crt" \
    -passout "pass:$CERT_PASSWORD"
}

API_PID=""
start_api() { # $1 tfm, $2 metrics csv, $3 log file
  ensure_cert
  ASPNETCORE_ENVIRONMENT=Production \
  ASPNETCORE_URLS="$BASE_URL" \
  ASPNETCORE_Kestrel__Certificates__Default__Path="$CERT" \
  ASPNETCORE_Kestrel__Certificates__Default__Password="$CERT_PASSWORD" \
  Logging__LogLevel__Default=Warning \
  MLKEM_SERVER_TIMING=1 \
  MLKEM_METRICS_CSV="$2" \
    "$(dotnet_for "$1")" "$ROOT/artifacts/$1/ML-KEM.dll" >"$3" 2>&1 &
  API_PID=$!
  for _ in $(seq 1 60); do
    if curl -sk -o /dev/null "$BASE_URL/api/PostQuantumCrypto/algorithms"; then return 0; fi
    kill -0 "$API_PID" 2>/dev/null || { log "API ($1) exited; see $3"; return 1; }
    sleep 0.5
  done
  log "API ($1) did not become ready"; return 1
}

stop_api() {
  [[ -n "$API_PID" ]] || return 0
  kill "$API_PID" 2>/dev/null || true
  wait "$API_PID" 2>/dev/null || true
  API_PID=""
}
trap stop_api EXIT

run_backend() {
  mkdir -p "$OUT/backend"
  for run in $(seq 1 "$RUNS"); do
    for tfm in $(rotated "$run" $RUNTIMES); do
      log "backend run $run/$RUNS $tfm"
      "$(dotnet_for "$tfm")" "$ROOT/artifacts/$tfm/ML-KEM.dll" benchmark --run "$run" \
        --warmup "$BACKEND_WARMUP" --iterations "$BACKEND_ITERATIONS" \
        --levels "$(echo $LEVELS | tr ' ' ',')" --out "$OUT/backend" | tee -a "$OUT/session.log"
      cooldown
    done
  done
}

run_e2e() {
  mkdir -p "$OUT/e2e"
  for run in $(seq 1 "$RUNS"); do
    for tfm in $(rotated "$run" $RUNTIMES); do
      local dir="$OUT/e2e/$tfm/run$run"; mkdir -p "$dir"
      start_api "$tfm" "$dir/metrics.csv" "$dir/api.log"
      # Level order: balanced rotation (each level first/middle/last equally often across runs).
      local order; order=$(rotated "$run" $LEVELS)
      log "e2e run $run/$RUNS $tfm level order: $order"
      # Pre-warm every level in separate k6 processes (bursts with short pauses), then idle. Tiered JIT
      # installs optimized code only after a quiet period with no new tier-0 compilation; one continuous
      # sequential stream can stay on unoptimized code for thousands of requests (see decision 14).
      mkdir -p "$dir/prewarm"
      for round in $(seq 1 "$E2E_PREWARM_ROUNDS"); do
        for lvl in $order; do
          "$K6" run --quiet -e LEVEL="MLKem$lvl" -e WARMUP="$E2E_WARMUP" -e REQUESTS=0 \
            -e RUNTIME="$tfm" -e RUN="$run" -e BASE_URL="$BASE_URL" \
            -e OUT="$dir/prewarm/round$round-ML-KEM-$lvl.summary.json" \
            "$ROOT/load/e2e-sequential.js" >>"$dir/k6.log" 2>&1 || log "pre-warm $lvl: k6 exit $?"
        done
      done
      sleep "$E2E_SETTLE"
      for lvl in $order; do
        "$K6" run --quiet -e LEVEL="MLKem$lvl" -e WARMUP="$E2E_WARMUP" -e REQUESTS="$E2E_REQUESTS" \
          -e RUNTIME="$tfm" -e RUN="$run" -e BASE_URL="$BASE_URL" -e OUT="$dir/ML-KEM-$lvl.summary.json" \
          --out "csv=$dir/ML-KEM-$lvl.raw.csv.gz" "$ROOT/load/e2e-sequential.js" >>"$dir/k6.log" 2>&1
      done
      stop_api
      cooldown
    done
  done
}

run_load() {
  mkdir -p "$OUT/load"
  ulimit -n 10240 2>/dev/null || log "warning: could not raise open-file limit ($(ulimit -n))"
  for run in $(seq 1 "$LOAD_RUNS"); do
    for tfm in $(rotated "$run" $LOAD_RUNTIMES); do
      for lvl in $(shuffled "$run" $LOAD_LEVELS); do
        for vus in $(shuffled "$((run * 7))" $LOAD_VUS); do
          local dir="$OUT/load/$tfm/ML-KEM-$lvl/vus$vus/run$run"; mkdir -p "$dir"
          start_api "$tfm" "$dir/metrics.csv" "$dir/api.log"
          log "load run $run/$LOAD_RUNS $tfm ML-KEM-$lvl vus=$vus"
          local t0; t0=$(python3 -I -c 'import time; print(time.time())')
          "$K6" run --quiet -e LEVEL="MLKem$lvl" -e VUS="$vus" -e WARMUP="$LOAD_WARMUP" -e DURATION="$LOAD_DURATION" \
            -e RUNTIME="$tfm" -e RUN="$run" -e BASE_URL="$BASE_URL" -e OUT="$dir/summary.json" \
            "$ROOT/load/concurrency.js" >"$dir/k6.log" 2>&1 || log "k6 reported failures (see $dir/k6.log)"
          printf '{"k6StartEpoch": %s, "k6EndEpoch": %s}\n' "$t0" "$(python3 -I -c 'import time; print(time.time())')" >"$dir/timing.json"
          stop_api
          cooldown
        done
      done
    done
  done
}

# Browser replication: serve one runtime's API (Server-Timing + metrics on) and the production Angular build.
# Downloads from the Benchmark tab go to ~/Downloads; move them into $OUT/browser/<tfm>/run<k>/ afterwards.
serve_browser() {
  local tfm="${1:?usage: serve <net9.0|net10.0|net11.0> <run>}" run="${2:-1}"
  local dir="$OUT/browser/$tfm/run$run" dist="$ROOT/ml-kem-frontend/dist/ml-kem-frontend/browser"
  [[ -f "$dist/index.html" ]] || { log "build the frontend first: (cd ml-kem-frontend && npx ng build --configuration production)"; exit 1; }
  mkdir -p "$dir"
  start_api "$tfm" "$dir/metrics.csv" "$dir/api.log"
  python3 -m http.server 4200 --bind localhost --directory "$dist" >"$dir/frontend.log" 2>&1 &
  local web_pid=$!
  trap 'kill $web_pid 2>/dev/null; stop_api' EXIT
  log "serving $tfm (run $run): API $BASE_URL, frontend http://localhost:4200 -> Benchmark tab; Ctrl-C to stop"
  log "first open $BASE_URL/api/PostQuantumCrypto/algorithms once in the same browser and accept the self-signed certificate"
  wait "$API_PID"
}

mkdir -p "$OUT"
case "${1:-}" in
  env) capture_env ;;
  publish) publish ;;
  backend) capture_env backend; run_backend ;;
  e2e) capture_env e2e; run_e2e ;;
  load) capture_env load; run_load ;;
  all) capture_env; publish; run_backend; run_e2e; run_load ;;
  serve) capture_env serve; serve_browser "${2:-}" "${3:-1}" ;;
  *) sed -n '2,25p' "$0"; exit 1 ;;
esac
log "done: $OUT"
