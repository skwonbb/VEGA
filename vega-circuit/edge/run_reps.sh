#!/bin/bash
# Inside the container: warm-up + N reps of one prover on one bundle.
# Each rep is a separate process measured by GNU time (wall s, max RSS KB,
# user s, sys s). Usage: run_reps.sh <snarkjs|rapidsnark> <bundle dir> <reps>
set -u
P=$1; D=$2; N=$3; W=/tmp/w; mkdir -p $W
TF='%e %M %U %S %x'
one() {
  if [ "$P" = snarkjs ]; then
    /usr/bin/time -f "$TF" -o $W/t node /opt/bench/prove_snarkjs.js $D > $W/o 2>$W/e
    echo "$1 snarkjs $(cat $W/t | tail -1) $(cat $W/o | tail -1)"
  else
    /usr/bin/time -f "$TF" -o $W/t1 node /opt/bench/node_modules/.bin/snarkjs wtns calculate $D/circuit.wasm $D/input.json $W/w.wtns >/dev/null 2>$W/e
    /usr/bin/time -f "$TF" -o $W/t2 rapidsnark $D/circuit.zkey $W/w.wtns $W/proof.json $W/public.json >/dev/null 2>>$W/e
    node /opt/bench/node_modules/.bin/snarkjs groth16 verify $D/vkey.json $W/public.json $W/proof.json > $W/v 2>&1
    ok=$(grep -q OK $W/v && echo true || echo false)
    echo "$1 rapidsnark W $(tail -1 $W/t1) P $(tail -1 $W/t2) proof_json_bytes=$(stat -c %s $W/proof.json 2>/dev/null || echo 0) ok=$ok"
  fi
}
one warmup
for i in $(seq 1 $N); do one $i; done
