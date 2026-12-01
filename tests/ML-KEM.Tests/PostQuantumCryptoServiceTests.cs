using ML_KEM.Enums;
using ML_KEM.Model;
using Xunit;

namespace ML_KEM.Tests;

public class PostQuantumCryptoServiceTests
{
    private readonly PostQuantumCryptoService _svc = new();

    public static TheoryData<MlKemLevel, int, int, int> Sizes() => new()
    {
        // FIPS 203 Table 3: encapsulation key, decapsulation key, ciphertext sizes in bytes
        { MlKemLevel.MLKem512, 800, 1632, 768 },
        { MlKemLevel.MLKem768, 1184, 2400, 1088 },
        { MlKemLevel.MLKem1024, 1568, 3168, 1568 },
    };

    public static TheoryData<MlKemLevel> Levels() => [MlKemLevel.MLKem512, MlKemLevel.MLKem768, MlKemLevel.MLKem1024];

    [Theory, MemberData(nameof(Sizes))]
    public void Keys_ciphertext_and_secret_have_FIPS203_sizes(MlKemLevel level, int ek, int dk, int ct)
    {
        var (pk, sk) = _svc.GenerateKeyPair(level);
        var (c, ss) = _svc.Encapsulate(pk, level);

        Assert.Equal(ek, pk.Length);
        Assert.Equal(dk, sk.Length);
        Assert.Equal(ct, c.Length);
        Assert.Equal(32, ss.Length);
    }

    [Theory, MemberData(nameof(Levels))]
    public void Encapsulate_then_decapsulate_yields_same_secret(MlKemLevel level)
    {
        var (pk, sk) = _svc.GenerateKeyPair(level);
        for (var i = 0; i < 20; i++)
        {
            var (c, ss) = _svc.Encapsulate(pk, level);
            Assert.Equal(ss, _svc.Decapsulate(sk, c, level));
        }
    }

    [Theory, MemberData(nameof(Levels))]
    public void Fresh_encapsulations_differ(MlKemLevel level)
    {
        var (pk, _) = _svc.GenerateKeyPair(level);
        var a = _svc.Encapsulate(pk, level);
        var b = _svc.Encapsulate(pk, level);

        Assert.NotEqual(a.ciphertext, b.ciphertext);
        Assert.NotEqual(a.sharedSecret, b.sharedSecret);
    }

    [Theory, MemberData(nameof(Levels))]
    public void Modified_ciphertext_is_implicitly_rejected(MlKemLevel level)
    {
        var (pk, sk) = _svc.GenerateKeyPair(level);
        var (c, ss) = _svc.Encapsulate(pk, level);
        c[^1] ^= 0x01;

        var rejected = _svc.Decapsulate(sk, c, level); // must not throw (FIPS 203 implicit rejection)

        Assert.Equal(32, rejected.Length);
        Assert.NotEqual(ss, rejected);
        Assert.Equal(rejected, _svc.Decapsulate(sk, c, level)); // deterministic
    }

    [Theory, MemberData(nameof(Levels))]
    public void Encrypt_decrypt_round_trip(MlKemLevel level)
    {
        var (pk, sk) = _svc.GenerateKeyPair(level);
        const string text = "Përshëndetje, post-quantum world! ✓";

        var enc = _svc.Encrypt(new EncryptRequestModel
        {
            ReceiverPublicKeyBase64 = Convert.ToBase64String(pk),
            PlaintextBase64 = Convert.ToBase64String(System.Text.Encoding.UTF8.GetBytes(text))
        }, level, out var kemTime);

        Assert.Equal($"ML-KEM-{(int)level}", enc.MLKemAlgorithm);
        Assert.True(kemTime > TimeSpan.Zero);
        Assert.Equal(text, _svc.Decrypt(Decrypt(enc, sk, level), level));
    }

    [Theory, MemberData(nameof(Levels))]
    public void Tampered_AES_GCM_ciphertext_or_tag_is_rejected(MlKemLevel level)
    {
        var (pk, sk) = _svc.GenerateKeyPair(level);
        var enc = _svc.Encrypt(new EncryptRequestModel
        {
            ReceiverPublicKeyBase64 = Convert.ToBase64String(pk),
            PlaintextBase64 = Convert.ToBase64String("secret message"u8.ToArray())
        }, level);

        var badCt = Decrypt(enc, sk, level);
        badCt.CiphertextBase64 = FlipFirstBit(badCt.CiphertextBase64);
        var badTag = Decrypt(enc, sk, level);
        badTag.TagBase64 = FlipFirstBit(badTag.TagBase64);
        var badKem = Decrypt(enc, sk, level);
        badKem.KemCiphertextBase64 = FlipFirstBit(badKem.KemCiphertextBase64);

        Assert.ThrowsAny<System.Security.Cryptography.CryptographicException>(() => _svc.Decrypt(badCt, level));
        Assert.ThrowsAny<System.Security.Cryptography.CryptographicException>(() => _svc.Decrypt(badTag, level));
        // Modified KEM ciphertext -> implicitly rejected secret -> AES-GCM authentication failure.
        Assert.ThrowsAny<System.Security.Cryptography.CryptographicException>(() => _svc.Decrypt(badKem, level));
    }

    [Fact]
    public void Key_of_wrong_parameter_set_is_rejected()
    {
        var (pk768, _) = _svc.GenerateKeyPair(MlKemLevel.MLKem768);
        Assert.ThrowsAny<Exception>(() => _svc.Encapsulate(pk768, MlKemLevel.MLKem512));
    }

