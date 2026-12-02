# Literature review: positioning the .NET 11 / Apple Silicon extension

Prepared 2026-12-01. Every reference below was checked against a primary registry or the publisher: DOIs resolved via
the Crossref API, preprints via the arXiv API, IETF documents via the IETF Datatracker and RFC Editor, and web documents
by retrieving the page. Items that could not be verified are listed in §7 and are **not** cited. BibTeX:
`paper/references.bib`.

## 1. Search scope and method

- **Question:** has ML-KEM performance been evaluated (a) in a managed runtime with a pure managed implementation,
  (b) across successive runtime versions, (c) on Apple Silicon vs. x86-64, (d) inside a full-stack web application with
  per-request latency decomposition, (e) under concurrent load?
- **Sources:** Crossref, IACR ePrint, arXiv, NDSS/ACM/IEEE/Springer/MDPI proceedings, IETF Datatracker, NIST CSRC,
  vendor documentation for the tools used (Microsoft, Grafana k6, W3C).
- **Terms (combinations):** ML-KEM, Kyber, post-quantum, benchmark, performance, TLS, concurrency, throughput, load,
  ARM64, Apple M1/M-series, NEON, x86-64, managed runtime, Java, .NET, C#, Bouncy Castle, JIT warm-up.
- **Inclusion:** peer-reviewed papers, standards, and preprints with verifiable identifiers (2016–2026). Vendor blogs are
  used only as context for deployment practice, never as evidence for performance claims.

## 2. Standards and deployment context

| Ref | Item | Relevance |
|-----|------|-----------|
| [1] | NIST FIPS 203 (Aug 2024), ML-KEM-512/768/1024 | Algorithm, parameter sets, input checks (§7.2, §7.3) tested in this study |
| [2] | Bos et al., CRYSTALS-Kyber, EuroS&P 2018 | Design origin of ML-KEM |
| [3] | RFC 9954, Hybrid Key Exchange in TLS 1.3 (Jul 2026) | Hybrid design: context / future work (out of scope) |
| [4] | RFC 10024, PQ/T Hybrid Key Agreement for TLS 1.3 (Aug 2026), e.g. X25519MLKEM768 | Same |
| [5] | Microsoft, `System.Security.Cryptography.MLKem` API docs | Native ML-KEM exists in .NET 10+; this study deliberately keeps Bouncy Castle (scope) |
| [6] | Microsoft, STS releases supported for 24 months (2025) | .NET 9 reached end of support on 2026-11-10 |
| [7] | NIST ACVP-Server test vectors | Source of the known-answer tests |
| [8] | Westerbaan & Rubin, Cloudflare (2022) | Real-world PQ deployment context (cited by the original study) |

## 3. Prior performance work, by layer

**Primitive level (optimized native code).** The Open Quantum Safe project provides reference and optimized
implementations and benchmarking (liboqs) [9]. Becker et al. show hand-vectorized NEON NTTs for Kyber on Cortex-A72 and
**Apple M1** [10]: on ARM, ML-KEM speed depends heavily on SIMD implementation work. Rodriguez-Alvarez compares Kyber with
RSA/ECC on an Intel Xeon and an ARM Neoverse-N1 with processor acceleration (AES-NI, ASIMD), reporting cycles [11].
*All of these study C/assembly implementations; none uses a managed runtime.*

**Protocol level (TLS).** Paquin et al. benchmark PQ KEMs and signatures in TLS 1.3 under emulated network conditions
[12]; Sikeridis et al. study PQ authentication in TLS 1.3 including server throughput under load [13]; Souvatzidaki &
Limniotis measure handshake latency with Kyber, HQC and BIKE under packet loss [14]. Dubetskyy & Cano evaluate PQ TLS 1.3
in OpenSSL 3.4/3.5 as a systems problem (microbenchmarks, TTFB, network impairment, concurrency) on two x86-64 systems and
note that same-host client/server measurements capture the combined workload [15]. Rios & Montenegro present a multi-layer
framework (primitive → TLS → VPN) on two hardware platforms and find that **the relative performance of platforms shifts
between isolated primitives and higher protocol layers** [16]. Pedone & Pirandola model the maximum sustainable PQ
handshake rate analytically [17].

