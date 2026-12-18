// Circuit vs Python gateway equivalence on RQ3 (LifeSnaps) windows.
//
// For each exported case (vega-llm/export_circuit_cases.py):
//   1. the witness built with the Python result and defined bit must be
//      accepted by the circuit (completeness),
//   2. the same witness with the result flipped (or, for an undefined
//      condition, with defined = 1) must be rejected (soundness),
//   3. the JS reference evaluator must agree with Python.
//
// Usage: node test/e3_equivalence.test.js [cases.json] [--neg-every N]

const fs = require("fs");
const path = require("path");
const { buildInput, evalAgg } = require("../scripts/vega_input");

const ROOT = path.join(__dirname, "..");
const WASM = path.join(ROOT, "build", "e3", "vega_e3_js", "vega_e3.wasm");
const WC = require(path.join(ROOT, "build", "e3", "vega_e3_js", "witness_calculator.js"));

async function main() {
    const args = process.argv.slice(2);
    const file = args.find(a => a.endsWith(".json")) ||
        path.join(__dirname, "testdata", "e3_cases.json");
    const ni = args.indexOf("--neg-every");
    const negEvery = ni >= 0 ? Number(args[ni + 1]) : 1;

    const data = JSON.parse(fs.readFileSync(file, "utf8"));
    const wc = await WC(fs.readFileSync(WASM));
    const cfg = { nFields: 3, nConditions: 0, nSeries: data.series.length, k: data.k, nAgg: 1 };

    async function accepted(input) {
        try { await wc.calculateWitness(input, 0); return true; }
        catch (e) { return false; }
    }

    const fails = { complete: [], sound: [], jsref: [] };
    const bySrc = {};
    const t0 = Date.now();
    let negTested = 0;
    for (let i = 0; i < data.cases.length; i++) {
        const c = data.cases[i];
        const w = data.windows[c.sid];
        const d = { U: [0, 0, 0], S: w.S, P: w.P };
        const rule = { aggs: [c.agg] };
        const opts = { nonce: 1n + BigInt(i), blindR: 7n, blindV: 11n };

        const ref = evalAgg({ t1Op: 0, t1Thr: 0, t2Use: 0, t2Series: 0, t2Op: 0, t2Thr: 0, ...c.agg }, w.S, w.P);
        if (ref.result !== c.result || ref.defined !== c.defined) fails.jsref.push(c);

        const good = await buildInput(cfg, d, rule,
            { ...opts, aggResults: [c.result], aggDefined: [c.defined] });
        const ok = await accepted(good);
        if (!ok) fails.complete.push(c);

        let neg = null;
        if (i % negEvery === 0) {
            negTested++;
            const bad = c.defined
                ? await buildInput(cfg, d, rule, { ...opts, aggResults: [1 - c.result], aggDefined: [1] })
                : await buildInput(cfg, d, rule, { ...opts, aggResults: [0], aggDefined: [1] });
            neg = await accepted(bad);
            if (neg) fails.sound.push(c);
        }
        const s = (bySrc[c.src] = bySrc[c.src] || { n: 0, ok: 0 });
        s.n++; if (ok && !neg) s.ok++;
        if ((i + 1) % 500 === 0) {
            console.log(`  ${i + 1}/${data.cases.length}  ${((Date.now() - t0) / 1000).toFixed(0)}s`);
        }
    }

    console.log(`\ncases ${data.cases.length}, negative tests ${negTested}`);
    for (const [k, v] of Object.entries(bySrc)) console.log(`  ${k}: ${v.ok}/${v.n} pass`);
    console.log(`completeness failures: ${fails.complete.length}`);
    console.log(`soundness failures   : ${fails.sound.length}`);
    console.log(`JS reference mismatch: ${fails.jsref.length}`);
    for (const k of ["complete", "sound", "jsref"])
        for (const c of fails[k].slice(0, 5)) console.log(`  ${k}: ${c.sid} ${c.cond} py=${c.result}/${c.defined}`);
    process.exit(fails.complete.length + fails.sound.length + fails.jsref.length ? 1 : 0);
}

main();
