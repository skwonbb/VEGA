// Exhaustive operator and aggregate truth table on a small instance
// VEGA(2, 1, 2, 4, 1). For every case the reference result must be accepted
// and the flipped result rejected.
const fs = require("fs");
const path = require("path");
const { buildInput, evalOp } = require("../scripts/vega_input");

const DIR = path.join(__dirname, "..", "build", "small", "vega_small_js");
const CFG = { nFields: 2, nConditions: 1, nSeries: 2, k: 4, nAgg: 1 };

(async () => {
    const wc = await require(path.join(DIR, "witness_calculator.js"))(
        fs.readFileSync(path.join(DIR, "vega_small.wasm")));
    const ok = async inp => { try { await wc.calculateWitness(inp, 0); return true; } catch (e) { return false; } };
    let n = 0, bad = [];
    const S = [[0, 4, 9, 6], [50, 0, 20, 80]];
    const P = [[0, 1, 1, 1], [1, 0, 1, 1]];

    async function check(label, data, rule, expect) {
        n++;
        const good = await buildInput(CFG, data, rule, expect);
        const flipped = { ...expect };
        if (expect.condResults) flipped.condResults = [1 - expect.condResults[0]];
        else flipped.aggResults = [1 - expect.aggResults[0]];
        if (!(await ok(good))) bad.push(`${label}: reference rejected`);
        if (await ok(await buildInput(CFG, data, rule, flipped))) bad.push(`${label}: flipped accepted`);
    }

    // Scalar operators 0..6 on below / equal / above.
    for (let op = 0; op <= 6; op++) {
        for (const a of [3, 5, 7]) {
            const expect = { condResults: [evalOp(op, a, 5)], aggResults: [0], aggDefined: [0] };
            await check(`scalar op=${op} a=${a}`, { U: [a, 0], S, P },
                        { select: [0, 1], conds: [{ field: 0, op, thr: 5 }] }, expect);
        }
    }
    // Aggregates: every kind x operator x threshold below / at / above.
    // Series 0 present values 4, 9, 6 -> sum 19, mean 6.33, min 4, max 9, last 6.
    const value = { 1: 19, 3: 4, 4: 9, 5: 6 };
    for (const kind of [1, 2, 3, 4, 5, 6]) {
        for (let op = 1; op <= 6; op++) {
            const thrs = kind === 2 ? [600, 633, 634, 700] :
                         kind === 6 ? [0, 1, 2, 3] : [value[kind] - 1, value[kind], value[kind] + 1];
            for (const thr of thrs) {
                const agg = kind === 6
                    ? { kind, series: 0, op, thr, t1Op: 5, t1Thr: 6, t2Use: 1, t2Series: 1, t2Op: 2, t2Thr: 60 }
                    : { kind, series: 0, op, thr };
                // count: slots with s0 >= 6 and s1 < 60, both present: slot 2 (9, 20) -> 1
                let L, R = thr;
                if (kind === 2) { L = 100 * 19; R = thr * 3; }
                else L = kind === 6 ? 1 : value[kind];
                const expect = { condResults: [0], aggResults: [evalOp(op, L, R)], aggDefined: [1] };
                await check(`agg kind=${kind} op=${op} thr=${thr}`, { U: [0, 0], S, P },
                            { select: [0, 0], conds: [{ field: 0, op: 0, thr: 0 }], aggs: [agg] }, expect);
            }
        }
    }
    console.log(`cases ${n}, failures ${bad.length}`);
    bad.slice(0, 20).forEach(b => console.log("  " + b));
    process.exit(bad.length ? 1 : 0);
})();