**Application level under concurrency.** Lingala et al. measure per-object ML-KEM encryption in an S3-compatible store
with up to 500 concurrent workers, two processor types and pre-registered equivalence tests; ML-KEM reduced throughput
only when the client CPU was at or near saturation (4.0–4.9 %), and the size of the loss depended on how the library was
called [18]. Their clients are Python (liboqs bindings) and Go; the measured component is the storage client, not a
web API server.

**The original study.** Kurtaliqi, Hoti and Rexha integrate Bouncy Castle ML-KEM into a .NET 9 Web API with an Angular
client on an Intel i5-13400 (Windows 11), report sub-millisecond backend times and < 3 ms local E2E latency with the KEM
below 3 % of request time, and name concurrency, newer runtimes (.NET 10), larger samples and ARM platforms as future
work [19]. This extension addresses exactly those items.

## 4. Benchmarking methodology for managed runtimes

- Georges et al. show that JIT/GC-based platforms need statistically rigorous evaluation with multiple VM invocations
  and confidence intervals; single-run means can mislead [20].
- Kalibera & Jones give a method for choosing repetitions at each level (process vs. iteration) [21]; this study uses
  the process launch as the unit of replication.
- Barrett et al. find that many VM benchmarks never reach a steady state or slow down after warm-up [22]; consistent with
  our pilot, where blocks measured right after short warm-up were 2–4× slower until tiered JIT finished.
- Hoefler & Belli propose rules for reporting performance results (variability, CIs, non-parametric statistics) [23].
- Akinshin covers .NET-specific pitfalls (tiered JIT, GC modes, timer resolution) [24].
- Statistical methods used: Welch's t-test [25], Mann–Whitney U [26], Holm's correction [27], Hedges' g [28],
  Cliff's δ [29].

## 5. Gap analysis

