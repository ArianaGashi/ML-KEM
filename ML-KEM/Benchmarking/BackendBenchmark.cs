using ML_KEM.Enums;
using ML_KEM.Interfaces;
using ML_KEM.Model;
using Org.BouncyCastle.Crypto.Parameters;
using System.Diagnostics;
using System.Globalization;
using System.IO.Compression;
using System.Reflection;
using System.Runtime;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

namespace ML_KEM.Benchmarking
{
    /// <summary>
    /// Backend micro-benchmark, an extension of the original study's Stopwatch methodology.
    /// One invocation = one independent experimental run (fresh process, fresh JIT/GC state).
    ///
    ///   dotnet ML-KEM.dll benchmark --run 1 --out results/raw/backend [--warmup 1000] [--iterations 10000]
    ///                               [--settle-ms 1000] [--levels 512,768,1024] [--ops keygen,encaps,decaps,encrypt,decrypt,dkcheck]
    ///
    /// Operations:
    ///   keygen  ML-KEM.KeyGen, returning encoded keys            (service.GenerateKeyPair)
    ///   encaps  ML-KEM.Encaps from encoded ek                    (service.Encapsulate)
    ///   decaps  FIPS 203 §7.3 input checks + ML-KEM.Decaps from encoded dk + ciphertext (service.Decapsulate)
    ///   encrypt full service call measured in the original study (base64 + Encaps + AES-GCM)
    ///   decrypt full service call measured in the original study (base64 + checks + Decaps + AES-GCM)
    ///   dkcheck FIPS 203 §7.3 input checks alone (length checks + SHA3-256 hash check), added in this extension
    /// The (level, operation) block order is shuffled per run (seed = run number) and recorded.
    /// All blocks are warmed up first, followed by a settle pause, before any block is measured.
    /// </summary>
    public static class BackendBenchmark
    {
        private static readonly string[] AllOps = ["keygen", "encaps", "decaps", "encrypt", "decrypt", "dkcheck"];
        private const string Plaintext = "Post-quantum readiness benchmark message (ML-KEM + AES-GCM).";
        private static long _sink;

