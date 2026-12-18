// One proof in a fresh process. Prints a JSON line with the proving time
// and the process peak resident set size (maxRSS, includes worker threads).
// Usage: node test/prove_once.js <wasm> <zkey> <input.json>
const fs = require("fs");
const snarkjs = require("snarkjs");
(async () => {
    const [wasm, zkey, inp] = process.argv.slice(2);
    const input = JSON.parse(fs.readFileSync(inp));
    const t = process.hrtime.bigint();
    await snarkjs.groth16.fullProve(input, wasm, zkey);
    const ms = Number(process.hrtime.bigint() - t) / 1e6;
    console.log(JSON.stringify({ prove_ms: ms, peak_rss_mb: process.resourceUsage().maxRSS / 1024 }));
    process.exit(0);
})();
