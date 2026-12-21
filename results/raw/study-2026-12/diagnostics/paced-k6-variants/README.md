# Diagnostic: browser-pace slowdown with runtime settings switched off (2026-12-21)

Question: at a request rate with ~0.6 ms idle gaps (browser pace), .NET 10/11 were markedly slower than .NET 9
(`../paced-k6`, 2026-12-06). Does DATAS, thread-pool spinning or the socket-completion hand-off explain it?

Method: same procedure as `../paced-k6` (fresh server, ML-KEM-768, pre-warm, then 3,000 requests at pace 0 / 0.6 / 0 / 0.6 ms),
for each runtime with: default; `DOTNET_GCDynamicAdaptationMode=0`; `DOTNET_ThreadPool_UnfairSemaphoreSpinLimit=0`;
`DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1`. Two repetitions, order rotated (`all.sh`), 10 s idle between servers,
Mac idle, AC power. Raw output: `results.txt`.

Result (median server total at pace 0.6 ms, median of 4 values, us):

| variant | net9 | net10 | net11 |
|---|---|---|---|
| default | 58.2 | 68.8 | 65.0 |
| DATAS off | 68.0 | 76.6 | 65.4 |
| spin off | 61.5 | 66.2 | 63.0 |
| inline sockets | 60.0 | 80.3 | 69.8 |

Conclusion: inconclusive. The default case did not reproduce the size of the 2026-12-06 effect (then 112-114 / 152-176 /
154-169 us), so the platform state differed between the days in a way we did not identify. The remaining gap (+12-18%)
is not removed by any of the three settings; DATAS and inline socket completions are unlikely causes.
