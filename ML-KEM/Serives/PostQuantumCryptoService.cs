using ML_KEM.Enums;
using ML_KEM.Interfaces;
using ML_KEM.Model;
using Org.BouncyCastle.Crypto.Digests;
using Org.BouncyCastle.Crypto.Generators;
using Org.BouncyCastle.Crypto.Kems;
using Org.BouncyCastle.Crypto.Parameters;
using Org.BouncyCastle.Security;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;

public class PostQuantumCryptoService : IPostQuantumCryptoService
{
    private static readonly SecureRandom Rng = new SecureRandom();

    private static MLKemParameters GetParameters(MlKemLevel level) => level switch
    {
        MlKemLevel.MLKem512 => MLKemParameters.ml_kem_512,
        MlKemLevel.MLKem768 => MLKemParameters.ml_kem_768,
        MlKemLevel.MLKem1024 => MLKemParameters.ml_kem_1024,
        _ => throw new ArgumentException($"Niveli i pavlefshëm: {level}")
    };

    private static string GetAlgorithmName(MlKemLevel level) => level switch
    {
        MlKemLevel.MLKem512 => "ML-KEM-512",
        MlKemLevel.MLKem768 => "ML-KEM-768",
        MlKemLevel.MLKem1024 => "ML-KEM-1024",
        _ => "ML-KEM-768"
    };

    public (byte[] publicKey, byte[] privateKey) GenerateKeyPair(MlKemLevel level)
    {
        var parameters = GetParameters(level);
        var gen = new MLKemKeyPairGenerator();
        gen.Init(new MLKemKeyGenerationParameters(Rng, parameters));
        var kp = gen.GenerateKeyPair();

        var pub = ((MLKemPublicKeyParameters)kp.Public).GetEncoded();
        var priv = ((MLKemPrivateKeyParameters)kp.Private).GetEncoded();
        return (pub, priv);
    }

    /// <summary>
    /// ML-KEM.Encaps (FIPS 203, Alg. 20): encapsulation key bytes in, (ciphertext, shared secret) out.
    /// Key decoding is part of the operation, matching the FIPS 203 interface.
    /// </summary>
    public (byte[] ciphertext, byte[] sharedSecret) Encapsulate(byte[] publicKey, MlKemLevel level)
    {
        var parameters = GetParameters(level);
        var pub = MLKemPublicKeyParameters.FromEncoding(parameters, publicKey);

        var enc = new MLKemEncapsulator(parameters);
        enc.Init(pub);
        var kemCipher = new byte[enc.EncapsulationLength];
        var shared = new byte[enc.SecretLength];
        enc.Encapsulate(kemCipher, 0, kemCipher.Length, shared, 0, shared.Length);
        return (kemCipher, shared);
    }

    /// <summary>
    /// ML-KEM.Decaps (FIPS 203, Alg. 21): decapsulation key bytes and ciphertext in, shared secret out.
    /// The FIPS 203 §7.3 input checks are performed first (see <see cref="ValidateDecapsulationInput"/>).
    /// </summary>
    public byte[] Decapsulate(byte[] privateKey, byte[] ciphertext, MlKemLevel level)
    {
        ValidateDecapsulationInput(privateKey, ciphertext, level);
        var parameters = GetParameters(level);
        var priv = MLKemPrivateKeyParameters.FromEncoding(parameters, privateKey);

        var dec = new MLKemDecapsulator(parameters);
        dec.Init(priv);
        var shared = new byte[dec.SecretLength];
        dec.Decapsulate(ciphertext, 0, ciphertext.Length, shared, 0, shared.Length);
        return shared;
    }

