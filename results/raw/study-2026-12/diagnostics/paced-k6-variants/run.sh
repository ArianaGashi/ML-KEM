#!/usr/bin/env bash
# usage: run.sh <tfm> <variant-label> [ENV=VAL ...]   -> one fresh server, pre-warm, then pace 0 / 0.6 / 0 / 0.6 (ML-KEM-768)
R=~/ML-KEM; D=/tmp/mlkem-diag2; tfm=$1; label=$2; shift 2
host=$R/artifacts/dotnet${tfm#net}; host=${host%.0}/dotnet; [ "$tfm" = net11.0 ] && host=dotnet
env "$@" ASPNETCORE_ENVIRONMENT=Production ASPNETCORE_URLS=https://127.0.0.1:7123 \
ASPNETCORE_Kestrel__Certificates__Default__Path=$R/artifacts/certs/localhost.pfx \
ASPNETCORE_Kestrel__Certificates__Default__Password=mlkem-benchmark Logging__LogLevel__Default=Warning \
MLKEM_SERVER_TIMING=1 $host $R/artifacts/$tfm/ML-KEM.dll >/dev/null 2>&1 & pid=$!
until curl -sk -o /dev/null https://127.0.0.1:7123/api/PostQuantumCrypto/algorithms; do sleep 0.3; done
for round in 1 2 3; do $R/artifacts/tools/k6 run --quiet -e LEVEL=MLKem768 -e N=1500 $D/paced.js >/dev/null 2>&1; done
sleep 3
for pace in 0 0.6 0 0.6; do printf "%s %s " $tfm "$label"; $R/artifacts/tools/k6 run --quiet -e LEVEL=MLKem768 -e N=3000 -e PACE_MS=$pace $D/paced.js 2>/dev/null | grep pace=; done
kill $pid; wait $pid 2>/dev/null