        public static int Run(string[] args)
        {
            var opt = Options.Parse(args);
            IPostQuantumCryptoService svc = new PostQuantumCryptoService();
            var runtime = $"net{Environment.Version.Major}.{Environment.Version.Minor}";

            var blocks = opt.Levels.SelectMany(l => opt.Ops.Select(o => (level: l, op: o))).ToArray();
            new Random(opt.Run).Shuffle(blocks);

            Directory.CreateDirectory(opt.OutDir);
            var stem = $"backend_{runtime}_run{opt.Run}";
            var rawPath = Path.Combine(opt.OutDir, stem + ".csv.gz");
            var results = new List<object>();

            Console.WriteLine($"[{runtime}] run {opt.Run}: {blocks.Length} blocks x ({opt.Warmup} warm-up + {opt.Iterations} measured)");

            // Phase 1 - warm-up: every block runs its warm-up iterations before any measurement, then a short
            // settle pause lets background tiered JIT compilation finish (tier-up is timer-based, so warming
            // a block immediately before measuring it is not sufficient for the first blocks of a run).
            var actions = blocks.Select(b => Prepare(svc, b.level, b.op)).ToArray();
            foreach (var action in actions)
                for (var i = 0; i < opt.Warmup; i++) action();
            Thread.Sleep(opt.SettleMs);

            // Phase 2 - measurement, in the shuffled block order.
            using (var raw = new StreamWriter(new GZipStream(File.Create(rawPath), CompressionLevel.SmallestSize), new UTF8Encoding(false)))
            {
                raw.WriteLine("runtime,run,level,operation,iteration,elapsed_ns");
                for (var b = 0; b < blocks.Length; b++)
                {
                    var (level, op) = blocks[b];
                    var action = actions[b];

                    var ticks = new long[opt.Iterations];
                    GC.Collect(); GC.WaitForPendingFinalizers(); GC.Collect();
                    var g0 = GC.CollectionCount(0); var g1 = GC.CollectionCount(1); var g2 = GC.CollectionCount(2);
                    var pause0 = GC.GetTotalPauseDuration();
                    var alloc0 = GC.GetAllocatedBytesForCurrentThread();
                    var wall0 = Stopwatch.GetTimestamp();

                    for (var i = 0; i < ticks.Length; i++)
                    {
                        var t0 = Stopwatch.GetTimestamp();
                        action();
                        ticks[i] = Stopwatch.GetTimestamp() - t0;
                    }

                    var wall = Stopwatch.GetElapsedTime(wall0);
                    var allocPerOp = (GC.GetAllocatedBytesForCurrentThread() - alloc0) / (double)ticks.Length;
                    var gc = new
                    {
                        gen0 = GC.CollectionCount(0) - g0,
                        gen1 = GC.CollectionCount(1) - g1,
                        gen2 = GC.CollectionCount(2) - g2,
                        pauseMs = (GC.GetTotalPauseDuration() - pause0).TotalMilliseconds
                    };

                    var ns = new double[ticks.Length];
                    for (var i = 0; i < ticks.Length; i++)
                    {
                        ns[i] = ticks[i] * 1e9 / Stopwatch.Frequency;
                        raw.Write(runtime); raw.Write(','); raw.Write(opt.Run); raw.Write(',');
                        raw.Write($"ML-KEM-{(int)level}"); raw.Write(','); raw.Write(op); raw.Write(',');
                        raw.Write(i + 1); raw.Write(','); raw.WriteLine(ns[i].ToString("F1", CultureInfo.InvariantCulture));
                    }

                    var s = Summary.Of(ns);
                    results.Add(new
                    {
                        level = $"ML-KEM-{(int)level}",
                        operation = op,
                        n = ns.Length,
                        meanMs = s.Mean / 1e6, medianMs = s.Median / 1e6, sdMs = s.Sd / 1e6,
                        minMs = s.Min / 1e6, maxMs = s.Max / 1e6, p95Ms = s.P95 / 1e6, p99Ms = s.P99 / 1e6,
                        throughputOpsPerSec = ns.Length / wall.TotalSeconds,
                        allocatedBytesPerOp = allocPerOp,
                        gc
                    });
                    Console.WriteLine(string.Create(CultureInfo.InvariantCulture,
                        $"  ML-KEM-{(int)level,-4} {op,-8} mean {s.Mean / 1e6:F4} ms  median {s.Median / 1e6:F4} ms  p99 {s.P99 / 1e6:F4} ms  alloc {allocPerOp:F0} B/op"));
                }
            }

            var summary = new
            {
                schema = "mlkem-backend-benchmark/1",
                run = opt.Run,
                warmupIterationsPerBlock = opt.Warmup,
                settleMs = opt.SettleMs,
                measuredIterations = opt.Iterations,
                blockOrder = blocks.Select(b => $"ML-KEM-{(int)b.level}:{b.op}").ToArray(),
                rawFile = Path.GetFileName(rawPath),
                environment = EnvironmentInfo(),
                results,
                checksum = _sink
            };
            File.WriteAllText(Path.Combine(opt.OutDir, stem + ".json"),
                JsonSerializer.Serialize(summary, new JsonSerializerOptions { WriteIndented = true }));
            Console.WriteLine($"  wrote {rawPath}");
            return 0;
        }

        private static Action Prepare(IPostQuantumCryptoService svc, MlKemLevel level, string op)
        {
            var (pk, sk) = svc.GenerateKeyPair(level);
            var (ct, ss) = svc.Encapsulate(pk, level);
            if (!svc.Decapsulate(sk, ct, level).AsSpan().SequenceEqual(ss))
                throw new InvalidOperationException($"Self-check failed for {level}: decapsulated secret differs.");

            var encReq = new EncryptRequestModel
            {
                ReceiverPublicKeyBase64 = Convert.ToBase64String(pk),
                PlaintextBase64 = Convert.ToBase64String(Encoding.UTF8.GetBytes(Plaintext))
            };
            var enc = svc.Encrypt(encReq, level);
            var decReq = new DecryptRequestModel
            {
                ReceiverPrivateKeyBase64 = Convert.ToBase64String(sk),
                KemCiphertextBase64 = enc.KemCiphertextBase64,
                NonceBase64 = enc.NonceBase64,
                CiphertextBase64 = enc.CiphertextBase64,
                TagBase64 = enc.TagBase64,
                Level = level
            };
            if (svc.Decrypt(decReq, level) != Plaintext)
                throw new InvalidOperationException($"Self-check failed for {level}: decrypt mismatch.");

            return op switch
            {
                "keygen" => () => _sink += svc.GenerateKeyPair(level).publicKey[0],
                "encaps" => () => _sink += svc.Encapsulate(pk, level).ciphertext[0],
                "decaps" => () => _sink += svc.Decapsulate(sk, ct, level)[0],
                "encrypt" => () => _sink += svc.Encrypt(encReq, level).PlaintextLength,
                "decrypt" => () => _sink += svc.Decrypt(decReq, level).Length,
                "dkcheck" => () => { svc.ValidateDecapsulationInput(sk, ct, level); _sink++; },
                _ => throw new ArgumentException($"Unknown operation '{op}'")
            };
        }

