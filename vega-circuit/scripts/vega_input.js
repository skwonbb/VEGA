// Witness input builder for VEGA(nFields, nConditions, nSeries, k, nAgg)
// (circuits/vega_core.circom). Computes rc and vc with the same Poseidon
// tree layout as the circuit.
//
// Encodings (must match the circuit):
//   op   : 0 inactive, 1 >, 2 <, 3 =, 4 !=, 5 >=, 6 <=
//   kind : 0 inactive, 1 sum, 2 mean, 3 min, 4 max, 5 last, 6 count

const { buildPoseidon } = require("circomlibjs");
const crypto = require("crypto");

const VB = 32n;
const OPS = { ">": 1, "<": 2, "==": 3, "=": 3, "!=": 4, ">=": 5, "<=": 6 };
const KINDS = { sum: 1, mean: 2, min: 3, max: 4, last: 5, count: 6 };

let _poseidon = null;
async function poseidon() {
    if (!_poseidon) _poseidon = await buildPoseidon();
    return _poseidon;
}

function poseidonTree(P, arr) {
    const F = P.F;
    if (arr.length <= 16) return F.toObject(P(arr.map(BigInt)));
    const tops = [];
    for (let c = 0; c < arr.length; c += 16) {
        tops.push(F.toObject(P(arr.slice(c, c + 16).map(BigInt))));
    }
    return poseidonTree(P, tops);
}

function randomFieldElement() {
    return BigInt("0x" + crypto.randomBytes(31).toString("hex"));
}

function evalOp(op, a, b) {
    a = BigInt(a); b = BigInt(b);
    switch (op) {
        case 0: return 0;
        case 1: return a > b ? 1 : 0;
        case 2: return a < b ? 1 : 0;
        case 3: return a === b ? 1 : 0;
        case 4: return a !== b ? 1 : 0;
        case 5: return a >= b ? 1 : 0;
        case 6: return a <= b ? 1 : 0;
        default: throw new Error(`bad op ${op}`);
    }
}

const AGG_KEYS = ["kind", "series", "op", "thr", "t1Op", "t1Thr",
                  "t2Use", "t2Series", "t2Op", "t2Thr"];
const AGG_INPUT = { kind: "aggKind", series: "aggSeries", op: "aggOp", thr: "aggThr",
                    t1Op: "aggT1Op", t1Thr: "aggT1Thr", t2Use: "aggT2Use",
                    t2Series: "aggT2Series", t2Op: "aggT2Op", t2Thr: "aggT2Thr" };
const INACTIVE_AGG = { kind: 0, series: 0, op: 0, thr: 0, t1Op: 0, t1Thr: 0,
                       t2Use: 0, t2Series: 0, t2Op: 0, t2Thr: 0 };

// Reference evaluation of an aggregate condition (circuit semantics).
function evalAgg(a, S, P) {
    if (a.kind === 0) return { result: 0, defined: 0 };
    const k = S[0].length;
    const x = S[a.series].map(BigInt), p = P[a.series];
    const n = BigInt(p.reduce((s, v) => s + v, 0));
    const sum = x.reduce((s, v) => s + v, 0n);
    const thr = BigInt(a.thr);
    let L, R = thr, defined = 1;
    if (a.kind === 1) { L = sum; defined = n > 0n ? 1 : 0; }
    else if (a.kind === 2) { L = 100n * sum; R = thr * n; defined = n > 0n ? 1 : 0; }
    else if (a.kind === 3 || a.kind === 4) {
        const pres = x.filter((_, t) => p[t] === 1);
        defined = pres.length ? 1 : 0;
        L = a.kind === 3 ? pres.reduce((m, v) => (v < m ? v : m), 1n << VB)
                         : pres.reduce((m, v) => (v > m ? v : m), 0n);
    } else if (a.kind === 5) { L = x[k - 1]; defined = p[k - 1]; }
    else if (a.kind === 6) {
        const y = S[a.t2Series].map(BigInt), q = P[a.t2Series];
        let c = 0n;
        for (let t = 0; t < k; t++) {
            const f1 = p[t] && evalOp(a.t1Op, x[t], a.t1Thr);
            const f2 = !a.t2Use || (q[t] && evalOp(a.t2Op, y[t], a.t2Thr));
            if (f1 && f2) c += 1n;
        }
        L = c;
    } else throw new Error(`bad kind ${a.kind}`);
    return { result: defined ? evalOp(a.op, L, R) : 0, defined };
}

