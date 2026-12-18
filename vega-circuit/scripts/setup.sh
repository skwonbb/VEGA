#!/bin/bash
# Groth16 setup for the RQ2 circuit VEGA(26, 5, 0, 1, 0).
# Phase 1: PSE Perpetual Powers of Tau (contribution 80, 2^20).
# Phase 2: one contribution with fresh random entropy that is not stored.
set -e
cd "$(dirname "$0")/.."

PTAU=build/ptau/ppot_0080_20.ptau
PTAU_URL=https://pse-trusted-setup-ppot.s3.eu-central-1.amazonaws.com/pot28_0080/ppot_0080_20.ptau
PTAU_SHA256=560412532a1205145d5f21585274fb2cef61273496ddc7186aec855aab01a8cd
OUT=build/rq1

mkdir -p build/ptau "$OUT"
[ -f "$PTAU" ] || curl -L --fail -o "$PTAU" "$PTAU_URL"
echo "$PTAU_SHA256  $PTAU" | sha256sum -c -

circom circuits/vega.circom --r1cs --wasm -o build
npx snarkjs groth16 setup build/vega.r1cs "$PTAU" "$OUT/vega_0000.zkey"
ENTROPY=$(node -e "process.stdout.write(require('crypto').randomBytes(32).toString('hex'))")
npx snarkjs zkey contribute "$OUT/vega_0000.zkey" "$OUT/vega.zkey" --name="VEGA phase 2" -e="$ENTROPY"
unset ENTROPY
rm "$OUT/vega_0000.zkey"
npx snarkjs zkey verify build/vega.r1cs "$PTAU" "$OUT/vega.zkey"

cp build/vega_js/vega.wasm "$OUT/vega.wasm"
npx snarkjs zkey export verificationkey "$OUT/vega.zkey" "$OUT/vkey.json"
npx snarkjs zkey export solidityverifier "$OUT/vega.zkey" ../vega-blockchain/contracts/Groth16Verifier.sol
