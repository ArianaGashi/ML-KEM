using System.Runtime;
Console.WriteLine($"{System.Runtime.InteropServices.RuntimeInformation.FrameworkDescription} server={GCSettings.IsServerGC}");
foreach (var kv in GC.GetConfigurationVariables().OrderBy(k => k.Key)) Console.WriteLine($"  {kv.Key}={kv.Value}");
// allocate like the benchmark (~small arrays) and count gen0
var sw = System.Diagnostics.Stopwatch.StartNew(); int g0 = GC.CollectionCount(0); long sink = 0;
for (int i = 0; i < 2_000_000; i++) { var a = new byte[1600]; sink += a.Length; }
Console.WriteLine($"  alloc 3.2GB: gen0={GC.CollectionCount(0)-g0} gen1={GC.CollectionCount(1)} gen2={GC.CollectionCount(2)} ms={sw.ElapsedMilliseconds}");
