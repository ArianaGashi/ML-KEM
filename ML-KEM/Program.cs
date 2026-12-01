using ML_KEM.Benchmarking;
using ML_KEM.Interfaces;
using System.Text.Json.Serialization;
#if NET10_0_OR_GREATER
using Microsoft.OpenApi;
#else
using Microsoft.OpenApi.Models;
#endif

// Backend micro-benchmark mode (no web host): dotnet ML-KEM.dll benchmark --run <n> ...
if (args.Length > 0 && args[0] == "benchmark")
    return BackendBenchmark.Run(args[1..]);

var builder = WebApplication.CreateBuilder(args);

// Add services to the container.
builder.Services.AddControllers()
    .AddJsonOptions(options =>
    {
        options.JsonSerializerOptions.Converters.Add(new JsonStringEnumConverter());
    });

// CORS configuration për Angular frontend
builder.Services.AddCors(options =>
{
    options.AddPolicy("AllowAngular", policy =>
    {
        policy.WithOrigins("http://localhost:4200", "https://ml-kem.onrender.com")
              .AllowAnyHeader()
              .AllowAnyMethod()
              .WithExposedHeaders("Server-Timing"); // lets the browser benchmark read the latency decomposition
    });
});

builder.Services.AddOpenApi();
builder.Services.AddSingleton<IPostQuantumCryptoService, PostQuantumCryptoService>();

// Optional runtime metrics (CPU, memory, GC, thread pool) for load experiments.
if (Environment.GetEnvironmentVariable(RuntimeMetricsSampler.EnvVar) is { Length: > 0 } metricsPath)
    builder.Services.AddHostedService(_ => new RuntimeMetricsSampler(metricsPath));

builder.Services.AddSwaggerGen(options =>
{
    options.SwaggerDoc("v1", new OpenApiInfo
    {
        Title = "ML-KEM Post-Quantum Cryptography API",
        Version = "v1",
        Description = "API për enkriptim dhe dekriptim post-kuantik duke përdorur ML-KEM (CRYSTALS-Kyber)"
    });
});

var app = builder.Build();

// Optional Server-Timing header (MLKEM_SERVER_TIMING=1) for latency decomposition.
app.UseServerTiming();

// Configure the HTTP request pipeline.
if (!app.Environment.IsProduction())
{
    app.UseSwagger();
    app.UseSwaggerUI();
    app.MapOpenApi();
}

if (!app.Environment.IsProduction())
{
    app.UseHttpsRedirection();
}


// Enable CORS - duhet të jetë para UseAuthorization
app.UseCors("AllowAngular");

app.UseAuthorization();

app.MapControllers();

app.Run();
return 0;

public partial class Program;