    /// <summary>
    /// FIPS 203 §7.3 decapsulation input checks: ciphertext type check, decapsulation key type check, and the hash
    /// check H(dk[384k : 768k+32]) == dk[768k+32 : 768k+64]. Bouncy Castle 2.6.2 does not perform the hash check when
    /// importing an expanded decapsulation key, and this API receives that key from the client, so it is done here.
    /// SHA3-256 comes from Bouncy Castle because System.Security.Cryptography.SHA3_256 is unsupported on macOS.
    /// </summary>
    public void ValidateDecapsulationInput(byte[] privateKey, byte[] ciphertext, MlKemLevel level)
    {
        var (k, ciphertextLength) = level switch
        {
            MlKemLevel.MLKem512 => (2, 768),
            MlKemLevel.MLKem768 => (3, 1088),
            MlKemLevel.MLKem1024 => (4, 1568),
            _ => throw new ArgumentException($"Niveli i pavlefshëm: {level}")
        };
        if (ciphertext.Length != ciphertextLength)
            throw new CryptographicException($"ML-KEM ciphertext must be {ciphertextLength} bytes for {GetAlgorithmName(level)}.");
        if (privateKey.Length != 768 * k + 96)
            throw new CryptographicException($"ML-KEM decapsulation key must be {768 * k + 96} bytes for {GetAlgorithmName(level)}.");

        var ekOffset = 384 * k;
        var ekLength = 384 * k + 32;
        var hash = new byte[32];
        var sha3 = new Sha3Digest(256);
        sha3.BlockUpdate(privateKey, ekOffset, ekLength);
        sha3.DoFinal(hash, 0);
        if (!CryptographicOperations.FixedTimeEquals(hash, privateKey.AsSpan(ekOffset + ekLength, 32)))
            throw new CryptographicException("ML-KEM decapsulation key failed the FIPS 203 hash check.");
    }

    public EncryptResponseModel Encrypt(EncryptRequestModel req, MlKemLevel level)
        => Encrypt(req, level, out _);

    public EncryptResponseModel Encrypt(EncryptRequestModel req, MlKemLevel level, out TimeSpan encapsulationTime)
    {
        var publicKey = Convert.FromBase64String(req.ReceiverPublicKeyBase64);

        // Encapsulo sekretin simetrik me ML-KEM
        var start = Stopwatch.GetTimestamp();
        var (kemCipher, shared) = Encapsulate(publicKey, level);
        encapsulationTime = Stopwatch.GetElapsedTime(start);

        // Enkripto plaintext-in me AES-GCM duke përdorur "shared"
        var nonce = RandomNumberGenerator.GetBytes(12);
        var pt = Convert.FromBase64String(req.PlaintextBase64);
        var ct = new byte[pt.Length];
        var tag = new byte[16];
        using (var aes = new AesGcm(shared, 16))
            aes.Encrypt(nonce, pt, ct, tag);

        return new EncryptResponseModel
        {
            MLKemAlgorithm = GetAlgorithmName(level),
            ReceiverPublicKeyBase64 = req.ReceiverPublicKeyBase64,
            KemCiphertextBase64 = Convert.ToBase64String(kemCipher),
            NonceBase64 = Convert.ToBase64String(nonce),
            CiphertextBase64 = Convert.ToBase64String(ct),
            TagBase64 = Convert.ToBase64String(tag),
            PlaintextLength = pt.Length
        };
    }

    public string Decrypt(DecryptRequestModel req, MlKemLevel level)
    {
        // Rikthe sekretin me ML-KEM
        var shared = Decapsulate(
            Convert.FromBase64String(req.ReceiverPrivateKeyBase64),
            Convert.FromBase64String(req.KemCiphertextBase64),
            level);

        // Dekripto me AES-GCM
        var nonce = Convert.FromBase64String(req.NonceBase64);
        var ct = Convert.FromBase64String(req.CiphertextBase64);
        var tag = Convert.FromBase64String(req.TagBase64);
        var pt = new byte[ct.Length];
        using (var aes = new AesGcm(shared, 16))
            aes.Decrypt(nonce, ct, tag, pt);

        return Encoding.UTF8.GetString(pt);
    }
}
