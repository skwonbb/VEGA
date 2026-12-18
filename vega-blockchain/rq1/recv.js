// Recv: agent-side receipt process. sk_A stays in this process.
// Checks sigma_U and the budget B, recomputes v_c over the canonical bytes,
// signs rho and forwards the same bytes.

const { keypair, canonical, vcOf, receiptMsg, setupMsg, budgetOf, pubFromRaw, sign, verify } = require("./lib");

const kp = keypair();
let registry = new Set();
const used = new Map();
process.send({ type: "ready", pk: kp.pkHex });

process.on("message", async (m) => {
    if (m.type === "registry") { registry = new Set(m.pks); return; }
    if (m.type !== "deliver") return;
    const { rc, pkU, tau, sigmaU } = m.rule;
    const ok = registry.has(pkU) && verify(pubFromRaw(Buffer.from(pkU, "hex")),
        setupMsg(rc, Buffer.from(pkU, "hex"), tau), Buffer.from(sigmaU, "hex"));
    if (!ok) return process.send({ type: "refused", id: m.id, why: "rule" });
    const B = budgetOf(tau), n = used.get(rc) || 0;
    if (B === null || n >= B) return process.send({ type: "refused", id: m.id, why: "budget" });
    used.set(rc, n + 1);
    const payload = canonical(m.delivery);
    const vc = await vcOf(JSON.parse(payload));
    const rho = sign(kp.privateKey, receiptMsg(rc, vc, m.delivery.nonce_t)).toString("hex");
    process.send({ type: "forward", id: m.id, payload, rc, vc, nonce: m.delivery.nonce_t, rho });
});
