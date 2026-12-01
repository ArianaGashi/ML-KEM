using System.Globalization;
using System.Net;
using System.Net.Http.Json;
using System.Runtime.CompilerServices;
using System.Text.Json;
using Microsoft.AspNetCore.Mvc.Testing;
using Xunit;

namespace ML_KEM.Tests;

internal static class TestSetup
{
    // ServerTiming reads its switch once; set it before any test touches the API.
    [ModuleInitializer]
    internal static void EnableServerTiming() => Environment.SetEnvironmentVariable("MLKEM_SERVER_TIMING", "1");
}

/// <summary>
/// Existing HTTP contract used by the Angular frontend must be unchanged; Server-Timing must decompose correctly.
/// </summary>
public class ApiEndpointTests(WebApplicationFactory<Program> factory) : IClassFixture<WebApplicationFactory<Program>>
{
    private const string Base = "/api/PostQuantumCrypto";
    private static CancellationToken Ct => TestContext.Current.CancellationToken;

    [Theory]
    [InlineData("MLKem512")]
    [InlineData("MLKem768")]
    [InlineData("MLKem1024")]
    public async Task Keys_encrypt_decrypt_round_trip_over_http(string level)
    {
        var client = factory.CreateClient();

        var keys = await client.GetFromJsonAsync<JsonElement>($"{Base}/keys/{level}", Ct);
        var encResponse = await client.PostAsJsonAsync($"{Base}/encrypt", new
        {
            text = "hello ML-KEM",
            receiverPublicKeyBase64 = keys.GetProperty("publicKeyBase64").GetString(),
            level
        }, Ct);
        Assert.Equal(HttpStatusCode.OK, encResponse.StatusCode);
        var enc = await encResponse.Content.ReadFromJsonAsync<JsonElement>(Ct);

        // Response body shape is unchanged (fields consumed by ml-kem-frontend/src/app/services/crypto.service.ts).
        foreach (var field in new[] { "mlKemAlgorithm", "receiverPublicKeyBase64", "kemCiphertextBase64", "nonceBase64", "ciphertextBase64", "tagBase64", "plaintextLength" })
            Assert.True(enc.TryGetProperty(field, out _), $"missing {field}");

        var dec = await client.PostAsJsonAsync($"{Base}/decrypt", new
        {
            receiverPrivateKeyBase64 = keys.GetProperty("privateKeyBase64").GetString(),
            kemCiphertextBase64 = enc.GetProperty("kemCiphertextBase64").GetString(),
            nonceBase64 = enc.GetProperty("nonceBase64").GetString(),
            ciphertextBase64 = enc.GetProperty("ciphertextBase64").GetString(),
            tagBase64 = enc.GetProperty("tagBase64").GetString(),
            level
        }, Ct);
        var body = await dec.Content.ReadFromJsonAsync<JsonElement>(Ct);
        Assert.Equal("hello ML-KEM", body.GetProperty("decryptedText").GetString());
    }

    [Fact]
    public async Task Encrypt_reports_server_timing_with_kem_within_service_within_total()
    {
        var client = factory.CreateClient();
        var keys = await client.GetFromJsonAsync<JsonElement>($"{Base}/keys/MLKem768", Ct);

        var response = await client.PostAsJsonAsync($"{Base}/encrypt", new
        {
            text = "timing",
            receiverPublicKeyBase64 = keys.GetProperty("publicKeyBase64").GetString(),
            level = "MLKem768"
        }, Ct);

        Assert.True(response.Headers.TryGetValues("Server-Timing", out var values));
        var metrics = string.Join(",", values).Split(',')
            .Select(m => m.Trim().Split(";dur="))
            .ToDictionary(p => p[0], p => double.Parse(p[1], CultureInfo.InvariantCulture));

        Assert.True(metrics["kem"] > 0);
        Assert.True(metrics["kem"] <= metrics["svc"]);
        Assert.True(metrics["svc"] <= metrics["total"]);
    }

    [Fact]
    public async Task Algorithms_endpoint_lists_three_parameter_sets()
    {
        var algos = await factory.CreateClient().GetFromJsonAsync<JsonElement[]>($"{Base}/algorithms", Ct);
        Assert.Equal(["ML-KEM-512", "ML-KEM-768", "ML-KEM-1024"], algos!.Select(a => a.GetProperty("name").GetString()));
    }
}
