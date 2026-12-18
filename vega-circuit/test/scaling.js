// RQ4: circuit scaling. For each configuration of
// VEGA(nFields, nConditions, nSeries, k, nAgg) this script compiles the
// circuit, runs the Groth16 setup against a public powers-of-tau file,
// and measures constraints, proving time, verification time, proof size
// and peak memory over repeated proofs.
//
// Usage:
//   node test/scaling.js [--grid scalar|series|all] [--reps 10]
//                        [--ptau build/ptau/ppot_0080_20.ptau] [--only name]
// Output: results/scaling.csv (one row per configuration)

const { execSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const os = require("os");
const snarkjs = require("snarkjs");
const { buildInput } = require("../scripts/vega_input");

const ROOT = path.join(__dirname, "..");
const BUILD = path.join(ROOT, "build", "scaling");
const OUT = path.join(ROOT, "results", "scaling.csv");

const SCALAR = [[10, 0], [26, 0], [10, 5], [26, 5], [50, 5], [26, 10], [50, 10], [100, 10], [150, 10],
    [200, 10], [50, 20], [100, 20], [150, 20], [200, 20], [100, 30], [150, 30], [200, 30], [200, 50]]
    .map(([n, m]) => ({ name: `s_${n}_${m}`, nFields: n, nConditions: m, nSeries: 0, k: 1, nAgg: 0 }));
const SERIES = [];
for (const k of [7, 14, 24, 168, 336])
    for (const a of [1, 2, 4])
        SERIES.push({ name: `t_${k}_${a}`, nFields: 3, nConditions: 0, nSeries: 2, k, nAgg: a });
SERIES.push({ name: "e3_rq3", nFields: 3, nConditions: 0, nSeries: 5, k: 168, nAgg: 1 });

function arg(name, def) {
    const i = process.argv.indexOf(name);
    return i >= 0 ? process.argv[i + 1] : def;
}

// Deterministic pseudo-random data and rule for a configuration.
function rng(seed) {
    let s = seed >>> 0;
    return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 2 ** 32);
}

function makeCase(cfg) {
    const r = rng(cfg.nFields * 1000 + cfg.k * 10 + cfg.nAgg);
    const U = Array.from({ length: cfg.nFields }, () => Math.floor(r() * 1000));
    const S = [], P = [];
    for (let s = 0; s < cfg.nSeries; s++) {
        const row = [], pres = [];
        for (let t = 0; t < cfg.k; t++) {
            const p = r() < 0.85 ? 1 : 0;
            pres.push(p);
            row.push(p ? 50 + Math.floor(r() * 10000) : 0);
        }
        S.push(row); P.push(pres);
    }
    const conds = [];
    for (let j = 0; j < cfg.nConditions; j++)
        conds.push({ field: j % cfg.nFields, op: 1 + (j % 6), thr: 500 });
    const select = U.map((_, i) => (conds.some(c => c.field === i) ? 0 : i % 2));
    const kinds = [2, 4, 6, 3];   // mean, max, count (two terms), min
    const aggs = [];
    for (let j = 0; j < cfg.nAgg; j++) {
        const kind = kinds[j % kinds.length];
        aggs.push(kind === 6
            ? { kind, series: 0, op: 3, thr: 0, t1Op: 1, t1Thr: 9000, t2Use: 1, t2Series: 1, t2Op: 2, t2Thr: 500 }
            : { kind, series: j % cfg.nSeries, op: 5, thr: kind === 2 ? 500000 : 5000 });
    }
    return { data: { U, S, P }, rule: { select, conds, selS: new Array(cfg.nSeries).fill(0), aggs } };
}

function compile(cfg) {
    fs.mkdirSync(BUILD, { recursive: true });
    const src = path.join(BUILD, `${cfg.name}.circom`);
    fs.writeFileSync(src, `pragma circom 2.1.0;\ninclude "../../circuits/vega_core.circom";\n` +
        `component main {public [rc, vc, nonce_t]} = VEGA(${cfg.nFields}, ${cfg.nConditions}, ${cfg.nSeries}, ${cfg.k}, ${cfg.nAgg});\n`);
    const out = execSync(`circom "${src}" --r1cs --wasm -o "${BUILD}"`, { encoding: "utf8", maxBuffer: 1 << 26 });
    const nl = Number((out.match(/non-linear constraints: (\d+)/) || [])[1]);
    const lin = Number((out.match(/linear constraints: (\d+)/g) || []).slice(-1)[0]?.match(/\d+/)[0]);
    return { nonLinear: nl, linear: lin };
}

