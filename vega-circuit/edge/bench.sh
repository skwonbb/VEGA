#!/bin/bash
# RQ5 host driver: for each device profile (cores/memory enforced by Docker),
# circuit bundle and prover, run warm-up + N reps in a fresh container.
# Usage: bash bench.sh <bundles dir> <reps> > e5_raw.txt
B=$1; N=${2:-10}
PROFILES="1c1g:0:1g 2c2g:0-1:2g 4c4g:0-3:4g"
CFGS="s_26_5 t_7_1 t_24_1 t_168_1 e3_rq3 t_336_4"
echo "# host $(uname -m) $(lscpu | grep 'Model name' | sed 's/.*: *//') $(nproc) cpus, rapidsnark $(docker run --rm --entrypoint cat vega-e5 /opt/rapidsnark.commit)"
for prof in $PROFILES; do
  IFS=: read name cpus mem <<< "$prof"
  for c in $CFGS; do
    for p in snarkjs rapidsnark; do
      docker run --rm --cpuset-cpus=$cpus --memory=$mem --memory-swap=$mem \
        -v $B/$c:/b:ro vega-e5 $p /b $N 2>&1 | sed "s/^/$name $c /"
      echo "$name $c $p container_exit=${PIPESTATUS[0]}"
    done
  done
done
echo "# done $(date -u +%FT%TZ)"