// cfg   : { nFields, nConditions, nSeries, k, nAgg }
// data  : { U: [nFields], S: [nSeries][k], P: [nSeries][k] }
// rule  : { select: [nFields], conds: [{field, op, thr}], selS: [nSeries],
//           aggs: [{kind, series, op, thr, t1Op, t1Thr, t2Use, t2Series, t2Op, t2Thr}] }
// opts  : { nonce, blindR, blindV, aggResults, aggDefined, condResults }
//         (declared results default to the reference evaluation)
async function buildInput(cfg, data, rule, opts = {}) {
    const P = await poseidon();
    const { nFields, nConditions, nSeries, k, nAgg } = cfg;
    const U = (data.U || []).map(BigInt);
    const S = data.S || [];
    const Pr = data.P || [];
    if (U.length !== nFields || S.length !== nSeries || Pr.length !== nSeries)
        throw new Error("data shape does not match cfg");

    const select = rule.select || new Array(nFields).fill(0);
    const conds = (rule.conds || []).slice();
    while (conds.length < nConditions) conds.push({ field: 0, op: 0, thr: 0 });
    if (conds.length > nConditions) throw new Error("too many scalar conditions");
    const selS = rule.selS || new Array(nSeries).fill(0);
    const aggs = (rule.aggs || []).map(a => ({ ...INACTIVE_AGG, ...a }));
    while (aggs.length < nAgg) aggs.push({ ...INACTIVE_AGG });
    if (aggs.length > nAgg) throw new Error("too many aggregate conditions");

    const condResults = opts.condResults ||
        conds.map(c => evalOp(c.op, U[c.field], c.thr));
    const ref = aggs.map(a => evalAgg(a, S, Pr));
    const aggResults = opts.aggResults || ref.map(r => r.result);
    const aggDefined = opts.aggDefined || ref.map(r => r.defined);

    const blindR = opts.blindR ?? randomFieldElement();
    const blindV = opts.blindV ?? randomFieldElement();
    const nonce = opts.nonce ?? randomFieldElement();

    // rc
    const R = [...select];
    for (const c of conds) R.push(c.field, c.op, c.thr);
    R.push(...selS);
    for (const a of aggs) for (const key of AGG_KEYS) R.push(a[key]);
    R.push(blindR);
    const rc = poseidonTree(P, R);

    // vc
    const BIG = 1n << VB;
    // opts.V overrides the released scalar vector (negative tests only).
    const Vv = opts.V ? opts.V.map(BigInt) : U.map((u, i) => BigInt(select[i]) * u);
    const VS = [];
    for (let s = 0; s < nSeries; s++)
        for (let t = 0; t < k; t++)
            VS.push(BigInt(selS[s]) * (BigInt(S[s][t]) + BigInt(Pr[s][t]) * BIG));
    const vc = poseidonTree(P, [...Vv, ...condResults, ...VS, ...aggResults,
                                ...aggDefined, nonce, blindV]);

    const s = v => v.toString();
    const input = {
        rc: s(rc), vc: s(vc), nonce_t: s(BigInt(nonce)),
        U: U.map(s),
        S: S.map(r => r.map(v => s(BigInt(v)))),
        P: Pr.map(r => r.map(v => s(BigInt(v)))),
        select: select.map(s),
        condField: conds.map(c => s(BigInt(c.field))),
        condOp: conds.map(c => s(BigInt(c.op))),
        condThreshold: conds.map(c => s(BigInt(c.thr))),
        selS: selS.map(s),
        blind_R: s(BigInt(blindR)),
        condResults: condResults.map(s),
        aggResults: aggResults.map(s),
        aggDefined: aggDefined.map(s),
        blind_V: s(BigInt(blindV)),
    };
    for (const key of AGG_KEYS) input[AGG_INPUT[key]] = aggs.map(a => s(BigInt(a[key])));
    return input;
}

module.exports = { buildInput, evalAgg, evalOp, poseidonTree, poseidon,
                   randomFieldElement, OPS, KINDS, INACTIVE_AGG };