async function measure(cfg, ptau, reps) {
    const r1cs = path.join(BUILD, `${cfg.name}.r1cs`);
    const wasm = path.join(BUILD, `${cfg.name}_js`, `${cfg.name}.wasm`);
    const zkey = path.join(BUILD, `${cfg.name}.zkey`);
    const t0 = Date.now();
    await snarkjs.zKey.newZKey(r1cs, ptau, zkey);
    const setupMs = Date.now() - t0;
    const vkey = await snarkjs.zKey.exportVerificationKey(zkey);

    const { data, rule } = makeCase(cfg);
    const input = await buildInput(cfg, data, rule, { nonce: 12345n, blindR: 7n, blindV: 11n });

    let peak = 0;
    const timer = setInterval(() => { peak = Math.max(peak, process.memoryUsage().rss); }, 20);
    await snarkjs.groth16.fullProve(input, wasm, zkey);          // warm-up
    const prove = [], verify = [];
    let proofBytes = 0;
    for (let i = 0; i < reps; i++) {
        const a = process.hrtime.bigint();
        const { proof, publicSignals } = await snarkjs.groth16.fullProve(input, wasm, zkey);
        prove.push(Number(process.hrtime.bigint() - a) / 1e6);
        const b = process.hrtime.bigint();
        const ok = await snarkjs.groth16.verify(vkey, publicSignals, proof);
        verify.push(Number(process.hrtime.bigint() - b) / 1e6);
        if (!ok) throw new Error(`${cfg.name}: proof rejected`);
        proofBytes = JSON.stringify(proof).length;
    }
    clearInterval(timer);
    fs.rmSync(zkey, { force: true });
    return { setupMs, prove, verify, proofBytes, peakMB: peak / 2 ** 20 };
}

function q(xs, p) {
    const s = xs.slice().sort((a, b) => a - b);
    const i = (s.length - 1) * p, lo = Math.floor(i), hi = Math.ceil(i);
    return s[lo] + (s[hi] - s[lo]) * (i - lo);
}

module.exports = { SCALAR, SERIES, makeCase, compile, BUILD };

if (require.main === module) (async () => {
    const grid = arg("--grid", "all");
    const reps = Number(arg("--reps", "10"));
    const ptau = path.resolve(arg("--ptau", path.join(ROOT, "build", "ptau", "ppot_0080_20.ptau")));
    const only = arg("--only", null);
    let cfgs = grid === "scalar" ? SCALAR : grid === "series" ? SERIES : [...SCALAR, ...SERIES];
    if (only) cfgs = cfgs.filter(c => c.name === only);

    fs.mkdirSync(path.dirname(OUT), { recursive: true });
    const header = "name,nFields,nConditions,nSeries,k,nAgg,nonlinear,linear,setup_ms," +
        "prove_median_ms,prove_q1_ms,prove_q3_ms,verify_median_ms,proof_json_bytes,peak_rss_mb,reps,cpu,node\n";
    if (!fs.existsSync(OUT)) fs.writeFileSync(OUT, header);
    const cpu = os.cpus()[0].model.replace(/,/g, " ");

    for (const cfg of cfgs) {
        process.stdout.write(`${cfg.name}: compile `);
        const c = compile(cfg);
        process.stdout.write(`(${c.nonLinear} nl) setup+prove `);
        const m = await measure(cfg, ptau, reps);
        const row = [cfg.name, cfg.nFields, cfg.nConditions, cfg.nSeries, cfg.k, cfg.nAgg,
            c.nonLinear, c.linear, m.setupMs,
            q(m.prove, 0.5).toFixed(0), q(m.prove, 0.25).toFixed(0), q(m.prove, 0.75).toFixed(0),
            q(m.verify, 0.5).toFixed(1), m.proofBytes, m.peakMB.toFixed(0), reps, cpu, process.version];
        fs.appendFileSync(OUT, row.join(",") + "\n");
        console.log(`prove median ${q(m.prove, 0.5).toFixed(0)} ms, verify ${q(m.verify, 0.5).toFixed(1)} ms`);
    }
    process.exit(0);
})();
