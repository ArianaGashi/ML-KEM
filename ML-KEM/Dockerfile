# Build stage
FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build
WORKDIR /src

# copy everything and restore
COPY . .
RUN dotnet restore "./ML-KEM.csproj" -p:TargetFramework=net11.0

# publish
RUN dotnet publish "./ML-KEM.csproj" -c Release -f net11.0 -o /app/publish /p:UseAppHost=false

# Runtime stage
FROM mcr.microsoft.com/dotnet/aspnet:11.0 AS final
WORKDIR /app

# Render listens on 8080
ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080

COPY --from=build /app/publish .
ENTRYPOINT ["dotnet", "ML-KEM.dll"]
