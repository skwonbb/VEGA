pragma circom 2.1.0;

include "../node_modules/circomlib/circuits/poseidon.circom";
include "../node_modules/circomlib/circuits/comparators.circom";
include "../node_modules/circomlib/circuits/bitify.circom";

// VEGA(nFields, nConditions, nSeries, k, nAgg): nFields scalar fields with
// nConditions comparison conditions, and nSeries series of k slots (each
// with a presence bit) with nAgg aggregate conditions. No main component.
//
// Public inputs: rc (rule commitment), vc (output commitment), nonce_t.
//
// C1  select[i], selS[s], P[s][t] in {0,1}; S[s][t]*(1-P[s][t]) = 0; S[s][t] < 2^VB
// C2  V[i] = select[i]*U[i]; VS[s][t] = selS[s]*(S[s][t] + P[s][t]*2^VB)
// C3  rc = PoseidonTree(select || scalar conds || selS || agg conds || blind_R)
// C4  condResults[j] = Cmp(op_j, U[field_j], thr_j); aggResults, aggDefined = Agg(...)
// C5  a field or series read by an active condition has select = 0
// C6  vc = PoseidonTree(V || condResults || VS || aggResults || aggDefined || nonce_t || blind_V)
//
// op:    0 inactive, 1 >, 2 <, 3 =, 4 !=, 5 >=, 6 <=
// kind:  0 inactive, 1 sum, 2 mean, 3 min, 4 max, 5 last, 6 count
// mean:  thr is committed as 100 * t; tests 100 * sum op thr * n, n = #present slots
// count: #present slots t with cmp(a[t], t1Op, t1Thr), and if t2Use also
//        P_b[t] = 1 and cmp(b[t], t2Op, t2Thr); a = aggSeries, b = t2Series
// defined = 0 if no slot is present (sum, mean, min, max), the last slot is
//        missing (last), or the condition is inactive; aggResults is then 0.

// Bit widths. Series values and series thresholds are < 2^VB; scalar
// operands of ordered comparisons are < 2^SB; aggregate comparisons use
// AW bits (100 * k * 2^VB < 2^AW and 2^TB * k < 2^AW for k < 2^20).
function VB() { return 32; }
function TB() { return 40; }
function SB() { return 64; }
function AW() { return 64; }


// One-hot decoding of a value in [0, n): out[i] = (in == i), sum = 1.
// Rejects any in outside [0, n).
template OneHot(n) {
    signal input in;
    signal output out[n];
    component eq[n];
    var s = 0;
    for (var i = 0; i < n; i++) {
        eq[i] = IsEqual();
        eq[i].in[0] <== in;
        eq[i].in[1] <== i;
        out[i] <== eq[i].out;
        s += out[i];
    }
    s === 1;
}


// Inner product of a one-hot selector with an array.
template Pick(n) {
    signal input sel[n];
    signal input arr[n];
    signal output out;
    signal acc[n + 1];
    acc[0] <== 0;
    for (var i = 0; i < n; i++) {
        acc[i + 1] <== acc[i] + sel[i] * arr[i];
    }
    out <== acc[n];
}


// Comparison under a decoded operator s[0..6] for operands already known
// to be < 2^W. Returns 0 for op 0 (inactive).
template CmpRanged(W) {
    signal input a;
    signal input b;
    signal input s[7];
    signal output out;

    component lt = LessThan(W);
    lt.in[0] <== a;
    lt.in[1] <== b;
    component eq = IsEqual();
    eq.in[0] <== a;
    eq.in[1] <== b;
    signal gt <== 1 - lt.out - eq.out;

    signal r1 <== s[1] * gt;
    signal r2 <== s[2] * lt.out;
    signal r3 <== s[3] * eq.out;
    signal r4 <== s[4] * (1 - eq.out);
    signal r5 <== s[5] * (1 - lt.out);
    signal r6 <== s[6] * (lt.out + eq.out);
    out <== r1 + r2 + r3 + r4 + r5 + r6;
}


// Scalar comparison. Equality operators (=, !=) work on any field
// element (e.g. hashed strings). Ordered operators (>, <, >=, <=) require
// both operands < 2^W; the range check is gated so that it binds only
// when the committed operator is ordered.
template CmpScalar(W) {
    signal input a;
    signal input b;
    signal input s[7];
    signal output out;

    signal ord <== s[1] + s[2] + s[5] + s[6];
    signal ga <== ord * a;
    signal gb <== ord * b;
    component ra = Num2Bits(W);
    ra.in <== ga;
    component rb = Num2Bits(W);
    rb.in <== gb;

    component lt = LessThan(W);
    lt.in[0] <== ga;
    lt.in[1] <== gb;
    component eqg = IsEqual();
    eqg.in[0] <== ga;
    eqg.in[1] <== gb;
    component eq = IsEqual();
    eq.in[0] <== a;
    eq.in[1] <== b;
    signal gt <== 1 - lt.out - eqg.out;

    signal r1 <== s[1] * gt;
    signal r2 <== s[2] * lt.out;
    signal r3 <== s[3] * eq.out;
    signal r4 <== s[4] * (1 - eq.out);
    signal r5 <== s[5] * (1 - lt.out);
    signal r6 <== s[6] * (lt.out + eqg.out);
    out <== r1 + r2 + r3 + r4 + r5 + r6;
}