        private static object EnvironmentInfo() => new
        {
            framework = RuntimeInformation.FrameworkDescription,
            runtimeVersion = Environment.Version.ToString(),
            os = RuntimeInformation.OSDescription,
            osArchitecture = RuntimeInformation.OSArchitecture.ToString(),
            processArchitecture = RuntimeInformation.ProcessArchitecture.ToString(),
            runtimeIdentifier = RuntimeInformation.RuntimeIdentifier,
            processorCount = Environment.ProcessorCount,
            serverGc = GCSettings.IsServerGC,
            gcLatencyMode = GCSettings.LatencyMode.ToString(),
            concurrentGc = AppContext.GetData("System.GC.Concurrent")?.ToString(),
            tieredCompilation = AppContext.GetData("System.Runtime.TieredCompilation")?.ToString() ?? "default",
            tieredPgo = AppContext.GetData("System.Runtime.TieredPGO")?.ToString() ?? "default",
            stopwatchFrequency = Stopwatch.Frequency,
            stopwatchHighResolution = Stopwatch.IsHighResolution,
            bouncyCastleVersion = typeof(MLKemParameters).Assembly
                .GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion,
            dotnetEnvironment = Environment.GetEnvironmentVariables().Keys.Cast<string>()
                .Where(k => k.StartsWith("DOTNET_", StringComparison.Ordinal))
                .ToDictionary(k => k, k => Environment.GetEnvironmentVariable(k)),
            utcStart = DateTime.UtcNow.ToString("O", CultureInfo.InvariantCulture)
        };

        private sealed record Options(int Run, int Warmup, int SettleMs, int Iterations, string OutDir, MlKemLevel[] Levels, string[] Ops)
        {
            public static Options Parse(string[] args)
            {
                string Get(string name, string fallback)
                {
                    var i = Array.IndexOf(args, name);
                    return i >= 0 && i + 1 < args.Length ? args[i + 1] : fallback;
                }

                var levels = Get("--levels", "512,768,1024").Split(',', StringSplitOptions.RemoveEmptyEntries)
                    .Select(x => Enum.Parse<MlKemLevel>("MLKem" + x.Trim())).ToArray();
                var ops = Get("--ops", string.Join(',', AllOps)).Split(',', StringSplitOptions.RemoveEmptyEntries)
                    .Select(x => x.Trim().ToLowerInvariant()).ToArray();
                var unknown = ops.Except(AllOps).ToArray();
                if (unknown.Length > 0) throw new ArgumentException($"Unknown --ops: {string.Join(',', unknown)}");

                return new Options(
                    int.Parse(Get("--run", "1"), CultureInfo.InvariantCulture),
                    int.Parse(Get("--warmup", "1000"), CultureInfo.InvariantCulture),
                    int.Parse(Get("--settle-ms", "1000"), CultureInfo.InvariantCulture),
                    int.Parse(Get("--iterations", "10000"), CultureInfo.InvariantCulture),
                    Get("--out", Path.Combine("results", "raw", "backend")),
                    levels, ops);
            }
        }
    }

    /// <summary>Descriptive statistics on one sample (values in any unit).</summary>
    public readonly record struct Summary(double Mean, double Median, double Sd, double Min, double Max, double P95, double P99)
    {
        public static Summary Of(double[] values)
        {
            var sorted = (double[])values.Clone();
            Array.Sort(sorted);
            var mean = sorted.Average();
            var sd = sorted.Length > 1 ? Math.Sqrt(sorted.Sum(v => (v - mean) * (v - mean)) / (sorted.Length - 1)) : 0;
            return new Summary(mean, Percentile(sorted, 50), sd, sorted[0], sorted[^1], Percentile(sorted, 95), Percentile(sorted, 99));
        }

        /// <summary>Linear interpolation between closest ranks (same definition as numpy's default).</summary>
        public static double Percentile(double[] sorted, double p)
        {
            if (sorted.Length == 1) return sorted[0];
            var rank = p / 100.0 * (sorted.Length - 1);
            var lo = (int)Math.Floor(rank);
            var hi = (int)Math.Ceiling(rank);
            return sorted[lo] + (sorted[hi] - sorted[lo]) * (rank - lo);
        }
    }
}
