// One snarkjs proof inside the container. Prints a JSON line with the
// witness and proving times (ms), proof and public-signal sizes, and the
// verification result. Usage: node prove_snarkjs.js <bundle dir>
const fs = require("fs");
const path = require("path");
const snarkjs = require("snarkjs");
(async () => {
    const dir = process.argv[2];
    const input = JSON.parse(fs.readFileSync(path.join(dir, "input.json")));
    const vkey = JSON.parse(fs.readFileSync(path.join(dir, "vkey.json")));
    const wtns = { type: "mem" };
    const t0 = process.hrtime.bigint();
    await snarkjs.wtns.calculate(input, path.join(dir, "circuit.wasm"), wtns);
    const t1 = process.hrtime.bigint();
    const { proof, publicSignals } = await snarkjs.groth16.prove(path.join(dir, "circuit.zkey"), wtns);
    const t2 = process.hrtime.bigint();
    const ok = await snarkjs.groth16.verify(vkey, publicSignals, proof);
    const t3 = process.hrtime.bigint();
    console.log(JSON.stringify({
        witness_ms: Number(t1 - t0) / 1e6, prove_ms: Number(t2 - t1) / 1e6, verify_ms: Number(t3 - t2) / 1e6,
        proof_json_bytes: JSON.stringify(proof).length, public_json_bytes: JSON.stringify(publicSignals).length,
        ok }));
    process.exit(ok ? 0 : 1);
})();
