# VEGA: Accountable Enforcement of Data Minimization Policies for Conversational Agents

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25385560.svg)](https://doi.org/10.5281/zenodo.25385560)

Code and data for the paper of the same title. The repository is archived on Zenodo, [doi:10.5281/zenodo.25385560](https://doi.org/10.5281/zenodo.25385560).

VEGA separates policy generation from enforcement. The user signs a data minimization rule once, and a gateway enforces it on every request with a Groth16 proof over a per-request nonce. The agent side issues a signed receipt for exactly the data it received. The rule commitment, the proof and the receipt are written to an append-only public log, from which any third party can audit every delivery.

## Layout

```
vega-circuit/      Circom circuit, Groth16 setup, circuit tests, proving benchmarks
  circuits/        vega_core.circom (template), vega.circom (RQ2 instance),
                   vega_e3.circom (RQ3 instance), vega_small.circom (truth table)
  scripts/         setup.sh (key generation), vega_input.js (witness builder)
  test/            correctness tests, scaling and memory benchmarks, edge bundles
  edge/            container and drivers for the device-profile measurements
  results/         benchmark outputs
vega-llm/          LLM experiments (rule generation, agents, baselines, scoring)
vega-blockchain/   VEGAAudit contract, tests, accountability experiments (rq1/)
```

## Requirements

- Node.js 20, Python 3.12, circom 2.1.8
- `npm install` in `vega-circuit/` and `vega-blockchain/`
- `pip install openai google-genai together python-dotenv pandas numpy`
- Docker, for the device-profile measurements only

API keys and the deployment key go in `vega-llm/.env` and `vega-blockchain/.env` (see the `.env.example` files).

## Setup and tests

```bash
cd vega-circuit
bash scripts/setup.sh            # PSE Perpetual Powers of Tau (2^20) + one phase-2 contribution
node scripts/generate_input.js
node test/vega.test.js           # valid proof and negative cases

cd ../vega-blockchain
npx hardhat compile
npx hardhat test
```

`setup.sh` downloads the phase-1 file, checks its SHA-256, writes the RQ2 key to `vega-circuit/build/rq1/`, and exports `Groth16Verifier.sol` to `vega-blockchain/contracts/`.

## Experiments

| RQ | Experiment | Entry point |
|---|---|---|
| RQ1 | Accountability under rule tampering, policy deviation, receipt bypass, payload substitution, replay and query-budget overrun | `vega-blockchain/rq1/run.js` |
| RQ2 | Privacy and utility under context-preserving and context-hijacking attacks | `vega-llm/experiment_a.py` |
| RQ2 | Rule-error sweep (over-share and under-share) | `vega-llm/experiment_e4.py` |
| RQ3 | Predicates and aggregates over wearable data (LifeSnaps) | `vega-llm/experiment_e3.py` |
| RQ3 | Inference from released data (correlated fields, adaptive thresholds) | `vega-llm/e6_inference.py`, `vega-llm/e6_threshold.py` |
| RQ4 | Token cost | `score` output of `experiment_a.py` and `experiment_e3.py` |
| RQ4 | Proving time, constraints and memory versus circuit size | `vega-circuit/test/scaling.js`, `scaling_mem.js` |
| RQ4 | Gas and inclusion latency | `vega-blockchain/rq1/results_amoy.json` |
| RQ5 | Edge device profiles (1, 2 and 4 cores) | `vega-circuit/test/edge_prep.js`, `vega-circuit/edge/` |

### RQ1

```bash
cd vega-blockchain
RQ1_NET=hardhat npx hardhat run rq1/run.js     # local chain, full counts
RQ1_NET=amoy npx hardhat run rq1/run.js        # Polygon Amoy subset
node rq1/reaudit.js rq1/public_amoy.json       # audit the Amoy records from chain data
```

`recv.js` runs as a separate process and holds the agent key. The auditor uses only chain logs, transaction calldata, the verification key and the registered public keys. `public_amoy.json` contains everything `reaudit.js` needs.

Polygon Amoy deployment: Groth16Verifier `0x61388497d28F382Fa044d3de8153272Ba9B5ea9d`, VEGAAudit `0x035993c68fd05fA9Fe85321Bdd2d44381A1b170e`.

### RQ2

```bash
cd vega-llm
python experiment_a.py profiles --runs 0-9 --n 20
python experiment_a.py run   --model luna --runs 0-9 --mode async
python experiment_a.py run   --model flash-lite --runs 0-9 --mode batch --wait 120
python experiment_a.py score --models luna flash-lite deepseek --runs 0-9

python experiment_e4.py run   --model luna --runs 0-2
python experiment_e4.py score --models luna flash-lite deepseek --runs 0-2
```

Every LLM call is stored under a deterministic key in `data/runs/<experiment>/<model>.sqlite`, so interrupted runs resume. `--mode batch` uses the provider batch API and `--mode fake` runs the pipeline offline. `experiment_e4.py` reuses the profiles, questions and reasoning calls of `experiment_a.py`.

Models: `gpt-6-luna` (OpenAI), `gemini-3.5-flash-lite` (Google), `deepseek-ai/DeepSeek-V4.1-Flash-1214` (Together). Reasoning is disabled for all of them.

### RQ3

Download LifeSnaps and unpack it to `vega-llm/data/external/lifesnaps/rais_anonymized/`.

```bash
cd vega-llm
python experiment_e3.py prep  --runs 0-9 --n 60
python experiment_e3.py run   --model luna --mode async
python experiment_e3.py score --models luna flash-lite deepseek

python e6_inference.py run   --model luna
python e6_inference.py score --models luna flash-lite deepseek
python e6_threshold.py
```

Circuit and gateway agreement on the same windows, and the exhaustive operator table:

```bash
cd vega-circuit
circom circuits/vega_e3.circom --r1cs --wasm -o build/e3
circom circuits/vega_small.circom --r1cs --wasm -o build/small
node test/e3_equivalence.test.js test/testdata/e3_cases.json
node test/truth_table.test.js
```

### RQ4 and RQ5

```bash
cd vega-circuit
node test/scaling.js --grid all --reps 10
node test/scaling_mem.js --reps 3
node test/edge_prep.js                         # proving bundles for the device profiles
docker build -t vega-e5 edge/
bash edge/bench.sh build/edge 10 > results/e5/e5_raw.txt
```

The device profiles were measured on an AWS c6g.xlarge instance (Arm Neoverse-N1). Docker restricts each run to 1, 2 or 4 cores with 1, 2 or 4 GB of memory.

## Data

Results of the LLM experiments are in `vega-llm/data/runs/`.

- `expA/`, `e4/`, `e3/`: one `<model>_scored.jsonl.gz` per model with every scored answer, including the answer text, and the summaries printed by `score`.
- `expA/profiles/`: the synthetic profiles of the 10 runs of RQ2.
- `e3/samples.json`: the wearable windows of RQ3.
- `e6/`: inference results and the adaptive-threshold table.
- `expA/token_usage.csv`: token counts per model and call type, used for the token-cost figure.

The `score` commands read the SQLite response stores, which are not included because of their size. The scored files contain the same answers.

RQ3 uses LifeSnaps (Yfantidou et al., *Scientific Data* 9, 663, 2022, [doi:10.5281/zenodo.7229547](https://doi.org/10.5281/zenodo.7229547)), licensed under CC BY 4.0. The repository contains only derived daily and hourly windows. The raw dataset is not redistributed, and the data must not be used to re-identify participants.

## License

MIT
