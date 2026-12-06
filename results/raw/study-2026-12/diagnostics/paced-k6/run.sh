#!/usr/bin/env bash
R=~/ML-KEM; tfm=$1
host=$R/artifacts/dotnet${tfm#net}; host=${host%.0}/dotnet; [ "$tfm" = net11.0 ] && host=dotnet
ASPNETCORE_ENVIRONMENT=Production ASPNETCORE_URLS=https://127.0.0.1:7123 \
ASPNETCORE_Kestrel__Certificates__Default__Path=$R/artifacts/certs/localhost.pfx \
ASPNETCORE_Kestrel__Certificates__Default__Password=mlkem-benchmark Logging__LogLevel__Default=Warning \
MLKEM_SERVER_TIMING=1 $host $R/artifacts/$tfm/ML-KEM.dll >/dev/null 2>&1 & pid=$!
until curl -sk -o /dev/null https://127.0.0.1:7123/api/PostQuantumCrypto/algorithms; do sleep 0.3; done
for round in 1 2 3; do $R/artifacts/tools/k6 run --quiet -e LEVEL=MLKem768 -e N=1500 /tmp/mlkem-diag/paced/paced.js >/dev/null 2>&1; done   # pre-warm
sleep 3
for pace in 0 0.6 0 0.6; do printf "%s " $tfm; $R/artifacts/tools/k6 run --quiet -e LEVEL=MLKem768 -e N=3000 -e PACE_MS=$pace /tmp/mlkem-diag/paced/paced.js 2>/dev/null | grep pace=; done
kill $pid; wait $pid 2>/dev/null
