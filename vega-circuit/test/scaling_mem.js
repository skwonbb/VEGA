// RQ4 memory: peak memory per configuration, each proof in a separate
// process (test/prove_once.js), so values are not cumulative across
// configurations. Reuses the grid and test case of test/scaling.js.
//
// Usage: node test/scaling_mem.js [--reps 3] [--ptau ...] [--only name]
// Output: results/scaling_mem.csv
const { execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const snarkjs = require("snarkjs");
const { SCALAR, SERIES, makeCase, compile, BUILD } = require("./scaling");
const { buildInput } = require("../scripts/vega_input");

const ROOT = path.join(__dirname, "..");
const OUT = path.join(ROOT, "results", "scaling_mem.csv");
const arg = (n, d) => { const i = process.argv.indexOf(n); return i >= 0 ? process.argv[i + 1] : d; };
const median = xs => { const s = xs.slice().sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

(async () => {
    const reps = Number(arg("--reps", "3"));
    const ptau = path.resolve(arg("--ptau", path.join(ROOT, "build", "ptau", "ppot_0080_20.ptau")));
    const only = arg("--only", null);
    let cfgs = [...SCALAR, ...SERIES];
    if (only) cfgs = cfgs.filter(c => c.name === only);
    if (!fs.existsSync(OUT)) fs.writeFileSync(OUT, "name,peak_rss_mb_median,peak_rss_mb_max,prove_ms_median_cold,reps\n");
    for (const cfg of cfgs) {
        const r1cs = path.join(BUILD, `${cfg.name}.r1cs`);
        const wasm = path.join(BUILD, `${cfg.name}_js`, `${cfg.name}.wasm`);
        if (!fs.existsSync(r1cs) || !fs.existsSync(wasm)) compile(cfg);
        const zkey = path.join(BUILD, `${cfg.name}.zkey`);
        await snarkjs.zKey.newZKey(r1cs, ptau, zkey);
        const { data, rule } = makeCase(cfg);
        const input = await buildInput(cfg, data, rule, { nonce: 12345n, blindR: 7n, blindV: 11n });
        const inp = path.join(BUILD, `${cfg.name}.input.json`);
        fs.writeFileSync(inp, JSON.stringify(input, (k, v) => (typeof v === "bigint" ? v.toString() : v)));
        const rows = [];
        for (let i = 0; i < reps; i++) {
            const out = execFileSync(process.execPath, [path.join(__dirname, "prove_once.js"), wasm, zkey, inp],
                { encoding: "utf8", maxBuffer: 1 << 24 });
            rows.push(JSON.parse(out.trim().split("\n").pop()));
        }
        fs.rmSync(zkey, { force: true });
        const mem = rows.map(r => r.peak_rss_mb);
        fs.appendFileSync(OUT, [cfg.name, median(mem).toFixed(0), Math.max(...mem).toFixed(0),
            median(rows.map(r => r.prove_ms)).toFixed(0), reps].join(",") + "\n");
        console.log(`${cfg.name}: peak ${median(mem).toFixed(0)} MB`);
    }
    process.exit(0);
})();
