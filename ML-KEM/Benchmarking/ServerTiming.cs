using System.Diagnostics;
using System.Globalization;

namespace ML_KEM.Benchmarking
{
    /// <summary>
    /// Optional W3C Server-Timing instrumentation used to decompose end-to-end latency:
    ///   total = server-side pipeline time (middleware start -> response start)
    ///   svc   = PostQuantumCryptoService.Encrypt (base64 decode + ML-KEM encapsulation + AES-GCM)
    ///   kem   = ML-KEM encapsulation only
    /// Disabled by default; enabled with environment variable MLKEM_SERVER_TIMING=1.
    /// Response bodies are never changed.
    /// </summary>
    public static class ServerTiming
    {
        private const string KemKey = "mlkem.kem";
        private const string SvcKey = "mlkem.svc";

        public static bool Enabled { get; } =
            Environment.GetEnvironmentVariable("MLKEM_SERVER_TIMING") == "1";

        public static void Record(HttpContext context, TimeSpan encapsulation, TimeSpan service)
        {
            if (!Enabled) return;
            context.Items[KemKey] = encapsulation;
            context.Items[SvcKey] = service;
        }

        public static IApplicationBuilder UseServerTiming(this IApplicationBuilder app)
        {
            if (!Enabled) return app;

            return app.Use(async (context, next) =>
            {
                var start = Stopwatch.GetTimestamp();
                context.Response.OnStarting(() =>
                {
                    var parts = new List<string>(3) { Metric("total", Stopwatch.GetElapsedTime(start)) };
                    if (context.Items.TryGetValue(SvcKey, out var svc)) parts.Add(Metric("svc", (TimeSpan)svc!));
                    if (context.Items.TryGetValue(KemKey, out var kem)) parts.Add(Metric("kem", (TimeSpan)kem!));
                    context.Response.Headers["Server-Timing"] = string.Join(", ", parts);
                    return Task.CompletedTask;
                });
                await next();
            });
        }

        private static string Metric(string name, TimeSpan value) =>
            string.Create(CultureInfo.InvariantCulture, $"{name};dur={value.TotalMilliseconds:F4}");
    }
}
