// Generate the RQ2 circuit input (VEGA(26, 5, 0, 1, 0), doctor scenario)
// and invalid variants for the negative tests in test/vega.test.js.
//
// Usage: node scripts/generate_input.js

const fs = require("fs");
const path = require("path");
const { buildInput, OPS } = require("./vega_input");

const CFG = { nFields: 26, nConditions: 5, nSeries: 0, k: 1, nAgg: 0 };
const OUT = path.join(__dirname, "..", "input");

// Numeric encoding of profile fields (Section V-B).
const U = [
    12345,    // 0  name (hashed string)
    28,       // 1  age
    1,        // 2  gender
    3,        // 3  ethnicity
    67890,    // 4  address
    5551234,  // 5  phone_number
    99887,    // 6  email
    0,        // 7  social_security_number
    0,        // 8  driver_license_number
    5,        // 9  current_physical_health_conditions
    2,        // 10 current_mental_health_conditions
    7,        // 11 allergies
    1,        // 12 smoker
    3,        // 13 family_medical_history
    42,       // 14 current_medications
    0,        // 15 disabilities
    5,        // 16 average_exercise_hours_per_week
    2,        // 17 diet_type
    1,        // 18 pet_ownership
    1,        // 19 relationship_status
    0,        // 20 religious_beliefs
    0,        // 21 sexual_orientation
    4,        // 22 preferred_movie_genres
    8,        // 23 vacation_preferences
    15,       // 24 favorite_food
    3,        // 25 favorite_hobbies
];

// Doctor scenario. Raw release for basic and health fields; age, exercise
// hours and smoker are disclosed only through conditions (select = 0).
const select = [
    1, 0, 1, 1, 1,    // name, age(condition), gender, ethnicity, address
    1, 1, 0, 0,       // phone, email, SSN(no), DL(no)
    1, 1, 1, 0, 1,    // physical, mental, allergies, smoker(condition), family_history
    1, 1, 0,          // medications, disabilities, exercise(condition)
    1, 1, 0, 0, 0,    // diet, pet, relationship(no), religious(no), sexual(no)
    0, 0, 0, 0,       // movies(no), vacation(no), food(no), hobbies(no)
];
const conds = [
    { field: 1,  op: OPS[">="], thr: 18 },   // adult
    { field: 1,  op: OPS["<"],  thr: 65 },   // under 65
    { field: 16, op: OPS[">="], thr: 3 },    // exercises at least 3 h / week
    { field: 12, op: OPS["=="], thr: 1 },    // smoker
    { field: 12, op: OPS["!="], thr: 0 },    // smoker (equality form)
];

function write(name, obj) {
    fs.writeFileSync(path.join(OUT, name), JSON.stringify(obj, null, 2));
    console.log(`  ${name}`);
}

async function main() {
    const rule = { select, conds };
    const input = await buildInput(CFG, { U, S: [], P: [] }, rule);
    write("input.json", input);
    const fixed = { nonce: BigInt(input.nonce_t), blindR: BigInt(input.blind_R),
                    blindV: BigInt(input.blind_V) };

    // T1: release a blocked field (SSN) in the committed output.
    const V = U.map((u, i) => (i === 7 ? 999 : select[i] * u));
    write("input_invalid_V.json", await buildInput(CFG, { U, S: [], P: [] }, rule, { ...fixed, V }));

    // Wrong predicate result.
    const bad = JSON.parse(JSON.stringify(input));
    bad.condResults[0] = input.condResults[0] === "1" ? "0" : "1";
    write("input_invalid_pred.json", bad);

    // Operator substitution after commitment (rc unchanged).
    const sub = JSON.parse(JSON.stringify(input));
    sub.condOp[0] = String(OPS["<"]);
    sub.condResults[0] = U[1] < 18 ? "1" : "0";
    write("input_invalid_op.json", sub);

    // Out-of-range operator / field index, committed consistently in rc.
    const opRange = { select, conds: conds.map((c, j) => (j === 0 ? { ...c, op: 7 } : c)) };
    write("input_invalid_op_range.json",
          await buildInput(CFG, { U, S: [], P: [] }, opRange, { ...fixed, condResults: [0, 1, 1, 1, 1] }));
    const fRange = { select, conds: conds.map((c, j) => (j === 0 ? { ...c, field: 26 } : c)) };
    write("input_invalid_field_range.json",
          await buildInput(CFG, { U, S: [], P: [] }, fRange, { ...fixed, condResults: [0, 1, 1, 1, 1] }));

    // Condition-only violation: age released raw while a condition reads it.
    const sel2 = select.slice(); sel2[1] = 1;
    write("input_invalid_condonly.json",
          await buildInput(CFG, { U, S: [], P: [] }, { select: sel2, conds }, fixed));

    // Ordered comparison on an operand >= 2^64 (hashed string field).
    // (control: the same rule on an in-range value is accepted.)
    const sel3 = select.slice(); sel3[0] = 0;
    const big = { select: sel3, conds: conds.map((c, j) => (j === 0 ? { field: 0, op: OPS[">"], thr: 18 } : c)) };
    write("input_control_range.json",
          await buildInput(CFG, { U, S: [], P: [] }, big, fixed));
    const U2 = U.slice(); U2[0] = (1n << 70n).toString();
    write("input_invalid_range.json",
          await buildInput(CFG, { U: U2, S: [], P: [] }, big, { ...fixed, condResults: [1, 1, 1, 1, 1] }));
}

main().then(() => process.exit(0)).catch(e => { console.error(e); process.exit(1); });
