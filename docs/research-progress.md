# Research progress: extending the ML-KEM readiness study to .NET 11 and Apple Silicon

Extension of Kurtaliqi, Hoti, Rexha, *"Evaluating Post-Quantum Cryptographic Readiness on Classical Systems: An
End-to-End ML-KEM Implementation in .NET 9 and Angular"* (V1.5). Original code: `ErandKurtaliqi/ML-KEM`.

Scope (agreed): same architecture, Angular frontend, API endpoints and Bouncy Castle implementation; ML-KEM-512/768/1024
on .NET 9, 10 and 11; Apple M4 (ARM64); sequential and concurrent workloads. Out of scope: native/OpenSSL providers,
hybrid schemes, other algorithms, distributed deployments.

## Research questions and hypotheses

Hypotheses are stated neutrally before data collection (no expectation that newer runtimes are faster).

| RQ | Question | H0 (tested) | Measure | Test |
|----|----------|-------------|---------|------|
| RQ1 | How does .NET 9 → 10 → 11 affect ML-KEM performance? | No difference in median backend time / E2E latency / allocations between runtimes | per-run medians & means, B/op, GC | Welch t on run means, Mann-Whitney on run medians, Holm; Hedges g, Cliff's δ |
| RQ2 | Do the original findings remain valid on Apple Silicon ARM64? | (descriptive) sub-ms backend times; E2E < 3 ms; parameter-set ordering | same metrics vs published Intel values | descriptive, platform-level only (no inference across studies) |
| RQ3 | How does ML-KEM behave under concurrent workloads? | Throughput scales linearly with clients until saturation; error rate 0 | req/s, P50–P99.9, errors, CPU, GC, thread pool | per-level means over runs with 95 % CI; saturation knee |
| RQ4 | Does encapsulation remain a minor contributor to request latency as load grows? | KEM share of mean latency < 3 % at every concurrency level | Server-Timing `kem` / client latency | 95 % CI of share across runs vs 3 % threshold |

Practical significance threshold (pre-registered): a runtime difference is practically relevant if the median changes
by ≥ 5 %. Statistical significance is reported separately; both must be stated.

## Decisions (with reasons)

1. **Multi-targeting instead of three copies of the code.** `ML-KEM.csproj` targets `net11.0;net10.0;net9.0` from one
   source tree, with the same Bouncy Castle 2.6.2. Only documentation packages (OpenAPI, Swashbuckle) differ per
   framework, and they are not on the measured path. This isolates the runtime as the variable.
2. **Runtime patch policy: latest servicing release of each major version**, all published on 2026-11-10:
   9.0.23, 10.0.15, 11.0.0. Comparing a patched .NET 9 with an unpatched 10.0.0 would bias RQ1. 9.0.23 and 10.0.15 are
   installed inside the repo (`artifacts/dotnet9`, `artifacts/dotnet10`) with Microsoft's `dotnet-install.sh`; 11.0.0 is
   the system install. .NET 9 reached end of support on 2026-11-10 (recorded as context, not a confound).
