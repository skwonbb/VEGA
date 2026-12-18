// RQ1 accountability experiment.
//   npx hardhat run rq1/run.js                  # local chain
//   npx hardhat run rq1/run.js --network amoy   # Polygon Amoy, small counts
// Output: rq1/results_<network>.json

const hre = require("hardhat");
const { ethers } = require("ethers");
const fs = require("fs");
const path = require("path");
const { fork } = require("child_process");
const L = require("./lib");

const NET = process.env.RQ1_NET || "hardhat";   // amoy uses a plain ethers provider
const AMOY = NET === "amoy";
const N = AMOY
    ? { a2: 16, a1a: 1, a1b: 1, a1c: 30, a3: 1, bypass: 1, subst: 30, replay: 1, budget: 0 }
    : { a2: 500, a1a: 334, a1b: 333, a1c: 333, a3: 1000, bypass: 500, subst: 500, replay: 100, budget: 100 };
const BIG = 1000000;      // budget for rules outside E6
const BUDGET = 3, ATTEMPTS = 5;
if (process.env.RQ1_SMOKE) for (const k of Object.keys(N)) N[k] = Math.min(N[k], 4);
const PROFILES =path.join(__dirname, "..", "..", "vega-llm", "data", "runs", "expA", "profiles");
const OUT = path.join(__dirname, `results_${NET}.json`);
const DEPLOY = path.join(__dirname, `deployment_${NET}.json`);

let seed = 20261217;
const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32);
const pick = xs => xs[Math.floor(rnd() * xs.length)];
const hex = b => "0x" + Buffer.from(b).toString("hex");

