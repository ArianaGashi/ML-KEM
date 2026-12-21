# Diagnostic: idle gaps without a server (2026-12-21, 10:00-10:05)

Question: is the browser-pace slowdown of .NET 10/11 (see `../paced-k6`, `../paced-k6-variants`) caused by the
runtime itself (code or thread-pool wake-up) or by the server path?

Method: `Program.cs` performs ML-KEM-768 encapsulation exactly as the service does (Bouncy Castle 2.6.2), 3,000
operations per block, back to back (pace 0) or with `usleep(600)` before each operation (pace 0.6 ms), blocks
alternating 0 / 0.6 / 0 / 0.6, after 3 warm-up rounds. Mode `same`: the measuring thread sleeps and computes.
Mode `pool`: the main thread sleeps, queues the operation to the thread pool and waits without spinning
(`handoff` = queue to completion). Server GC, default settings. 3 processes per runtime, order rotated, 10 s idle
between processes, display asleep (`pmset displaysleepnow`), AC power, Mac idle. Raw output: `results.txt`.

Result (median of 6 block medians, us):

| mode | pace | net9 | net10 | net11 |
|---|---|---|---|---|
| same | 0 | 32.1 | 32.2 | 30.3 |
| same | 0.6 ms | 82.5 | 43.1 | 44.5 |
| pool (encapsulation) | 0 | 35.7 | 34.0 | 32.0 |
| pool (encapsulation) | 0.6 ms | 63.5 | 41.2 | 41.1 |
| pool (handoff to done) | 0 | 39.0 | 41.2 | 40.9 |
| pool (handoff to done) | 0.6 ms | 91.0 | 58.6 | 61.2 |

Conclusion: idle gaps slow pure computation on every runtime even without any server or network (power
management), confirming `../paced-k6`. Without a server, however, .NET 10 and 11 are *less* affected than .NET 9,
and their thread-pool wake-up is not slower. The extra browser-pace cost of .NET 10/11 in the server is therefore
not explained by the ML-KEM code or the thread pool alone; it arises in the server path (ASP.NET Core, Kestrel,
sockets, TLS) or its interaction with power management, which was not isolated. Block-to-block variance at pace
0.6 ms is large (e.g. net10 same 33-64 us).