3. **Backend benchmark is a CLI mode of the same application** (`dotnet ML-KEM.dll benchmark ...`), extending the
   original in-app Stopwatch method. Each run is a separate process, which makes runs independent replicates (fresh JIT,
   GC and caches). Five operations are timed: `keygen`, `encaps`, `decaps` (FIPS 203 interface: encoded keys in,
   bytes out), and `encrypt`/`decrypt` (the full service call that the original study's instrumentation enclosed).
4. **Warm-up design changed after a pilot.** With 200 warm-up iterations immediately before each block, the first blocks
   of a run were 2–4× slower than later ones (tiered JIT finishes on a background timer, not after a fixed call count).
   Now every block receives its 1,000 warm-up iterations first, followed by a 1 s settle pause, and only then are blocks
   measured in a per-run shuffled order (seed = run number, recorded in the JSON).
5. **Latency decomposition via W3C Server-Timing** (`total`, `svc`, `kem`), enabled only for experiments with
   `MLKEM_SERVER_TIMING=1`. Response bodies are unchanged. This answers RQ4 per request instead of combining numbers
   from separate experiments as in the original Table 7.
6. **Runtime metrics without extra tools.** A background sampler (`MLKEM_METRICS_CSV`) writes CPU, working set, GC heap,
   collections, pause time, allocations, thread pool and lock contention once per second using built-in runtime APIs,
   identical across .NET 9/10/11. (`PrivateMemorySize64` is not available on macOS and reads 0.)
7. **k6 for E2E and concurrency.** Sequential E2E keeps every request's samples (CSV); concurrent runs keep phase-tagged
   summaries only, because writing per-request CSV at > 20k req/s would compete with the server for CPU on the same machine.
8. **TLS certificate.** No ASP.NET developer certificate existed on the machine; the scripts create a self-signed
   RSA-2048 localhost certificate (same key type as the ASP.NET dev cert) in `artifacts/certs` instead of modifying the
   user keychain. Clients skip verification; the TLS handshake still takes place.
9. **Statistics in the Python standard library**, so analysis needs no installation; functions validated against
   textbook values (t critical values, Welch, exact Mann-Whitney, Holm). Figures are emitted as pgfplots for LaTeX.
10. **Correctness tests use NIST ACVP vectors** (subset with commit provenance) for key generation, encapsulation with
    fixed randomness, decapsulation including implicit rejection, and FIPS 203 key input checks.

## Findings so far (from verification, not performance results)

- **Bouncy Castle 2.6.2 performs the FIPS 203 §7.2 encapsulation-key check but not the §7.3 decapsulation-key hash
  check** for imported expanded keys (all 15 NIST "modified H" keys are accepted by the library alone). Because the API
  receives the decapsulation key from the client, the service now performs the §7.3 checks (decision 11).
- **macOS serves HTTPS with TLS 1.2**, not 1.3: .NET on macOS uses Apple's TLS stack, which (in .NET) does not offer
  TLS 1.3 server-side. The original Windows setup most likely negotiated TLS 1.3. With keep-alive the handshake is
  amortized, but this is a platform difference that must be reported. Protocol and TLS version are recorded per run.
- **Bouncy Castle 2.6.2's ML-KEM and Keccak code is scalar managed C# (no SIMD intrinsics)**, verified in the
  `release-2.6.2` sources. Platform differences therefore reflect CPU, OS and JIT, not different vector code paths.
- **The client defines "end-to-end".** In a pilot, a headless k6 client completed loopback requests in well under 1 ms,
  versus ≈ 2.4–2.9 ms reported for the original Angular/Chrome client. The encapsulation share of latency therefore
  depends strongly on the client stack; both clients are measured (decision 12).
- **Tiered JIT can keep a sequential request stream on unoptimized code** (found in the first full run, 2026-12-03).
  In 16 of 45 sequential E2E blocks the server-side `kem` time was a constant 6–7× the backend value for the whole
  block (e.g. ≈ 220 µs instead of ≈ 31 µs for ML-KEM-768), always in the first k6 process(es) after server start.
  Diagnosis on .NET 10, same level in one process, three consecutive k6 processes: 225 → 84 → 34 µs (default);
  33.7/33.9/33.5 µs with `DOTNET_TieredCompilation=0`; 34.6/31.6/31.5 µs with `DOTNET_TC_CallCountingDelayMs=0`.
  Optimized code is installed only after a quiet period without new tier-0 compilation, which an uninterrupted
  sequential stream did not provide; the short gaps between k6 processes did. Forcing the server onto efficiency
  cores (`taskpolicy -c background`) slowed it further but showed the same in-process improvement, so P/E-core
  placement is not the cause. Load tests are unaffected (15 s continuous warm-up per process; 1-VU `kem` ≈ backend).

## Status

| Task | State |
|------|-------|
| Upgrade to .NET 11 (multi-target 9/10/11), Dockerfile on .NET 11 images | done |
| Correctness tests (NIST ACVP KATs, API contract) passing on 9.0.23 / 10.0.15 / 11.0.0 | done |
| Backend benchmark CLI (1,000 warm-up, 10,000 measured, 5 runs, raw CSV.gz + JSON) | done |
| Server-Timing decomposition, runtime metrics sampler | done |
| k6 sequential E2E (1,000 warm-up + 5,000 requests) and concurrency (1/10/50/100/500 VUs) | done |
| Orchestration script, environment capture | done |
| Statistical analysis (CSV/JSON/LaTeX tables, pgfplots figures) | done |
| Pipeline smoke test (tiny settings) | done; smoke data is excluded from git and not used |
| FIPS 203 §7.3 checks + `dkcheck` benchmark op; 163 tests on all runtimes | done |
| Angular Benchmark tab (browser replication), `serve` command, browser analysis | done |
| Full automated run `study-2026-12` (backend, k6 E2E, load), 2026-12-02/03 | done; backend + load valid |
| k6 sequential E2E rerun with pre-warm (decision 14), 2026-12-04 16:40–16:49; first E2E data in `superseded/e2e-v1/` | done; 45/45 blocks stable (fifth-to-fifth spread median 0.5 %, max 10.8 %) |
| Browser replication runs (manual, Chrome 158), 2026-12-06 19:06–19:55, one server per session | done; 15/15 sessions, 225,000 requests, 0 errors |
| Literature review (31 verified references, gap analysis): `docs/literature-review.md`, `paper/references.bib` | done |
| Extended paper `paper/main.tex` (IEEEtran), authors Ariana Gashi and Blerim Rexha | complete draft, compiles with Tectonic 0.17.0 (`artifacts/tools/tectonic`), 10 pages |

## Resolved decisions (2026-12-01, with the author)

11. **FIPS 203 §7.3 checks added** to `PostQuantumCryptoService.Decapsulate` (ciphertext and key length checks, SHA3-256
    hash check via Bouncy Castle). They are therefore included in `decaps` and `decrypt` measurements; their cost is
    measured separately as the `dkcheck` operation (pilot: ≈ 1–2 µs, ≈ 4–5 % of decapsulation) so comparisons with the
    original study can be adjusted. A characterization test still documents that the library alone does not check.
12. **End-to-end is measured with two clients**: k6 (headless, automated, primary for runtime comparisons and load) and
    a browser replication of the original method (Angular `Benchmark` tab, `performance.now()` around `HttpClient`),
    run manually in Chrome. The browser tab reads `Server-Timing` (exposed via CORS) for the same decomposition.
13. **Full load-test design**: 5 runs × 3 runtimes × 3 parameter sets × 5 concurrency levels, 15 s warm-up, 60 s
    measured, 20 s cool-down (≈ 7 h, overnight, machine otherwise idle, sleep prevented with `caffeinate`).

## Decisions after the first full run (2026-12-04)

14. **Sequential E2E pre-warm.** Each server process now receives 3 rounds of unrecorded 1,000-request bursts per level
    (separate k6 processes, so the runtime sees pauses), a 5 s idle period, and then the measured blocks, each still with
    its own 1,000 warm-up requests. Runtime settings stay at their defaults (not `TieredCompilation=0`) so the E2E server
    is configured like the load tests and a normal deployment. Pilot (2 runtimes × 3 runs): all 18 blocks flat across
    the block and equal to the backend values (≈ 21/32/46 µs). The level order per run is now a balanced rotation; the
    earlier awk-seeded shuffle gave the same order in 4 of 5 runs. The browser tab got the same pre-warm (field
    "Pre-warm rounds", default 3). The first E2E data set is kept unmodified under `superseded/e2e-v1/` and not analysed.
15. **Analysis corrections before writing (2026-12-04).** (a) The practical-relevance flag compared baseline/candidate
    instead of the pre-registered change relative to the baseline (candidate/baseline − 1); fixed, which changes the
    flag only near 5 % (e.g. encaps-512 .NET 10→11, −4.9 %, is no longer flagged). (b) LaTeX headers were double-escaped
    (`\\%`). (c) Compact paper tables (`tables/paper_*.tex`) are generated by `analyze.py`, so no number is typed by hand.
    (d) One backend process (.NET 9 run 5, 19:59) coincided with macOS background activity (`studentd`); medians barely
    moved, means/P99 rose; retained as planned and reported as a threat to validity.
16. **E2E comparison uses the median for the 5 % threshold** (as pre-registered and as in the backend); before, it used the
    mean. Welch's test stays on run means; a `statistically_significant` column was added. During the rerun the macOS
    `mediaanalysisd` process (≈ 2 cores) was paused with SIGSTOP and resumed afterwards; the run started only once the
    three busiest processes used < 40 % CPU in total and the 1-min load average was < 2.5.
17. **Browser pilot (2026-12-06) kept as pilot, not data.** All 15 sessions were served by one .NET 9 process (form label
    changed, server not restarted). Archived unmodified in `superseded/browser-pilot-net9-single-server/` with a manifest.
    Pilot showed Chrome client latency 0.59–0.68 ms, KEM share 3.8–8.1 %, and `performance.now()` resolution of 0.1 ms
    (all medians 0.600 ms) → browser medians are quantized; means over 5,000 requests are used. Session links now prefill
    the form (`?tab=benchmark&runtime=…&run=…&levels=…`), one server process per session, and every session's files are
    checked against the runtime of the server that was actually running before they are filed.
18. **"Disturbed session" rule introduced and withdrawn (2026-12-06).** After browser session 2 (net10.0) showed server
    totals 2.6–5× the k6 values, a rule "> 2× k6 = disturbed, archive and repeat" was set. Session 3 (net11.0) also
    failed it with no user activity. A paced-k6 diagnostic (`results/raw/study-2026-12/diagnostics/paced-k6/`) showed
    that 0.6 ms idle gaps between requests slow server-side work 2.6–4× on every runtime (power management / wake-up),
    so the rule measured a real effect, not disturbance. The rule was withdrawn, session 2 restored unchanged, and all
    15 sessions are analysed. Finding: at browser pace .NET 10/11 are +56–109 % (mean) slower than .NET 9; mechanism not
    isolated (stated as hypothesis in the paper).
19. **Load-test request count and warm-up failures (2026-12-06).** The paper first said "73.1 million requests"; that was
    the sum of per-configuration means over runs. The measured requests total 365,348,274, all without failure. In 44 of
    the 45 runs at 500 VUs, k6 logged connection resets while opening 500 connections at the start of the warm-up
    (1,539,266 failed attempts, all within the first 15 s; none in a measured phase). The 33 k6 logs larger than 1 MB
    (these warnings) were compressed losslessly to `k6.log.gz` before committing; no other raw file was changed.

## Follow-up diagnostics (2026-12-21)

20. **.NET 11 GC frequency explained by DATAS.** Backend benchmark with `DOTNET_GCDynamicAdaptationMode=0`: .NET 11
    falls from 1,326-1,974 to 42 gen0 collections per run (= .NET 9/10), P99/median from 2.1-3.6 to 1.3; no effect on
    .NET 9/10. Single diagnostic runs (3 for .NET 11), not part of the main campaign; added to the paper as such
    (`results/raw/study-2026-12/diagnostics/gc-datas`).
21. **Browser-pace slowdown narrowed, not explained.** Turning off DATAS, thread-pool spinning or socket-completion
    hand-off did not remove the .NET 10/11 extra cost, and the effect was smaller than on 2026-12-06 (+12-18 % vs about
    +45 %). A test without a server showed the idle-gap slowdown on every runtime but less on .NET 10/11, so the extra
    cost lies in the server path. Paper text changed from a guess (thread pool / I/O waiting) to these findings
    (`diagnostics/paced-k6-variants`, `diagnostics/paced-noserver`).
