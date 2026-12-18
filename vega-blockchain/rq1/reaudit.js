// Re-run the audit of a deployment from public data only:
//   node rq1/reaudit.js rq1/public_amoy.json
const fs = require("fs");
const path = require("path");
const snarkjs = require("snarkjs");
const { ethers } = require("ethers");
require("dotenv").config({ quiet: true });
const L = require("./lib");

(async () => {
    const pub = JSON.parse(fs.readFileSync(process.argv[2] || path.join(__dirname, "public_amoy.json")));
    const rpc = process.env.AMOY_RPC || `https://polygon-amoy.g.alchemy.com/v2/${process.env.ALCHEMY_KEY}`;
    const prov = new ethers.JsonRpcProvider(rpc, 80002, { staticNetwork: true });
    const abi = require("../artifacts/contracts/VEGAAudit.sol/VEGAAudit.json").abi;
    const audit = new ethers.Contract(pub.audit, abi, prov);
    const end = await prov.getBlockNumber();
    const logs = async ev => {
        const out = [];
        for (let b = pub.fromBlock; b <= end; b += 10) out.push(...await audit.queryFilter(ev, b, Math.min(end, b + 9)));
        return out;
    };
    const rules = new Map((await logs(audit.filters.RuleCommitted())).map(e =>
        [BigInt(e.args.rc).toString(), { pkU: e.args.pkU.slice(2), taskId: e.args.taskId, sigmaU: e.args.sigmaU.slice(2) }]));
    const records = [];
    for (const e of await logs(audit.filters.ProofSubmitted())) {
        const p = audit.interface.parseTransaction({ data: (await prov.getTransaction(e.transactionHash)).data });
        records.push({ pA: p.args[0], pB: p.args[1], pC: p.args[2], pub: p.args[3].map(String), rho: p.args[4], tx: e.transactionHash });
    }
    const agentPk = L.pubFromRaw(Buffer.from(pub.agentPk, "hex"));
    const verdicts = await L.audit(rules, records, new Set(pub.registry), agentPk, pub.vkey);
    verdicts.forEach((v, i) => console.log(records[i].tx, v.accepted ? "accepted" :
        "rejected: " + Object.keys(v).filter(k => k !== "accepted" && !v[k]).join(",")));
    console.log(`${verdicts.filter(v => v.accepted).length}/${verdicts.length} accepted, ${rules.size} rules`);
    process.exit(0);
})();