// Poseidon tree over n inputs: chunks of 16, recursively.
template PoseidonTree(n) {
    signal input in[n];
    signal output out;
    if (n <= 16) {
        component h = Poseidon(n);
        for (var i = 0; i < n; i++) { h.inputs[i] <== in[i]; }
        out <== h.out;
    } else {
        var m = (n + 15) \ 16;
        component h[m];
        component top = PoseidonTree(m);
        for (var c = 0; c < m; c++) {
            var sz = 16;
            if (n - c * 16 < 16) { sz = n - c * 16; }
            h[c] = Poseidon(sz);
            for (var i = 0; i < sz; i++) { h[c].inputs[i] <== in[c * 16 + i]; }
            top.in[c] <== h[c].out;
        }
        out <== top.out;
    }
}


// Aggregate condition over nSeries series of k slots.
template AggCondition(nSeries, k) {
    signal input S[nSeries][k];
    signal input P[nSeries][k];
    signal input selS[nSeries];
    signal input kind;
    signal input series;
    signal input op;
    signal input thr;
    signal input t1Op;
    signal input t1Thr;
    signal input t2Use;
    signal input t2Series;
    signal input t2Op;
    signal input t2Thr;
    signal output result;
    signal output defined;

    var BIG = 1 << VB();

    component kd = OneHot(7);
    kd.in <== kind;
    signal active <== 1 - kd.out[0];

    component sa = OneHot(nSeries);
    sa.in <== series;
    component sb = OneHot(nSeries);
    sb.in <== t2Series;
    t2Use * (t2Use - 1) === 0;

    component od = OneHot(7);
    od.in <== op;
    component o1 = OneHot(7);
    o1.in <== t1Op;
    component o2 = OneHot(7);
    o2.in <== t2Op;

    // Thresholds in range.
    component rThr = Num2Bits(TB());
    rThr.in <== thr;
    component rT1 = Num2Bits(VB());
    rT1.in <== t1Thr;
    component rT2 = Num2Bits(VB());
    rT2.in <== t2Thr;

    // C5: a series read by an active condition is not released raw.
    component pickSelA = Pick(nSeries);
    component pickSelB = Pick(nSeries);
    for (var s = 0; s < nSeries; s++) {
        pickSelA.sel[s] <== sa.out[s];
        pickSelA.arr[s] <== selS[s];
        pickSelB.sel[s] <== sb.out[s];
        pickSelB.arr[s] <== selS[s];
    }
    active * pickSelA.out === 0;
    signal use2 <== active * t2Use;
    use2 * pickSelB.out === 0;

    // Selected series a (and b for count).
    component xa[k];
    component pa[k];
    component xb[k];
    component pb[k];
    signal x[k];
    signal p[k];
    signal y[k];
    signal q[k];
    for (var t = 0; t < k; t++) {
        xa[t] = Pick(nSeries);
        pa[t] = Pick(nSeries);
        xb[t] = Pick(nSeries);
        pb[t] = Pick(nSeries);
        for (var s = 0; s < nSeries; s++) {
            xa[t].sel[s] <== sa.out[s];
            xa[t].arr[s] <== S[s][t];
            pa[t].sel[s] <== sa.out[s];
            pa[t].arr[s] <== P[s][t];
            xb[t].sel[s] <== sb.out[s];
            xb[t].arr[s] <== S[s][t];
            pb[t].sel[s] <== sb.out[s];
            pb[t].arr[s] <== P[s][t];
        }
        x[t] <== xa[t].out;
        p[t] <== pa[t].out;
        y[t] <== xb[t].out;
        q[t] <== pb[t].out;
    }

    // sum and number of present slots (missing slots hold 0 by C1).
    signal sumAcc[k + 1];
    signal nAcc[k + 1];
    sumAcc[0] <== 0;
    nAcc[0] <== 0;
    for (var t = 0; t < k; t++) {
        sumAcc[t + 1] <== sumAcc[t] + x[t];
        nAcc[t + 1] <== nAcc[t] + p[t];
    }
    signal sum <== sumAcc[k];
    signal n <== nAcc[k];

    // min / max over present slots.
    signal mn[k + 1];
    signal mx[k + 1];
    component cMin[k];
    component cMax[k];
    signal tMin[k];
    signal tMax[k];
    mn[0] <== BIG;
    mx[0] <== 0;
    for (var t = 0; t < k; t++) {
        cMin[t] = LessThan(VB() + 1);
        cMin[t].in[0] <== x[t];
        cMin[t].in[1] <== mn[t];
        tMin[t] <== p[t] * cMin[t].out;
        mn[t + 1] <== mn[t] + tMin[t] * (x[t] - mn[t]);

        cMax[t] = LessThan(VB() + 1);
        cMax[t].in[0] <== mx[t];
        cMax[t].in[1] <== x[t];
        tMax[t] <== p[t] * cMax[t].out;
        mx[t + 1] <== mx[t] + tMax[t] * (x[t] - mx[t]);
    }

    // count of slots satisfying the (one or two) term condition.
    component c1[k];
    component c2[k];
    signal qc[k];
    signal g2[k];
    signal f1[k];
    signal f[k];
    signal cntAcc[k + 1];
    cntAcc[0] <== 0;
    for (var t = 0; t < k; t++) {
        c1[t] = CmpRanged(VB());
        c1[t].a <== x[t];
        c1[t].b <== t1Thr;
        c2[t] = CmpRanged(VB());
        c2[t].a <== y[t];
        c2[t].b <== t2Thr;
        for (var i = 0; i < 7; i++) {
            c1[t].s[i] <== o1.out[i];
            c2[t].s[i] <== o2.out[i];
        }
        qc[t] <== q[t] * c2[t].out;
        g2[t] <== 1 - t2Use + t2Use * qc[t];
        f1[t] <== p[t] * c1[t].out;
        f[t] <== f1[t] * g2[t];
        cntAcc[t + 1] <== cntAcc[t] + f[t];
    }
    signal cnt <== cntAcc[k];

    // Left / right operands of the final comparison.
    signal lSum <== kd.out[1] * sum;
    signal lMean <== kd.out[2] * (100 * sum);
    signal lMin <== kd.out[3] * mn[k];
    signal lMax <== kd.out[4] * mx[k];
    signal lLast <== kd.out[5] * x[k - 1];
    signal lCnt <== kd.out[6] * cnt;
    signal L <== lSum + lMean + lMin + lMax + lLast + lCnt;
    signal thrN <== thr * n;
    signal R <== thr + kd.out[2] * (thrN - thr);

    component cmp = CmpRanged(AW());
    cmp.a <== L;
    cmp.b <== R;
    for (var i = 0; i < 7; i++) { cmp.s[i] <== od.out[i]; }

    // defined
    component nz = IsZero();
    nz.in <== n;
    signal hasP <== 1 - nz.out;
    signal dAgg <== (kd.out[1] + kd.out[2] + kd.out[3] + kd.out[4]) * hasP;
    signal dLast <== kd.out[5] * p[k - 1];
    defined <== dAgg + dLast + kd.out[6];
    result <== defined * cmp.out;
}