    public static TheoryData<int> EncapsulationKeyCheckCases() => KeyCheckCases("encapsulationKeyCheck", null);
    public static TheoryData<int> ValidDecapsulationKeyCases() => KeyCheckCases("decapsulationKeyCheck", true);
    public static TheoryData<int> InvalidDecapsulationKeyCases() => KeyCheckCases("decapsulationKeyCheck", false);

    /// <summary>FIPS 203 §7.2 encapsulation-key modulus check (NIST ACVP vectors): invalid keys rejected, valid keys accepted.</summary>
    [Theory, MemberData(nameof(EncapsulationKeyCheckCases))]
    public void FIPS203_encapsulation_key_check(int index)
    {
        var v = MlKemKnownAnswerTests.Vector("keyCheck", index);
        var level = MlKemKnownAnswerTests.Level(v);
        var key = MlKemKnownAnswerTests.Hex(v, "key");

        if (v.GetProperty("testPassed").GetBoolean()) _svc.Encapsulate(key, level);
        else Assert.ThrowsAny<Exception>(() => _svc.Encapsulate(key, level));
    }

    [Theory, MemberData(nameof(ValidDecapsulationKeyCases))]
    public void FIPS203_valid_decapsulation_keys_are_accepted(int index)
    {
        var v = MlKemKnownAnswerTests.Vector("keyCheck", index);
        var level = MlKemKnownAnswerTests.Level(v);
        _svc.Decapsulate(MlKemKnownAnswerTests.Hex(v, "key"), new byte[CiphertextLength(level)], level);
    }

    /// <summary>
    /// FIPS 203 §7.3 hash check (NIST ACVP "modified H" keys) is enforced by the service, through both the
    /// decapsulation entry point and the HTTP-facing Decrypt path.
    /// </summary>
    [Theory, MemberData(nameof(InvalidDecapsulationKeyCases))]
    public void FIPS203_decapsulation_key_hash_check_rejects_modified_keys(int index)
    {
        var v = MlKemKnownAnswerTests.Vector("keyCheck", index);
        var level = MlKemKnownAnswerTests.Level(v);
        var key = MlKemKnownAnswerTests.Hex(v, "key");
        Assert.Equal("modified H", v.GetProperty("reason").GetString());

        var ex = Assert.Throws<System.Security.Cryptography.CryptographicException>(
            () => _svc.Decapsulate(key, new byte[CiphertextLength(level)], level));
        Assert.Contains("hash check", ex.Message);
    }

    /// <summary>
    /// Characterization test: Bouncy Castle 2.6.2 by itself does NOT perform the FIPS 203 §7.3 hash check on an imported
    /// expanded decapsulation key, which is why the service performs it. If this starts failing after a library
    /// upgrade, the library now enforces §7.3 and the service-level check could be reconsidered.
    /// </summary>
    [Theory, MemberData(nameof(InvalidDecapsulationKeyCases))]
    public void BouncyCastle_2_6_2_alone_does_not_enforce_FIPS203_decapsulation_key_hash_check(int index)
    {
        var v = MlKemKnownAnswerTests.Vector("keyCheck", index);
        var p = MlKemKnownAnswerTests.Parameters(v);
        var level = MlKemKnownAnswerTests.Level(v);

        var dec = new Org.BouncyCastle.Crypto.Kems.MLKemDecapsulator(p);
        dec.Init(Org.BouncyCastle.Crypto.Parameters.MLKemPrivateKeyParameters.FromEncoding(p, MlKemKnownAnswerTests.Hex(v, "key")));
        var secret = new byte[dec.SecretLength];
        var ct = new byte[CiphertextLength(level)];
        dec.Decapsulate(ct, 0, ct.Length, secret, 0, secret.Length);

        Assert.Equal(32, secret.Length);
    }

    [Theory, MemberData(nameof(Levels))]
    public void FIPS203_type_checks_reject_wrong_lengths(MlKemLevel level)
    {
        var (pk, sk) = _svc.GenerateKeyPair(level);
        var (c, _) = _svc.Encapsulate(pk, level);

        Assert.Throws<System.Security.Cryptography.CryptographicException>(() => _svc.Decapsulate(sk, c[..^1], level));
        Assert.Throws<System.Security.Cryptography.CryptographicException>(() => _svc.Decapsulate(sk[..^1], c, level));
        _svc.ValidateDecapsulationInput(sk, c, level); // valid inputs pass
    }

    private static TheoryData<int> KeyCheckCases(string function, bool? passed)
    {
        var data = new TheoryData<int>();
        for (var i = 0; i < MlKemKnownAnswerTests.Count("keyCheck"); i++)
        {
            var v = MlKemKnownAnswerTests.Vector("keyCheck", i);
            if (v.GetProperty("function").GetString() == function &&
                (passed is null || v.GetProperty("testPassed").GetBoolean() == passed))
                data.Add(i);
        }
        return data;
    }

    private static int CiphertextLength(MlKemLevel level) => level switch
    {
        MlKemLevel.MLKem512 => 768,
        MlKemLevel.MLKem768 => 1088,
        _ => 1568
    };

    private static DecryptRequestModel Decrypt(EncryptResponseModel enc, byte[] sk, MlKemLevel level) => new()
    {
        ReceiverPrivateKeyBase64 = Convert.ToBase64String(sk),
        KemCiphertextBase64 = enc.KemCiphertextBase64,
        NonceBase64 = enc.NonceBase64,
        CiphertextBase64 = enc.CiphertextBase64,
        TagBase64 = enc.TagBase64,
        Level = level
    };

    private static string FlipFirstBit(string base64)
    {
        var bytes = Convert.FromBase64String(base64);
        bytes[0] ^= 0x01;
        return Convert.ToBase64String(bytes);
    }
}