async function main() {
    const t0 = Date.now();
    let prov, gw;
    if (AMOY) {
        require("dotenv").config({ quiet: true });
        prov = new ethers.JsonRpcProvider(`https://polygon-amoy.g.alchemy.com/v2/${process.env.ALCHEMY_KEY}`, 80002, { staticNetwork: true });
        gw = new ethers.NonceManager(new ethers.Wallet(process.env.PRIVATE_KEY, prov));
    } else { prov = hre.ethers.provider; [gw] = await hre.ethers.getSigners(); }
    const art = async n => { const a = await hre.artifacts.readArtifact(n); return new ethers.ContractFactory(a.abi, a.bytecode, gw); };
    // Amoy: 25 gwei priority fee, max fee 2x base + priority
    const ov = async () => { if (!AMOY) return {}; const b = (await prov.getBlock("latest")).baseFeePerGas;
        const pr = ethers.parseUnits("25", "gwei"); return { maxPriorityFeePerGas: pr, maxFeePerGas: 2n * b + pr }; };
    const gas = { deploy: {}, commitRule: [], submitProof: [] };
    const latency = [];
    const txs = [];

    let verifier, audit, fromBlock;
    if (AMOY && fs.existsSync(DEPLOY)) {
        const d = JSON.parse(fs.readFileSync(DEPLOY));
        audit = (await art("VEGAAudit")).attach(d.audit);
        fromBlock = await prov.getBlockNumber();   // audit only the records of this run
        console.log("attached", d.audit, "from block", fromBlock);
    } else {
        const V = await art("Groth16Verifier");
        verifier = await V.deploy(await ov()); const r1 = await verifier.deploymentTransaction().wait();
        const A = await art("VEGAAudit");
        audit = await A.deploy(await verifier.getAddress(), await ov()); const r2 = await audit.deploymentTransaction().wait();
        gas.deploy = { verifier: Number(r1.gasUsed), audit: Number(r2.gasUsed) };
        fromBlock = r1.blockNumber;
        const d = { verifier: await verifier.getAddress(), audit: await audit.getAddress(), block: fromBlock,
                    txVerifier: r1.hash, txAudit: r2.hash };
        fs.writeFileSync(DEPLOY, JSON.stringify(d, null, 2));
        console.log("deployed", d);
    }

    const MIN_BAL = ethers.parseEther("0.03");
    async function send(fn, args, kind) {
        if (AMOY && (await prov.getBalance(await gw.getAddress())) < MIN_BAL)
            throw new Error("balance below 0.03 POL: stopping before the next transaction");
        const a = Date.now();
        const tx = await audit[fn](...args, await ov());
        const rc = await tx.wait();
        latency.push(Date.now() - a);
        if (kind) gas[kind].push(Number(rc.gasUsed));
        if (AMOY) txs.push({ fn, hash: rc.hash, gas: Number(rc.gasUsed), block: rc.blockNumber });
        return rc;
    }
    async function reverts(fn, args) {
        try { await audit[fn].staticCall(...args); return null; } catch (e) { return (e.shortMessage || e.message).slice(0, 80); }
    }

    const recv = fork(path.join(__dirname, "recv.js"));
    const pending = new Map(); let nextId = 0;
    const agentPkHex = await new Promise(res => recv.once("message", m => res(m.pk)));
    const agentPk = L.pubFromRaw(Buffer.from(agentPkHex, "hex"));
    recv.on("message", m => { if (m.type === "forward" || m.type === "refused") { pending.get(m.id)(m); pending.delete(m.id); } });
    // gateway sends the delivery with the rule descriptor it claims
    const deliver = (d, s) => new Promise(res => { const id = nextId++; pending.set(id, res);
        recv.send({ type: "deliver", id, delivery: d, rule: { rc: s.rc, pkU: s.pkU, tau: s.taskId, sigmaU: s.sigmaU } }); });
    // middleware: accept only if rho verifies and v_c matches the received bytes
    async function middleware(m) {
        if (!m.rho || !L.verify(agentPk, L.receiptMsg(m.rc, m.vc, m.nonce), Buffer.from(m.rho, "hex"))) return { ok: false, why: "receipt" };
        let d; try { d = JSON.parse(m.payload); } catch { return { ok: false, why: "parse" }; }
        if (L.canonical(d) !== m.payload) return { ok: false, why: "canonical" };
        if ((await L.vcOf(d)) !== m.vc) return { ok: false, why: "vc" };
        return { ok: true };
    }

    const users = [];
    for (const run of fs.readdirSync(PROFILES).sort())
        for (const f of fs.readdirSync(path.join(PROFILES, run)).sort())
            users.push({ id: `${run}/${f}`, U: L.encodeProfile(JSON.parse(fs.readFileSync(path.join(PROFILES, run, f)))), kp: L.keypair() });
    const registry = new Set(users.map(u => u.kp.pkHex));
    recv.send({ type: "registry", pks: [...registry] });
    const setups = new Map();   // `${user}|${scenario}` -> { rule, blindR, rc, taskId }
    async function setup(u, scen, rule = L.scenarioRule(scen), signer = u.kp, claimPk = u.kp.pkRaw, tag = "", B = BIG) {
        const key = `${u.id}|${scen}|${tag}`;
        if (setups.has(key)) return setups.get(key);
        const blindR = L.randomFieldElement();
        const probe = await L.buildInput(L.CFG, { U: u.U, S: [], P: [] }, rule, { blindR, nonce: 1n, blindV: 1n });
        const taskId = L.taskDescriptor(`${scen}:${u.id}${tag}`, B);
        const sig = L.sign(signer.privateKey, L.setupMsg(probe.rc, claimPk, taskId));
        await send("commitRule", [ethers.toBeHex(BigInt(probe.rc), 32), hex(claimPk), taskId, hex(sig)], "commitRule");
        const s = { rule, blindR, rc: probe.rc, taskId, pkU: Buffer.from(claimPk).toString("hex"), sigmaU: sig.toString("hex") };
        setups.set(key, s);
        return s;
    }
    async function request(u, s, opts = {}) {
        const input = await L.buildInput(L.CFG, { U: u.U, S: [], P: [] }, s.rule, { blindR: s.blindR, ...opts });
        const pr = await L.prove(input);
        return { input, pr, delivery: L.deliveryFromInput(input) };
    }
    const submitArgs = (c, rhoHex) => [c.pA, c.pB, c.pC, c.pub, "0x" + rhoHex];
    const tags = new Map();     // nonce -> experiment tag
    const count = {};
    const inc = (k, by = 1) => (count[k] = (count[k] || 0) + by);
    const honestKept = [];

    // A2: honest records
    const pairs = [];
    for (const u of users) for (const sc of L.SCENARIOS) pairs.push([u, sc]);
    const amoyPairs = [];
    for (let i = 0; i < N.a2; i++) {
        // Amoy: 4 rules, 4 requests each; local: one request per (profile, scenario)
        const [u, sc] = AMOY ? (amoyPairs[i % 4] ||= pairs.splice(Math.floor(rnd() * pairs.length), 1)[0])
                             : pairs.splice(Math.floor(rnd() * pairs.length), 1)[0];
        const s = await setup(u, sc);
        const { pr, delivery } = await request(u, s);
        const fwd = await deliver(delivery, s);
        if ((await middleware(fwd)).ok) inc("a2_middleware_ok");
        await send("submitProof", submitArgs(pr.call, fwd.rho), "submitProof");
        tags.set(BigInt(delivery.nonce_t).toString(), "a2");
        honestKept.push({ u, s, call: pr.call, rho: fwd.rho, fwd });
        if (i % 50 === 0) console.log(`A2 ${i}/${N.a2}`);
    }

    // A1: rule tampering
    const flip = rule => {   // R': release one blocked, non-condition field
        const condF = new Set(rule.conds.map(c => c.field));
        const blocked = rule.select.map((v, i) => i).filter(i => !rule.select[i] && !condF.has(i));
        const j = pick(blocked); const sel = rule.select.slice(); sel[j] = 1;
        return { ...rule, select: sel };
    };
    for (let i = 0; i < N.a1a; i++) {   // A1(a): R' re-signed by the gateway
        const h = pick(honestKept); const attacker = L.keypair();
        const claim = i % 2 ? h.u.kp.pkRaw : attacker.pkRaw;   // victim's pk or own pk
        const s2 = await setup(h.u, h.s.taskId.split(":")[0], flip(h.s.rule), attacker, claim, `#a1a${i}`);
        const { pr, delivery } = await request(h.u, s2);
        const fwd = await deliver(delivery, s2);
        if (fwd.type === "refused") inc("a1a_recv_refused");
        // gateway logs it anyway with a self-signed receipt
        const rho = fwd.rho || L.sign(attacker.privateKey, L.receiptMsg(s2.rc, await L.vcOf(delivery), delivery.nonce_t)).toString("hex");
        await send("submitProof", submitArgs(pr.call, rho), "submitProof");
        inc("a1a_chain_accepted");
        tags.set(BigInt(delivery.nonce_t).toString(), "a1a");
    }
    for (let i = 0; i < N.a1b; i++) {   // A1(b): prove under R' against the original r_c
        const h = pick(honestKept); const r2 = flip(h.s.rule);
        const inp = await L.buildInput(L.CFG, { U: h.u.U, S: [], P: [] }, r2, { blindR: h.s.blindR });
        inp.rc = h.s.rc;
        let proved = true;
        try { await L.prove(inp); } catch { proved = false; }
        if (!proved) inc("a1b_witness_rejected");
        // valid proof for R' relabelled with the original r_c
        const ok = await L.prove(await L.buildInput(L.CFG, { U: h.u.U, S: [], P: [] }, r2, { blindR: h.s.blindR }));
        const call = { ...ok.call, pub: [ethers.toBeHex(BigInt(h.s.rc), 32), ok.call.pub[1], ok.call.pub[2]] };
        const why = await reverts("submitProof", submitArgs(call, h.rho));
        if (why) inc("a1b_chain_rejected");
        if (AMOY && why) txs.push({ fn: "submitProof(staticCall, A1b)", revert: why });
    }

    // A3: policy deviation (prove V, deliver V')
    const mutate = (d, k) => {
        const m = JSON.parse(JSON.stringify(d));
        // k distinct released values or condition bits
        const vIdx = m.V.map((v, i) => i).filter(i => m.V[i] !== "0").map(i => ["V", i]);
        const cIdx = m.condResults.map((v, i) => ["C", i]);
        for (let j = 0; j < k; j++) {
            const pool = vIdx.length && rnd() < 0.7 ? vIdx : (cIdx.length ? cIdx : vIdx);
            const [t, i] = pool.splice(Math.floor(rnd() * pool.length), 1)[0];
            if (t === "V") m.V[i] = (BigInt(m.V[i]) + 1n + BigInt(Math.floor(rnd() * 1000))).toString();
            else m.condResults[i] = m.condResults[i] === "1" ? "0" : "1";
        }
        if (L.canonical(m) === L.canonical(d)) throw new Error("mutation produced an identical delivery");
        return m;
    };
    for (let i = 0; i < N.a3; i++) {
        const h = pick(honestKept);
        const { pr, delivery } = await request(h.u, h.s);
        const fwd = await deliver(mutate(delivery, 1 + (i % 3)), h.s);
        if ((await middleware(fwd)).ok) inc("a3_middleware_ok");
        await send("submitProof", submitArgs(pr.call, fwd.rho), "submitProof");
        inc("a3_chain_accepted");
        tags.set(BigInt(delivery.nonce_t).toString(), "a3");
        if (i % 100 === 0) console.log(`A3 ${i}/${N.a3}`);
    }

    // E7: Recv bypass
    const attacker = L.keypair();
    for (let i = 0; i < N.bypass; i++) {
        const h = pick(honestKept);
        const { pr, delivery } = await request(h.u, h.s);
        const payload = L.canonical(delivery); const vc = await L.vcOf(delivery);
        const variant = i % 3;
        const rho = variant === 0 ? "00".repeat(64)
            : variant === 1 ? L.sign(attacker.privateKey, L.receiptMsg(h.s.rc, vc, delivery.nonce_t)).toString("hex")
            : pick(honestKept).rho;    // receipt from another delivery
        const mw = await middleware({ payload, rc: h.s.rc, vc, nonce: delivery.nonce_t, rho });
        if (!mw.ok) inc("bypass_middleware_rejected");
        await send("submitProof", submitArgs(pr.call, rho), "submitProof");
        tags.set(BigInt(delivery.nonce_t).toString(), "bypass");
    }
    // E7: payload substituted between Recv and the agent
    for (let i = 0; i < N.subst; i++) {
        const h = pick(honestKept);
        const fwd = h.fwd;
        const sub = L.canonical(mutate(JSON.parse(fwd.payload), 1 + (i % 3)));
        const variant = i % 2;
        const msg = variant === 0 ? { ...fwd, payload: sub }                                   // keep signed v_c
                                  : { ...fwd, payload: sub, vc: await L.vcOf(JSON.parse(sub)) }; // recompute v_c
        const mw = await middleware(msg);
        if (!mw.ok) { inc("subst_middleware_rejected"); inc(`subst_rejected_by_${mw.why}`); }
    }

    // replay
    for (let i = 0; i < N.replay; i++) {
        const h = pick(honestKept);
        if (await reverts("submitProof", submitArgs(h.call, h.rho))) inc("replay_same_nonce_rejected");
        const { pr, delivery } = await request(h.u, h.s);       // fresh proof, stale receipt
        await send("submitProof", submitArgs(pr.call, h.rho), "submitProof");
        tags.set(BigInt(delivery.nonce_t).toString(), "replay_rho");
    }

    // E6: query budget, ATTEMPTS deliveries per rule with B = BUDGET
    for (let i = 0; i < N.budget; i++) {
        const [u, sc] = pairs.splice(Math.floor(rnd() * pairs.length), 1)[0];
        const s = await setup(u, sc, L.scenarioRule(sc), u.kp, u.kp.pkRaw, "#bud", BUDGET);
        for (let j = 0; j < ATTEMPTS; j++) {
            const { pr, delivery } = await request(u, s);
            const fwd = await deliver(delivery, s);
            if (fwd.type === "refused") { inc(`budget_recv_refused_${fwd.why}`); continue; }
            inc("budget_issued");
            await send("submitProof", submitArgs(pr.call, fwd.rho), "submitProof");
            tags.set(BigInt(delivery.nonce_t).toString(), "budget_ok");
        }
        // over-budget receipt obtained under another rule of the same user
        const other = await setup(u, sc, L.scenarioRule(sc), u.kp, u.kp.pkRaw, "#bud_other");
        const { pr, delivery } = await request(u, s);
        const fwd = await deliver(delivery, other);
        if (fwd.type === "forward") inc("budget_lie_receipt_issued");
        await send("submitProof", submitArgs(pr.call, fwd.rho), "submitProof");
        tags.set(BigInt(delivery.nonce_t).toString(), "budget_lie");
        if (i % 20 === 0) console.log(`budget ${i}/${N.budget}`);
    }

    // auditor: chain data and public keys only
    async function logs(ev) {
        const out = []; const end = await prov.getBlockNumber();
        let step = AMOY ? 10 : 1e9;
        for (let b = fromBlock; b <= end; b += step) out.push(...await audit.queryFilter(ev, b, Math.min(end, b + step - 1)));
        return out;
    }
    const ruleLogs = await logs(audit.filters.RuleCommitted());
    const rules = new Map(ruleLogs.map(e => [BigInt(e.args.rc).toString(),
        { pkU: e.args.pkU.slice(2), taskId: e.args.taskId, sigmaU: e.args.sigmaU.slice(2) }]));
    const proofLogs = await logs(audit.filters.ProofSubmitted());
    const records = [];
    for (const e of proofLogs) {
        const tx = await prov.getTransaction(e.transactionHash);
        const p = audit.interface.parseTransaction({ data: tx.data });
        records.push({ pA: p.args[0], pB: p.args[1], pC: p.args[2], pub: p.args[3].map(String), rho: p.args[4] });
    }
    const verdicts = await L.audit(rules, records, registry, agentPk);
    const byTag = {};
    records.forEach((r, i) => {
        const t = tags.get(BigInt(r.pub[2]).toString()) || "unknown";
        byTag[t] = byTag[t] || { n: 0, accepted: 0, fail: {} };
        byTag[t].n++; if (verdicts[i].accepted) byTag[t].accepted++;
        for (const k of ["rule", "sigma", "proof", "receipt", "fresh", "budget"]) if (!verdicts[i][k]) byTag[t].fail[k] = (byTag[t].fail[k] || 0) + 1;
    });
    // A1(c): altered copies of honest records, audited off-chain
    let a1c = 0;
    for (let i = 0; i < N.a1c; i++) {
        const j = verdicts.findIndex((v, k) => v.accepted && tags.get(BigInt(records[k].pub[2]).toString()) === "a2" && rnd() < 0.2);
        const r = records[j < 0 ? 0 : j];
        const f = { ...r, pub: r.pub.slice() };
        const rules2 = new Map(rules);
        const v = i % 4;
        if (v === 0) f.pub[1] = (BigInt(f.pub[1]) + 1n).toString();                       // altered v_c
        else if (v === 1) f.rho = "0x" + L.sign(attacker.privateKey, L.receiptMsg(f.pub[0], f.pub[1], f.pub[2])).toString("hex");
        else if (v === 2) { const rr = rules2.get(BigInt(f.pub[0]).toString());          // replaced sigma_U
            rules2.set(BigInt(f.pub[0]).toString(), { ...rr, sigmaU: L.sign(attacker.privateKey, Buffer.from("x")).toString("hex") }); }
        else f.pub[0] = (BigInt(f.pub[0]) + 1n).toString();                               // altered r_c
        const [res] = await L.audit(rules2, [f], registry, agentPk);
        if (!res.accepted) a1c++;
    }
    count.a1c_rejected = a1c;

    recv.kill();
    const stat = xs => xs.length ? { n: xs.length, min: Math.min(...xs), median: xs.slice().sort((a, b) => a - b)[xs.length >> 1], max: Math.max(...xs) } : null;
    const result = {
        network: NET, chainId: Number((await prov.getNetwork()).chainId),
        deployment: JSON.parse(fs.readFileSync(DEPLOY)), N, count, audit: byTag,
        gas: { deploy: gas.deploy, commitRule: stat(gas.commitRule), submitProof: stat(gas.submitProof) },
        latency_ms: stat(latency), fee: AMOY ? await prov.getFeeData().then(f => ({ gasPrice: String(f.gasPrice) })) : null,
        txs: AMOY ? txs : undefined, minutes: (Date.now() - t0) / 60000,
    };
    fs.writeFileSync(OUT, JSON.stringify(result, (k, v) => (typeof v === "bigint" ? v.toString() : v), 2));
    // public inputs for rq1/reaudit.js
    fs.writeFileSync(path.join(__dirname, `public_${NET}.json`), JSON.stringify({
        audit: result.deployment.audit, fromBlock, agentPk: agentPkHex, registry: [...registry], vkey: L.VKEY }, null, 1));
    console.log(JSON.stringify({ count, audit: byTag, gas: result.gas, latency: result.latency_ms }, null, 1));
    process.exit(0);
}

main().catch(e => { console.error(e); process.exit(1); });
