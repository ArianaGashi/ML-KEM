using System.Text.Json;
using Org.BouncyCastle.Crypto.Kems;
using Org.BouncyCastle.Crypto.Parameters;
using Org.BouncyCastle.Security;
using Xunit;

namespace ML_KEM.Tests;

/// <summary>
/// FIPS 203 known-answer tests against NIST ACVP vectors (see Vectors/acvp-mlkem-fips203-subset.json for provenance).
/// They validate the Bouncy Castle ML-KEM implementation used by the application on every target runtime.
/// </summary>
public class MlKemKnownAnswerTests
{
    private static readonly JsonElement Vectors = JsonDocument.Parse(
        File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "Vectors", "acvp-mlkem-fips203-subset.json"))).RootElement;

    public static TheoryData<int> KeyGenCases() => Indexes("keyGen");
    public static TheoryData<int> EncapsulationCases() => Indexes("encapsulation");
    public static TheoryData<int> DecapsulationCases() => Indexes("decapsulation");

    [Theory, MemberData(nameof(KeyGenCases))]
    public void KeyGen_from_seed_matches_NIST(int index)
    {
        var v = Vectors.GetProperty("keyGen")[index];
        var p = Parameters(v);
        var seed = Hex(v, "d").Concat(Hex(v, "z")).ToArray(); // FIPS 203 seed (d || z)

        var sk = MLKemPrivateKeyParameters.FromSeed(p, seed);

        Assert.Equal(Hex(v, "ek"), sk.GetPublicKeyEncoded());
        Assert.Equal(Hex(v, "dk"), sk.GetEncoded());
    }

    [Theory, MemberData(nameof(EncapsulationCases))]
    public void Encapsulation_with_fixed_m_matches_NIST(int index)
    {
        var v = Vectors.GetProperty("encapsulation")[index];
        var p = Parameters(v);
        var pk = MLKemPublicKeyParameters.FromEncoding(p, Hex(v, "ek"));

        var enc = new MLKemEncapsulator(p);
        enc.Init(new ParametersWithRandom(pk, new FixedBytesRandom(Hex(v, "m"))));
        var c = new byte[enc.EncapsulationLength];
        var k = new byte[enc.SecretLength];
        enc.Encapsulate(c, 0, c.Length, k, 0, k.Length);

        Assert.Equal(Hex(v, "c"), c);
        Assert.Equal(Hex(v, "k"), k);
    }

    [Theory, MemberData(nameof(DecapsulationCases))]
    public void Decapsulation_matches_NIST_including_implicit_rejection(int index)
    {
        // Covers valid ciphertexts and modified ciphertexts; for the latter FIPS 203 requires implicit
        // rejection (a pseudo-random K derived from z), not an exception.
        var v = Vectors.GetProperty("decapsulation")[index];
        var level = Level(v);

        var k = new PostQuantumCryptoService().Decapsulate(Hex(v, "dk"), Hex(v, "c"), level);

        Assert.Equal(Hex(v, "k"), k);
    }

    [Fact]
    public void Vector_subset_covers_all_parameter_sets_and_both_decapsulation_outcomes()
    {
        string[] sets = ["ML-KEM-512", "ML-KEM-768", "ML-KEM-1024"];
        foreach (var group in new[] { "keyGen", "encapsulation", "decapsulation" })
            Assert.Equal(sets.Order(StringComparer.Ordinal), Vectors.GetProperty(group).EnumerateArray()
                .Select(v => v.GetProperty("parameterSet").GetString()!).Distinct().Order(StringComparer.Ordinal));

        var reasons = Vectors.GetProperty("decapsulation").EnumerateArray().Select(v => v.GetProperty("reason").GetString()).Distinct();
        Assert.Contains("valid decapsulation", reasons);
        Assert.Contains("modified ciphertext", reasons);
    }

    internal static TheoryData<int> Indexes(string group)
    {
        var data = new TheoryData<int>();
        for (var i = 0; i < Vectors.GetProperty(group).GetArrayLength(); i++) data.Add(i);
        return data;
    }

    internal static int Count(string group) => Vectors.GetProperty(group).GetArrayLength();

    internal static JsonElement Vector(string group, int index) => Vectors.GetProperty(group)[index];

    internal static byte[] Hex(JsonElement v, string name) => Convert.FromHexString(v.GetProperty(name).GetString()!);

    internal static Enums.MlKemLevel Level(JsonElement v) => v.GetProperty("parameterSet").GetString() switch
    {
        "ML-KEM-512" => Enums.MlKemLevel.MLKem512,
        "ML-KEM-768" => Enums.MlKemLevel.MLKem768,
        "ML-KEM-1024" => Enums.MlKemLevel.MLKem1024,
        var s => throw new InvalidDataException(s)
    };

    internal static MLKemParameters Parameters(JsonElement v) => Level(v) switch
    {
        Enums.MlKemLevel.MLKem512 => MLKemParameters.ml_kem_512,
        Enums.MlKemLevel.MLKem768 => MLKemParameters.ml_kem_768,
        _ => MLKemParameters.ml_kem_1024
    };

    /// <summary>Returns the given bytes for the next random request (supplies the ACVP message m to Encaps).</summary>
    private sealed class FixedBytesRandom(byte[] bytes) : SecureRandom
    {
        private int _offset;

        public override void NextBytes(byte[] buf) => NextBytes(buf, 0, buf.Length);

        public override void NextBytes(byte[] buf, int off, int len) => NextBytes(buf.AsSpan(off, len));

        public override void NextBytes(Span<byte> buffer)
        {
            if (_offset + buffer.Length > bytes.Length)
                throw new InvalidOperationException("Fixed randomness exhausted: unexpected extra random request.");
            bytes.AsSpan(_offset, buffer.Length).CopyTo(buffer);
            _offset += buffer.Length;
        }
    }
}
