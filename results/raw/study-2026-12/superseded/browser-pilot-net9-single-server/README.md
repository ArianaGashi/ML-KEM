# Browser pilot, 2026-12-06 18:41–19:01 (kept, not part of the runtime comparison)

All 15 "Run" clicks (45 level files) were served by ONE .NET 9.0.23 API process started at 18:41:50.
The runtime label in the Benchmark form was changed to net10.0/net11.0 for some clicks, but the server was never
restarted, so every file measures .NET 9; the run number stayed 1 for all. Files keep their original download names
(Chrome added " (n)"); manifest.csv lists them in download order. server-net9.0/ holds the API log and runtime metrics.

Observations (descriptive pilot, .NET 9 only, one server process): mean client latency 0.59-0.68 ms; encapsulation share
3.8-4.1 % (512), 5.7-5.9 % (768), 7.5-8.1 % (1024); 0 non-200 responses; Chrome performance.now() resolution 0.1 ms
(all per-file medians are exactly 0.600 ms). Superseded by the browser runs with one server process per session.