| Dimension | Prior work covering it | Covered here |
|-----------|-----------------------|--------------|
| ML-KEM in a managed runtime with a pure managed implementation | none found (original study is the only .NET work; Java/BC only in grey literature) | yes (Bouncy Castle C#) |
| Same code across successive runtime versions (.NET 9 → 10 → 11) | none found | yes (RQ1) |
| Apple Silicon | primitives in C/NEON [10]; ARM server platforms [11], [16], [18] | yes, managed code on M4 (RQ2) |
| Full-stack web API with per-request decomposition (Server-Timing) | original study decomposed means from separate experiments [19] | yes (RQ4) |
| Concurrent load with ML-KEM | TLS servers [13], [15]; storage client [18] | yes, web API server (RQ3) |
| Process-level replication, CIs, effect sizes | [18] (pre-registration); methodology refs [20]–[23] | yes |
| Browser vs. headless client effect on E2E share | none found | yes (two clients) |

**Gap:** no published study evaluates a pure managed ML-KEM implementation across successive versions of a managed
runtime, on Apple Silicon, inside a web application with per-request latency decomposition under concurrent load.

**What is not new (stated plainly):** that ML-KEM primitives are fast on commodity CPUs [9]–[11]; that PQ cost under load
is small with connection reuse [13], [15], [18]; and ARM-vs-x86 comparisons in general [11], [16], [18].

**Verifiable property of the measured implementation (relevant to RQ2):** the Bouncy Castle 2.6.2 ML-KEM sources
(`crypto/src/crypto/kems/mlkem/*.cs`) and its Keccak/SHAKE digest contain no hardware intrinsics or SIMD code; the
library's x86 intrinsics are used elsewhere (checked at tag `release-2.6.2`). ML-KEM therefore runs as scalar
JIT-compiled code on both platforms, unlike the hand-vectorized C implementations in [10], [11]. Cross-platform
differences in this study thus reflect CPU microarchitecture, OS, and JIT code generation rather than different SIMD code
paths. AES-GCM is an exception: it uses the OS cryptographic library (Apple on macOS, CNG on Windows).

## 6. How the literature informs the hypotheses (not their direction)

- [16] shows platform rankings can change between primitive and system level → RQ2 compares both levels separately and
  does not extrapolate from backend results to E2E.
- [18] observed ML-KEM costs mainly near CPU saturation → RQ3/RQ4 report the KEM share per concurrency level and the
  saturation point, rather than one aggregate.
- [15] warns that same-host load tests measure client + server together → the server process CPU is sampled separately,
  and this remains a threat to validity.
- [20]–[22] → process-level replication, global warm-up with settle pause, CIs over runs.

## 7. Considered but not cited

- IACR ePrint 2026/1467 (reported as a TIFS 2026 benchmark including Apple M1 Pro): could not be retrieved; excluded.
- NIST IR 8547 final version (reported 2026-10-27): only secondary sources found; cite the NIST page only after checking
  the final text on csrc.nist.gov.
- Vendor and blog benchmarks of Bouncy Castle Java vs. liboqs, AWS ML-KEM production figures, the "capacity knee" blog:
  context only, not peer-reviewed.
- TLS 1.2 on macOS: no official .NET statement found; instead measured directly. The .NET 11 Kestrel server on macOS
  27.0.1 rejected a forced TLS 1.3 handshake (`openssl s_client -tls1_3`: protocol-version alert) and negotiated TLS 1.2
  (ECDHE-RSA-AES256-GCM-SHA384).

## References (IEEE style)

[1] National Institute of Standards and Technology, "Module-Lattice-Based Key-Encapsulation Mechanism Standard," FIPS 203, Aug. 2024, doi: 10.6028/NIST.FIPS.203.
[2] J. Bos, L. Ducas, E. Kiltz, T. Lepoint, V. Lyubashevsky, J. M. Schanck, P. Schwabe, G. Seiler, D. Stehlé, "CRYSTALS – Kyber: A CCA-Secure Module-Lattice-Based KEM," in Proc. IEEE EuroS&P, 2018, pp. 353–367, doi: 10.1109/EuroSP.2018.00032.
[3] D. Stebila, S. Fluhrer, S. Gueron, "Hybrid Key Exchange in TLS 1.3," RFC 9954, Jul. 2026.
[4] K. Kwiatkowski, P. Kampanakis, B. E. Westerbaan, D. Stebila, "Post-Quantum Traditional (PQ/T) Hybrid Key Agreement Mechanisms for TLS 1.3," RFC 10024, Aug. 2026.
[5] Microsoft, "MLKem Class (System.Security.Cryptography)," Microsoft Learn. [Online]. Available: https://learn.microsoft.com/dotnet/api/system.security.cryptography.mlkem
[6] Microsoft .NET Team, ".NET STS releases supported for 24 months," .NET Blog, Sep. 2025. [Online]. Available: https://devblogs.microsoft.com/dotnet/dotnet-sts-releases-supported-for-24-months/
[7] NIST, "ACVP-Server," GitHub repository, commit ad33b3d9. [Online]. Available: https://github.com/usnistgov/ACVP-Server
[8] B. Westerbaan, C. D. Rubin, "Defending against future threats: Cloudflare goes post-quantum," Cloudflare Blog, Oct. 2022. [Online]. Available: https://blog.cloudflare.com/post-quantum-for-all/
[9] D. Stebila, M. Mosca, "Post-quantum Key Exchange for the Internet and the Open Quantum Safe Project," in Selected Areas in Cryptography (SAC 2016), LNCS 10532, Springer, 2017, pp. 14–37, doi: 10.1007/978-3-319-69453-5_2.
[10] H. Becker, V. Hwang, M. J. Kannwischer, B.-Y. Yang, S.-Y. Yang, "Neon NTT: Faster Dilithium, Kyber, and Saber on Cortex-A72 and Apple M1," IACR TCHES, vol. 2022, no. 1, pp. 221–244, 2021, doi: 10.46586/tches.v2022.i1.221-244.
[11] N. Rodriguez-Alvarez, "Performance and Storage Analysis of CRYSTALS Kyber as a Post Quantum Replacement for RSA and ECC," arXiv:2508.01694, 2025.
[12] C. Paquin, D. Stebila, G. Tamvada, "Benchmarking Post-quantum Cryptography in TLS," in PQCrypto 2020, LNCS 12100, Springer, 2020, pp. 72–91, doi: 10.1007/978-3-030-44223-1_5.
[13] D. Sikeridis, P. Kampanakis, M. Devetsikiotis, "Post-Quantum Authentication in TLS 1.3: A Performance Study," in Proc. NDSS, 2020, doi: 10.14722/ndss.2020.24203.
[14] K. Souvatzidaki, K. Limniotis, "Post-Quantum Key Exchange in TLS 1.3: Further Analysis on Performance of New Cryptographic Standards," Cryptography, vol. 9, no. 4, art. 73, 2025, doi: 10.3390/cryptography9040073.
[15] V. Dubetskyy, M.-D. Cano, "A Systems-Level Performance Study of Post-Quantum TLS with ML-KEM and ML-DSA in Modern OpenSSL," Information, vol. 17, no. 11, art. 1098, 2026, doi: 10.3390/info17111098.
[16] R. Rios, J. A. Montenegro, "Post-Quantum Cryptography: A Multi-layer Bottleneck Analysis," Int. J. Inf. Secur., vol. 25, no. 3, 2026, doi: 10.1007/s10207-026-01242-0.
[17] I. Pedone, S. Pirandola, "A Throughput-Oriented Analytical Model for Post-Quantum Security Protocols," arXiv:2609.26284, 2026.
[18] R. R. Lingala, K. G. Rao, P. Srujan, S. Manocha, V. Venkat, "Benchmarking Post-Quantum Key Encapsulation in S3-Compatible Object Storage under Client Concurrency," arXiv:2610.21457, 2026.
[19] E. Kurtaliqi, M. H. Hoti, B. Rexha, "Evaluating Post-Quantum Cryptographic Readiness on Classical Systems: An End-to-End ML-KEM Implementation in .NET 9 and Angular," manuscript V1.5, University of Prishtina.
[20] A. Georges, D. Buytaert, L. Eeckhout, "Statistically Rigorous Java Performance Evaluation," in Proc. OOPSLA, 2007, pp. 57–76, doi: 10.1145/1297027.1297033.
[21] T. Kalibera, R. Jones, "Rigorous Benchmarking in Reasonable Time," in Proc. ISMM, 2013, pp. 63–74, doi: 10.1145/2464157.2464160.
[22] E. Barrett, C. F. Bolz-Tereick, R. Killick, S. Mount, L. Tratt, "Virtual Machine Warmup Blows Hot and Cold," Proc. ACM Program. Lang., vol. 1, no. OOPSLA, art. 52, 2017, doi: 10.1145/3133876.
[23] T. Hoefler, R. Belli, "Scientific Benchmarking of Parallel Computing Systems: Twelve Ways to Tell the Masses when Reporting Performance Results," in Proc. SC15, 2015, art. 73, doi: 10.1145/2807591.2807644.
[24] A. Akinshin, Pro .NET Benchmarking. Berkeley, CA: Apress, 2019, doi: 10.1007/978-1-4842-4941-3.
[25] B. L. Welch, "The Generalization of 'Student's' Problem when Several Different Population Variances are Involved," Biometrika, vol. 34, no. 1–2, pp. 28–35, 1947, doi: 10.1093/biomet/34.1-2.28.
[26] H. B. Mann, D. R. Whitney, "On a Test of Whether one of Two Random Variables is Stochastically Larger than the Other," Ann. Math. Statist., vol. 18, no. 1, pp. 50–60, 1947, doi: 10.1214/aoms/1177730491.
[27] S. Holm, "A Simple Sequentially Rejective Multiple Test Procedure," Scand. J. Statist., vol. 6, no. 2, pp. 65–70, 1979. [Online]. Available: https://www.jstor.org/stable/4615733
[28] L. V. Hedges, "Distribution Theory for Glass's Estimator of Effect Size and Related Estimators," J. Educ. Statist., vol. 6, no. 2, pp. 107–128, 1981, doi: 10.3102/10769986006002107.
[29] N. Cliff, "Dominance Statistics: Ordinal Analyses to Answer Ordinal Questions," Psychol. Bull., vol. 114, no. 3, pp. 494–509, 1993, doi: 10.1037/0033-2909.114.3.494.
[30] W3C, "Server Timing," W3C Working Draft. [Online]. Available: https://www.w3.org/TR/server-timing/
[31] Grafana Labs, "Grafana k6 documentation." [Online]. Available: https://grafana.com/docs/k6/latest/
