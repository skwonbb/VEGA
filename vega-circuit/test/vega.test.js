const snarkjs = require("snarkjs");
const fs = require("fs");
const path = require("path");

const WASM_PATH = path.join(__dirname, "..", "build", "rq1", "vega.wasm");
const ZKEY_PATH = path.join(__dirname, "..", "build", "rq1", "vega.zkey");
const VKEY_PATH = path.join(__dirname, "..", "build", "rq1", "vkey.json");

const INPUT       = path.join(__dirname, "..", "input", "input.json");
const INPUT_BAD_V = path.join(__dirname, "..", "input", "input_invalid_V.json");
const INPUT_BAD_P = path.join(__dirname, "..", "input", "input_invalid_pred.json");
const INPUT_BAD_O = path.join(__dirname, "..", "input", "input_invalid_op.json");


async function test1_validProof() {
    console.log("\n=== Test 1: Valid proof (Doctor scenario) ===");

    const input = JSON.parse(fs.readFileSync(INPUT, "utf8"));

    const startTime = Date.now();
    const { proof, publicSignals } = await snarkjs.groth16.fullProve(
        input, WASM_PATH, ZKEY_PATH
    );
    const proveTime = Date.now() - startTime;

    console.log(`Proof generated in ${proveTime}ms`);
    console.log(`Proof size: ${JSON.stringify(proof).length} bytes`);
    console.log(`Public signals: ${publicSignals.length}`);
    console.log(`  rc      = ${publicSignals[0].slice(0, 24)}...`);
    console.log(`  vc      = ${publicSignals[1].slice(0, 24)}...`);
    console.log(`  nonce_t = ${publicSignals[2].slice(0, 24)}...`);

    if (publicSignals[0] !== input.rc) throw new Error("Test 1 FAILED: rc mismatch");
    if (publicSignals[1] !== input.vc) throw new Error("Test 1 FAILED: vc mismatch");
    if (publicSignals[2] !== input.nonce_t) throw new Error("Test 1 FAILED: nonce mismatch");

    const vkey = JSON.parse(fs.readFileSync(VKEY_PATH, "utf8"));
    const verifyStart = Date.now();
    const valid = await snarkjs.groth16.verify(vkey, publicSignals, proof);
    const verifyTime = Date.now() - verifyStart;

    console.log(`Verification: ${valid ? "PASS" : "FAIL"} (${verifyTime}ms)`);

    if (!valid) throw new Error("Test 1 FAILED: valid proof rejected");
    console.log("Test 1 PASSED");

    return { proveTime, verifyTime, proofSize: JSON.stringify(proof).length };
}


async function test2_predicateDispatch() {
    console.log("\n=== Test 2: Operator dispatch (>, <, !=) ===");

    const input = JSON.parse(fs.readFileSync(INPUT, "utf8"));
    console.log(`Conditions: field=${input.condField} op=${input.condOp}` +
                ` threshold=${input.condThreshold}`);
    console.log(`Expected results: ${input.condResults}`);

    const { proof, publicSignals } = await snarkjs.groth16.fullProve(
        input, WASM_PATH, ZKEY_PATH
    );
    const vkey = JSON.parse(fs.readFileSync(VKEY_PATH, "utf8"));
    const valid = await snarkjs.groth16.verify(vkey, publicSignals, proof);

    if (!valid) throw new Error("Test 2 FAILED");
    console.log("Test 2 PASSED");
}


async function test3_tamperedV() {
    console.log("\n=== Test 3: Blocked field in committed output ===");

    const input = JSON.parse(fs.readFileSync(INPUT_BAD_V, "utf8"));

    try {
        await snarkjs.groth16.fullProve(input, WASM_PATH, ZKEY_PATH);
        throw new Error("Test 3 FAILED: should have rejected tampered V");
    } catch (e) {
        if (e.message.includes("FAILED")) throw e;
        console.log(`Proof generation correctly failed: ${e.message.substring(0, 100)}`);
        console.log("Test 3 PASSED");
    }
}


async function test4_wrongPredicateResult() {
    console.log("\n=== Test 4: Wrong predicate result ===");

    const input = JSON.parse(fs.readFileSync(INPUT_BAD_P, "utf8"));

    try {
        await snarkjs.groth16.fullProve(input, WASM_PATH, ZKEY_PATH);
        throw new Error("Test 4 FAILED: should have rejected wrong predicate");
    } catch (e) {
        if (e.message.includes("FAILED")) throw e;
        console.log(`Proof generation correctly failed: ${e.message.substring(0, 100)}`);
        console.log("Test 4 PASSED");
    }
}


async function test5_operatorSubstitution() {
    console.log("\n=== Test 5: Operator substitution ===");

    const input = JSON.parse(fs.readFileSync(INPUT_BAD_O, "utf8"));

    try {
        await snarkjs.groth16.fullProve(input, WASM_PATH, ZKEY_PATH);
        throw new Error("Test 5 FAILED: operator substitution accepted");
    } catch (e) {
        if (e.message.includes("FAILED")) throw e;
        console.log(`Proof generation correctly failed: ${e.message.substring(0, 100)}`);
        console.log("Test 5 PASSED");
    }
}


// Further negative tests. Each input is committed
// consistently in rc, so rejection comes from the named constraint.
const EXTRA_NEGATIVE = [
    ["input_invalid_op_range.json",    "operator outside {0..6} (one-hot decoding)"],
    ["input_invalid_field_range.json", "field index outside [0, n) (one-hot decoding)"],
    ["input_invalid_condonly.json",    "raw release of a field read by a condition (condition-only)"],
    ["input_invalid_range.json",       "ordered comparison on an operand >= 2^64 (range check)"],
];

async function test6_extraNegative() {
    console.log("\n=== Test 6: Range, one-hot and condition-only constraints ===");
    const control = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "input", "input_control_range.json"), "utf8"));
    await snarkjs.wtns.calculate(control, WASM_PATH, { type: "mem" });
    console.log("  control (in-range operand) accepted");
    for (const [file, what] of EXTRA_NEGATIVE) {
        const input = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "input", file), "utf8"));
        let accepted = true;
        try { await snarkjs.wtns.calculate(input, WASM_PATH, { type: "mem" }); }
        catch (e) { accepted = false; }
        if (accepted) throw new Error(`Test 6 FAILED: accepted ${what}`);
        console.log(`  rejected: ${what}`);
    }
    console.log("Test 6 PASSED");
}


async function runAllTests() {
    console.log("========================================");
    console.log("  VEGA Circuit Tests");
    console.log("========================================");

    try {
        const metrics = await test1_validProof();
        await test2_predicateDispatch();
        await test3_tamperedV();
        await test4_wrongPredicateResult();
        await test5_operatorSubstitution();
        await test6_extraNegative();

        console.log("\n========================================");
        console.log("  ALL TESTS PASSED");
        console.log("========================================");
        console.log(`\nPerformance metrics:`);
        console.log(`  Proof generation: ${metrics.proveTime}ms`);
        console.log(`  Proof verification: ${metrics.verifyTime}ms`);
        console.log(`  Proof size (JSON): ${metrics.proofSize} bytes`);
        process.exit(0);   // snarkjs worker threads keep the event loop alive
    } catch (e) {
        console.error(`\nTEST FAILURE: ${e.message}`);
        process.exit(1);
    }
}

runAllTests();
