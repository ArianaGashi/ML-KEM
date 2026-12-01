using System.Diagnostics;
using System.Globalization;

namespace ML_KEM.Benchmarking
{
    /// <summary>
    /// Samples process and runtime metrics once per second into a CSV file while the API runs.
    /// Uses only built-in runtime APIs so the method is identical on .NET 9, 10 and 11.
    /// Enabled with environment variable MLKEM_METRICS_CSV=&lt;path&gt;; otherwise not registered.
    /// </summary>
    public sealed class RuntimeMetricsSampler(string path) : BackgroundService
    {
        public const string EnvVar = "MLKEM_METRICS_CSV";

        private const string Header =
            "utc,elapsed_s,cpu_pct_one_core,cpu_pct_all_cores,working_set_mb,private_mb,gc_heap_mb,gc_committed_mb," +
            "gen0,gen1,gen2,allocated_mb_total,gc_pause_ms_total,threadpool_threads,threadpool_pending,threadpool_completed,lock_contentions";

        protected override async Task ExecuteAsync(CancellationToken stoppingToken)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(path))!);
            await using var writer = new StreamWriter(path, append: false) { AutoFlush = true };
            await writer.WriteLineAsync(Header);

            using var process = Process.GetCurrentProcess();
            var started = Stopwatch.GetTimestamp();
            var lastWall = started;
            var lastCpu = process.TotalProcessorTime;
            using var timer = new PeriodicTimer(TimeSpan.FromSeconds(1));

            try
            {
                while (await timer.WaitForNextTickAsync(stoppingToken))
                {
                    process.Refresh();
                    var now = Stopwatch.GetTimestamp();
                    var cpu = process.TotalProcessorTime;
                    var wallMs = Stopwatch.GetElapsedTime(lastWall, now).TotalMilliseconds;
                    var cpuOneCore = wallMs > 0 ? (cpu - lastCpu).TotalMilliseconds / wallMs * 100.0 : 0;
                    lastWall = now;
                    lastCpu = cpu;

                    var gc = GC.GetGCMemoryInfo();
                    const double mb = 1024.0 * 1024.0;
                    await writer.WriteLineAsync(string.Join(',',
                        DateTime.UtcNow.ToString("O", CultureInfo.InvariantCulture),
                        F(Stopwatch.GetElapsedTime(started, now).TotalSeconds),
                        F(cpuOneCore),
                        F(cpuOneCore / Environment.ProcessorCount),
                        F(process.WorkingSet64 / mb),
                        F(process.PrivateMemorySize64 / mb),
                        F(gc.HeapSizeBytes / mb),
                        F(gc.TotalCommittedBytes / mb),
                        GC.CollectionCount(0).ToString(CultureInfo.InvariantCulture),
                        GC.CollectionCount(1).ToString(CultureInfo.InvariantCulture),
                        GC.CollectionCount(2).ToString(CultureInfo.InvariantCulture),
                        F(GC.GetTotalAllocatedBytes() / mb),
                        F(GC.GetTotalPauseDuration().TotalMilliseconds),
                        ThreadPool.ThreadCount.ToString(CultureInfo.InvariantCulture),
                        ThreadPool.PendingWorkItemCount.ToString(CultureInfo.InvariantCulture),
                        ThreadPool.CompletedWorkItemCount.ToString(CultureInfo.InvariantCulture),
                        Monitor.LockContentionCount.ToString(CultureInfo.InvariantCulture)));
                }
            }
            catch (OperationCanceledException)
            {
                // normal shutdown
            }
        }

        private static string F(double v) => v.ToString("F3", CultureInfo.InvariantCulture);
    }
}
