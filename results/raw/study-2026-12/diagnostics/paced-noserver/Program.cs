// No-network paced probe: ML-KEM-768 encapsulation exactly as the service does it, back to back vs. with 0.6 ms idle gaps.
// Mode "same": the measuring thread sleeps and encapsulates itself (pure CPU/power-state effect, no runtime scheduling).
// Mode "pool": the main thread sleeps, then hands the work to the thread pool and waits without spinning
//              (like a server request waking an idle worker). Reports encapsulation time and hand-off-to-done time.
using System.Diagnostics;
using System.Runtime.InteropServices;
using Org.BouncyCastle.Crypto.Generators;
using Org.BouncyCastle.Crypto.Kems;
using Org.BouncyCastle.Crypto.Parameters;
using Org.BouncyCastle.Security;

static partial class P
{
    [DllImport("libc")] static extern int usleep(uint usec);
    static readonly MLKemParameters Prm = MLKemParameters.ml_kem_768;
    static byte[] Pk = [];
    static long Encaps()
    {
        long t0 = Stopwatch.GetTimestamp();
        var pub = MLKemPublicKeyParameters.FromEncoding(Prm, Pk);
        var enc = new MLKemEncapsulator(Prm); enc.Init(pub);
        var ct = new byte[enc.EncapsulationLength]; var ss = new byte[enc.SecretLength];
        enc.Encapsulate(ct, 0, ct.Length, ss, 0, ss.Length);
        return Stopwatch.GetTimestamp() - t0;
    }
    static double Us(long ticks) => ticks * 1e6 / Stopwatch.Frequency;
    static double Med(List<double> x) { x.Sort(); return x[x.Count / 2]; }

    static void Block(string mode, uint paceUs, int n, bool print)
    {
        var kem = new List<double>(n); var e2e = new List<double>(n);
        var done = new ManualResetEventSlim(false, 0); long k = 0;
        for (int i = 0; i < n; i++)
        {
            if (paceUs > 0) usleep(paceUs);
            if (mode == "same") { kem.Add(Us(Encaps())); continue; }
            done.Reset(); long t0 = Stopwatch.GetTimestamp();
            ThreadPool.UnsafeQueueUserWorkItem(_ => { k = Encaps(); done.Set(); }, null);
            done.Wait(); e2e.Add(Us(Stopwatch.GetTimestamp() - t0)); kem.Add(Us(k));
        }
        if (print) Console.WriteLine($"{System.Runtime.InteropServices.RuntimeInformation.FrameworkDescription,-12} mode={mode,-4} pace={paceUs / 1000.0:0.0}ms kem med={Med(kem),6:0.0}us" +
            (mode == "pool" ? $" handoff-to-done med={Med(e2e),6:0.0}us" : ""));
    }

    static void Main(string[] a)
    {
        var g = new MLKemKeyPairGenerator(); g.Init(new MLKemKeyGenerationParameters(new SecureRandom(), Prm));
        Pk = ((MLKemPublicKeyParameters)g.GenerateKeyPair().Public).GetEncoded();
        for (int r = 0; r < 3; r++) { Block("same", 0, 5000, false); Block("pool", 0, 5000, false); Thread.Sleep(1000); } // warm-up incl. tiering
        Thread.Sleep(3000);
        foreach (var mode in new[] { "same", "pool" })
            foreach (var pace in new uint[] { 0, 600, 0, 600 })
                Block(mode, pace, 3000, true);
    }
}
