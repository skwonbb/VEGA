// RQ5 preparation: for each edge configuration, build the proving key
// against the public powers-of-tau file and write the bundle that is
// copied to the edge host: circuit wasm, zkey, verification key, input.
//
// Usage: node test/edge_prep.js [--ptau build/ptau/ppot_0080_20.ptau]
// Output: build/edge/<name>/{circuit.wasm, circuit.zkey, vkey.json, input.json}

const fs = require("fs");
const path = require("path");
const snarkjs = require("snarkjs");
const { SCALAR, SERIES, makeCase, compile, BUILD } = require("./scaling");
const { buildInput } = require("../scripts/vega_input");

const ROOT = path.join(__dirname, "..");
const OUT = path.join(ROOT, "build", "edge");
const NAMES = ["s_26_5", "t_7_1", "t_24_1", "t_168_1", "e3_rq3", "t_336_4"];

(async () => {
    const i = process.argv.indexOf("--ptau");
    const ptau = path.resolve(i >= 0 ? process.argv[i + 1] : path.join(ROOT, "build", "ptau", "ppot_0080_20.ptau"));
    const all = [...SCALAR, ...SERIES];
    for (const name of NAMES) {
        const cfg = all.find(c => c.name === name);
        const dir = path.join(OUT, name);
        fs.mkdirSync(dir, { recursive: true });
        const r1cs = path.join(BUILD, `${name}.r1cs`);
        const wasm = path.join(BUILD, `${name}_js`, `${name}.wasm`);
        if (!fs.existsSync(r1cs) || !fs.existsSync(wasm)) compile(cfg);
        const zkey = path.join(dir, "circuit.zkey");
        await snarkjs.zKey.newZKey(r1cs, ptau, zkey);
        fs.copyFileSync(wasm, path.join(dir, "circuit.wasm"));
        const vkey = await snarkjs.zKey.exportVerificationKey(zkey);
        fs.writeFileSync(path.join(dir, "vkey.json"), JSON.stringify(vkey));
        const { data, rule } = makeCase(cfg);
        const input = await buildInput(cfg, data, rule, { nonce: 12345n, blindR: 7n, blindV: 11n });
        fs.writeFileSync(path.join(dir, "input.json"),
            JSON.stringify(input, (k, v) => (typeof v === "bigint" ? v.toString() : v)));
        // sanity: one proof verifies
        const { proof, publicSignals } = await snarkjs.groth16.fullProve(input, wasm, zkey);
        if (!(await snarkjs.groth16.verify(vkey, publicSignals, proof))) throw new Error(`${name}: rejected`);
        console.log(`${name}: zkey ${(fs.statSync(zkey).size / 2 ** 20).toFixed(1)} MB, proof ok`);
    }
    process.exit(0);
})();
