#!/usr/bin/env bash
# 2 reps x 3 runtimes x 4 variants, order rotated per rep; 10 s idle between servers
D=/tmp/mlkem-diag2; out=$D/results.txt; : > $out
V=("default" "datas_off DOTNET_GCDynamicAdaptationMode=0" "spin_off DOTNET_ThreadPool_UnfairSemaphoreSpinLimit=0" "inline_sock DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1")
T=(net9.0 net10.0 net11.0)
for rep in 1 2; do
  for i in 0 1 2 3; do v=${V[$(( (i+rep-1) % 4 ))]}
    for j in 0 1 2; do t=${T[$(( (j+rep-1+i) % 3 ))]}
      echo "# rep=$rep $(date +%H:%M:%S) pmset: $(pmset -g batt | head -1)" >> $out
      $D/run.sh $t $v >> $out 2>&1; sleep 10
done; done; done
echo DONE >> $out
