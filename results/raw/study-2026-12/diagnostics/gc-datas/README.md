# Diagnostic: why .NET 11 collects gen0 so often (2026-12-21)

Question: in the main backend campaign .NET 11 ran 37-67x more gen0 collections than .NET 9/10 with the same
allocation volume. Is DATAS (Dynamic Adaptation To Application Sizes, on by default for server GC since .NET 9)
responsible?

Method: the unchanged backend benchmark (`ML-KEM.dll benchmark --warmup 1000 --iterations 10000`, all 18 blocks,
same build as the study) run once per runtime with `DOTNET_GCDynamicAdaptationMode=1` (default) and `=0` (DATAS off);
.NET 11 repeated twice more for each setting. Mac on AC power, but in use at the time: timing values are not comparable
with the main campaign, GC counts are. `gc-configuration.txt` lists `GC.GetConfigurationVariables()` of each runtime
(server GC), produced by `probe/`.

Result (sum over the 18 blocks of one run; p99/med = median over blocks of P99/median):

| run | gen0 | GC pause | p99/med | alloc/op (median) |
|---|---|---|---|---|
| net9 DATAS on | 42 | 19.5 ms | 2.37 | 29,608 B |
| net9 DATAS off | 42 | 17.2 ms | 1.28 | 29,704 B |
| net10 DATAS on | 43 | 15.3 ms | 1.34 | 29,652 B |
| net10 DATAS off | 43 | 17.7 ms | 1.30 | 29,748 B |
| net11 DATAS on (3 runs) | 1974 / 1326 / 1972 | 134.4 / 132.1 / 130.0 ms | 3.36 / 2.08 / 3.57 | 29,476-29,668 B |
| net11 DATAS off (3 runs) | 42 / 42 / 42 | 17.7 / 18.1 / 18.4 ms | 1.31 / 1.30 / 1.30 | 29,460-29,556 B |

Conclusion: switching DATAS off returns .NET 11 to the .NET 9/10 collection count, pause time and tail ratio; DATAS
on/off makes no difference for .NET 9/10. The frequent collections are therefore caused by DATAS as configured in
.NET 11, whose configuration exposes new DATAS tuning values (GCDTargetTCP=2, GCDGen0GrowthPercent=100,
GCDGen0GrowthMinFactor=100, GCDGen0GrowthMaxFactor=10000) that .NET 9/10 report as 0. Which of the internal changes
shrinks the gen0 budget was not isolated. The single net9 DATAS-on tail ratio of 2.37 coincided with interactive use
of the machine; its GC count is unchanged.