template VEGA(nFields, nConditions, nSeries, k, nAgg) {
    // public
    signal input rc;
    signal input vc;
    signal input nonce_t;

    // private: data
    signal input U[nFields];
    signal input S[nSeries][k];
    signal input P[nSeries][k];

    // private: rule
    signal input select[nFields];
    signal input condField[nConditions];
    signal input condOp[nConditions];
    signal input condThreshold[nConditions];
    signal input selS[nSeries];
    signal input aggKind[nAgg];
    signal input aggSeries[nAgg];
    signal input aggOp[nAgg];
    signal input aggThr[nAgg];
    signal input aggT1Op[nAgg];
    signal input aggT1Thr[nAgg];
    signal input aggT2Use[nAgg];
    signal input aggT2Series[nAgg];
    signal input aggT2Op[nAgg];
    signal input aggT2Thr[nAgg];
    signal input blind_R;

    // private: declared outputs
    signal input condResults[nConditions];
    signal input aggResults[nAgg];
    signal input aggDefined[nAgg];
    signal input blind_V;

    var BIG = 1 << VB();

    // C1 / C2
    signal V[nFields];
    for (var i = 0; i < nFields; i++) {
        select[i] * (select[i] - 1) === 0;
        V[i] <== select[i] * U[i];
    }
    component rS[nSeries][k];
    signal VS[nSeries][k];
    for (var s = 0; s < nSeries; s++) {
        selS[s] * (selS[s] - 1) === 0;
        for (var t = 0; t < k; t++) {
            P[s][t] * (P[s][t] - 1) === 0;
            S[s][t] * (1 - P[s][t]) === 0;
            rS[s][t] = Num2Bits(VB());
            rS[s][t].in <== S[s][t];
            VS[s][t] <== selS[s] * (S[s][t] + P[s][t] * BIG);
        }
    }

    // C4 scalar conditions + C5 condition-only
    component fh[nConditions];
    component fv[nConditions];
    component fs[nConditions];
    component od[nConditions];
    component cs[nConditions];
    for (var j = 0; j < nConditions; j++) {
        fh[j] = OneHot(nFields);
        fh[j].in <== condField[j];
        fv[j] = Pick(nFields);
        fs[j] = Pick(nFields);
        for (var i = 0; i < nFields; i++) {
            fv[j].sel[i] <== fh[j].out[i];
            fv[j].arr[i] <== U[i];
            fs[j].sel[i] <== fh[j].out[i];
            fs[j].arr[i] <== select[i];
        }
        od[j] = OneHot(7);
        od[j].in <== condOp[j];
        cs[j] = CmpScalar(SB());
        cs[j].a <== fv[j].out;
        cs[j].b <== condThreshold[j];
        for (var i = 0; i < 7; i++) { cs[j].s[i] <== od[j].out[i]; }
        condResults[j] === cs[j].out;
        (1 - od[j].out[0]) * fs[j].out === 0;
    }

    // C4 aggregate conditions (C5 inside AggCondition)
    component ag[nAgg];
    for (var j = 0; j < nAgg; j++) {
        ag[j] = AggCondition(nSeries, k);
        for (var s = 0; s < nSeries; s++) {
            ag[j].selS[s] <== selS[s];
            for (var t = 0; t < k; t++) {
                ag[j].S[s][t] <== S[s][t];
                ag[j].P[s][t] <== P[s][t];
            }
        }
        ag[j].kind <== aggKind[j];
        ag[j].series <== aggSeries[j];
        ag[j].op <== aggOp[j];
        ag[j].thr <== aggThr[j];
        ag[j].t1Op <== aggT1Op[j];
        ag[j].t1Thr <== aggT1Thr[j];
        ag[j].t2Use <== aggT2Use[j];
        ag[j].t2Series <== aggT2Series[j];
        ag[j].t2Op <== aggT2Op[j];
        ag[j].t2Thr <== aggT2Thr[j];
        aggResults[j] === ag[j].result;
        aggDefined[j] === ag[j].defined;
    }

    // C3 rule integrity
    var nR = nFields + 3 * nConditions + nSeries + 10 * nAgg + 1;
    component hr = PoseidonTree(nR);
    var o = 0;
    for (var i = 0; i < nFields; i++) { hr.in[o] <== select[i]; o++; }
    for (var j = 0; j < nConditions; j++) {
        hr.in[o] <== condField[j]; o++;
        hr.in[o] <== condOp[j]; o++;
        hr.in[o] <== condThreshold[j]; o++;
    }
    for (var s = 0; s < nSeries; s++) { hr.in[o] <== selS[s]; o++; }
    for (var j = 0; j < nAgg; j++) {
        hr.in[o] <== aggKind[j]; o++;
        hr.in[o] <== aggSeries[j]; o++;
        hr.in[o] <== aggOp[j]; o++;
        hr.in[o] <== aggThr[j]; o++;
        hr.in[o] <== aggT1Op[j]; o++;
        hr.in[o] <== aggT1Thr[j]; o++;
        hr.in[o] <== aggT2Use[j]; o++;
        hr.in[o] <== aggT2Series[j]; o++;
        hr.in[o] <== aggT2Op[j]; o++;
        hr.in[o] <== aggT2Thr[j]; o++;
    }
    hr.in[o] <== blind_R;
    rc === hr.out;

    // C6 output binding (includes nonce_t)
    var nV = nFields + nConditions + nSeries * k + 2 * nAgg + 2;
    component hv = PoseidonTree(nV);
    var w = 0;
    for (var i = 0; i < nFields; i++) { hv.in[w] <== V[i]; w++; }
    for (var j = 0; j < nConditions; j++) { hv.in[w] <== condResults[j]; w++; }
    for (var s = 0; s < nSeries; s++) {
        for (var t = 0; t < k; t++) { hv.in[w] <== VS[s][t]; w++; }
    }
    for (var j = 0; j < nAgg; j++) { hv.in[w] <== aggResults[j]; w++; }
    for (var j = 0; j < nAgg; j++) { hv.in[w] <== aggDefined[j]; w++; }
    hv.in[w] <== nonce_t; w++;
    hv.in[w] <== blind_V;
    vc === hv.out;
}
