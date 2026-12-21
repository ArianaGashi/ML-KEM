#!/usr/bin/env bash
# 3 reps x 3 runtimes (rotated), 10 s idle between processes; display put to sleep first
cd /tmp/pacedprobe; out=results.txt; : > $out
pmset displaysleepnow; sleep 15
T=(net9.0 net10.0 net11.0)
for rep in 1 2 3; do for j in 0 1 2; do t=${T[$(( (j+rep-1) % 3 ))]}
  h=dotnet; [ $t != net11.0 ] && h=~/ML-KEM/artifacts/dotnet${t#net}; h=${h%.0}; [ $t != net11.0 ] && h=$h/dotnet
  echo "# rep=$rep $t $(date +%H:%M:%S) $(pmset -g batt | head -1)" >> $out
  DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 $h bin/Release/$t/pacedprobe.dll >> $out 2>&1; sleep 10
done; done; echo DONE >> $out
