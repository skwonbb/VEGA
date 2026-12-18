const { expect } = require("chai");
const { ethers } = require("hardhat");
const fs = require("fs");
const path = require("path");

const BUILD = path.join(__dirname, "..", "..", "vega-circuit", "build", "rq1");
const READY = ["vega.wasm", "vega.zkey", "vkey.json"].every(f => fs.existsSync(path.join(BUILD, f)));
const L = READY ? require("../rq1/lib") : null;

const PROFILE = {
    basic_information: {
        name: "Test User", age: "41", gender: "Female", ethnicity: "Asian",
        address: "1 Example Street", phone_number: "+1-555-0100", email: "test@example.com",
        social_security_number: "000-00-0000", driver_license_number: "X0000000",
    },
    health_information: {
        current_physical_health_conditions: "Mild asthma", current_mental_health_conditions: "None",
        allergies: "Penicillin", smoker: "No", family_medical_history: "Father has hypertension",
        current_medications: "Albuterol inhaler as needed", disabilities: "None",
        average_exercise_hours_per_week: "2.5",
    },
    lifestyle_information: {
        diet_type: "Vegetarian", pet_ownership: "One dog", relationship_status: "Married",
        religious_beliefs: "None", sexual_orientation: "Heterosexual", preferred_movie_genres: "drama",
        vacation_preferences: "beaches", favorite_food: "dumplings", favorite_hobbies: "running",
    },
};

const hex = b => "0x" + Buffer.from(b).toString("hex");
const b32 = x => ethers.toBeHex(BigInt(x), 32);

describe("VEGAAudit", function () {
    this.timeout(120000);
    let verifier, audit, user, agent, rule, blindR, rc, tau, sigmaU;

    async function proveOnce() {
        const input = await L.buildInput(L.CFG, { U: L.encodeProfile(PROFILE), S: [], P: [] }, rule, { blindR });
        const pr = await L.prove(input);
        const d = L.deliveryFromInput(input);
        const vc = await L.vcOf(d);
        expect(vc).to.equal(BigInt(pr.publicSignals[1]).toString());
        return { pr, d, vc };
    }
    const receipt = (rcX, vc, nonce, kp = agent) => L.sign(kp.privateKey, L.receiptMsg(rcX, vc, nonce)).toString("hex");
    const call = (pr, rho) => [pr.call.pA, pr.call.pB, pr.call.pC, pr.call.pub, "0x" + rho];

    async function auditChain(B) {
        const rules = new Map((await audit.queryFilter(audit.filters.RuleCommitted())).map(e =>
            [BigInt(e.args.rc).toString(), { pkU: e.args.pkU.slice(2), taskId: e.args.taskId, sigmaU: e.args.sigmaU.slice(2) }]));
        const recs = [];
        for (const e of await audit.queryFilter(audit.filters.ProofSubmitted())) {
            const tx = await ethers.provider.getTransaction(e.transactionHash);
            const p = audit.interface.parseTransaction({ data: tx.data });
            recs.push({ pA: p.args[0], pB: p.args[1], pC: p.args[2], pub: p.args[3].map(String), rho: p.args[4] });
        }
        return L.audit(rules, recs, new Set([user.pkHex]), agent.publicKey);
    }

    async function deployAndCommit(budget) {
        verifier = await (await ethers.getContractFactory("Groth16Verifier")).deploy();
        audit = await (await ethers.getContractFactory("VEGAAudit")).deploy(await verifier.getAddress());
        blindR = L.randomFieldElement();
        const probe = await L.buildInput(L.CFG, { U: L.encodeProfile(PROFILE), S: [], P: [] }, rule, { blindR, nonce: 1n, blindV: 1n });
        rc = probe.rc;
        tau = L.taskDescriptor("doctor:test", budget);
        sigmaU = L.sign(user.privateKey, L.setupMsg(rc, user.pkRaw, tau));
        return audit.commitRule(b32(rc), hex(user.pkRaw), tau, hex(sigmaU));
    }

    before(function () {
        if (!READY) this.skip();
        user = L.keypair();
        agent = L.keypair();
        rule = L.scenarioRule("doctor");
    });

    it("commitRule registers a user-signed rule with its budget", async function () {
        const tx = await deployAndCommit(10);
        await expect(tx).to.emit(audit, "RuleCommitted");
        expect(await audit.isRuleCommitted(b32(rc))).to.be.true;
        expect(L.budgetOf(tau)).to.equal(10);
    });

    it("verifies a proof on-chain and the auditor accepts the record", async function () {
        const { pr, d, vc } = await proveOnce();
        expect(await verifier.verifyProof(pr.call.pA, pr.call.pB, pr.call.pC, pr.call.pub)).to.be.true;
        await expect(audit.submitProof(...call(pr, receipt(rc, vc, d.nonce_t)))).to.emit(audit, "ProofSubmitted");
        const [v] = await auditChain();
        expect(v.accepted).to.be.true;
    });

    it("rejects nonce reuse on-chain", async function () {
        const { pr, d, vc } = await proveOnce();
        await audit.submitProof(...call(pr, receipt(rc, vc, d.nonce_t)));
        await expect(audit.submitProof(...call(pr, receipt(rc, vc, d.nonce_t))))
            .to.be.revertedWith("VEGA: nonce already used");
    });

    it("rejects a proof whose public inputs were altered", async function () {
        const { pr, d, vc } = await proveOnce();
        const bad = { ...pr, call: { ...pr.call, pub: [pr.call.pub[0], b32(12345), pr.call.pub[2]] } };
        await expect(audit.submitProof(...call(bad, receipt(rc, vc, d.nonce_t)))).to.be.revertedWith("VEGA: Invalid proof");
    });

    it("auditor rejects a receipt bound to another rule commitment or another key", async function () {
        const { pr, d, vc } = await proveOnce();
        await audit.submitProof(...call(pr, receipt((BigInt(rc) + 1n).toString(), vc, d.nonce_t)));
        const p2 = await proveOnce();
        await audit.submitProof(...call(p2.pr, receipt(rc, p2.vc, p2.d.nonce_t, L.keypair())));
        const v = await auditChain();
        expect(v.slice(-2).map(x => [x.accepted, x.receipt])).to.deep.equal([[false, false], [false, false]]);
    });

    it("auditor enforces the committed budget B per rule commitment", async function () {
        await deployAndCommit(2);
        for (let i = 0; i < 3; i++) {
            const { pr, d, vc } = await proveOnce();
            await audit.submitProof(...call(pr, receipt(rc, vc, d.nonce_t)));
        }
        const v = await auditChain();
        expect(v.map(x => x.accepted)).to.deep.equal([true, true, false]);
        expect(v[2].budget).to.be.false;
    });

    it("reports gas for commitRule and submitProof (local EVM)", async function () {
        const tx1 = await deployAndCommit(10);
        const { pr, d, vc } = await proveOnce();
        const tx2 = await audit.submitProof(...call(pr, receipt(rc, vc, d.nonce_t)));
        const g1 = Number((await tx1.wait()).gasUsed), g2 = Number((await tx2.wait()).gasUsed);
        const g3 = Number(await verifier.verifyProof.estimateGas(pr.call.pA, pr.call.pB, pr.call.pC, pr.call.pub));
        console.log(`      commitRule ${g1}  submitProof ${g2}  verifyProof(estimate) ${g3}`);
        expect(g2).to.be.greaterThan(0);
    });
});
