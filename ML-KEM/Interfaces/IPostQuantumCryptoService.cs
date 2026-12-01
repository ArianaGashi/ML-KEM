using ML_KEM.Enums;
using ML_KEM.Model;

namespace ML_KEM.Interfaces
{
    public interface IPostQuantumCryptoService
    {
        (byte[] publicKey, byte[] privateKey) GenerateKeyPair(MlKemLevel level);
        (byte[] ciphertext, byte[] sharedSecret) Encapsulate(byte[] publicKey, MlKemLevel level);
        byte[] Decapsulate(byte[] privateKey, byte[] ciphertext, MlKemLevel level);
        void ValidateDecapsulationInput(byte[] privateKey, byte[] ciphertext, MlKemLevel level);
        EncryptResponseModel Encrypt(EncryptRequestModel req, MlKemLevel level);
        EncryptResponseModel Encrypt(EncryptRequestModel req, MlKemLevel level, out TimeSpan encapsulationTime);
        string Decrypt(DecryptRequestModel req, MlKemLevel level);
    }
}
