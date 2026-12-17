# Reproducing the 100-project agent evaluation

Read the [protocol](DESIGN_zh.md) and [results](../../reports/agents100/RESULTS_zh.md). Run commands from the repository root in a Linux environment with this project installed. The evaluation uses only the frozen catalog, its manifest, and the Zurich weather archive. No training, private solver tables, saved certificates or hosted model service are needed.

## Review saved decisions without a GPU

Extract the evaluator archive into `build/agents100/`. Keep that directory away from subjects and other evaluation workspaces. It contains model programs, plans, physical results and the final verification evidence. Analysis and final receipt verification do not execute generated Python. The directories `run` and `seeded` refer to the main and exploratory experiments.

```bash
python -m pip install -e '.[dev]'
export OPENBLAS_NUM_THREADS=1
folder=build/agents100
python experiments/agents100/analyze.py --run "$folder/run" --dest build/reanalysis
python experiments/agents100/analyze.py --run "$folder/seeded" --dest build/reanalysis/seeded
cmp build/reanalysis/summary.json reports/agents100/summary.json
cmp build/reanalysis/seeded/summary.json reports/agents100/seeded/summary.json
python experiments/agents100/recheck.py --run "$folder/run" --out build/check-main
python experiments/agents100/recheck.py --run "$folder/seeded" --out build/check-seeded
python -m pytest -q
# Optional, with Matplotlib 3.10.9
python experiments/agents100/plot.py --dest build/reanalysis
```

The analyzer rebuilds prompts and checks their hashes, common first submissions, static receipts, duplicate plans and pass conditions. Each CSV has one row per project or one per decision. The shared draft occurs once in the trial log, so 1,000 rows cover 1,100 mode-specific submissions. The supplementary table includes 100 fixed plans and 800 sampled outputs. Arm totals in summary.json include the common first step in each branch. Use accounting for unduplicated totals. The gap is blank for unscorable designs. ERROR denotes a program or output error, BUDGET includes land excess, and FAIL means that the solver rejected a legal plan.

The final check stages a clean root, verifies each expressible submission via the public verifier, compares the raw numerical results, and hashes the saved evidence. Compare case status maps and numerical results across replays. Zip metadata, run IDs and file timestamps can change.

## Re-run inference or check every program

Use a disposable isolated Linux worker, Python 3.10.16 and libseccomp.so.2. Executing generated programs requires a launcher with chroot, setuid and setgid privileges inside the worker. The runner drops privileges before executing generated code and applies syscall and resource limits. Do not run untrusted archives on a shared host. Use the model and binary from the provenance below. The shell launcher verifies the GGUF digest. Supply absolute paths in the first two arguments. Start the model servers in a separate terminal and wait for readiness on each loopback port.

```bash
export REPLICAS=8
bash experiments/agents100/serve.sh /path/to/llama-bin /path/to/Qwen3.6-35B-A3B-Q8_0.gguf /tmp/agent-logs
```

```bash
export OPENBLAS_NUM_THREADS=1
out=build/new-eval
python experiments/agents100/run.py --out "$out/run" --replicas 8
python experiments/agents100/seeded.py --primary "$out/run" --out "$out/seeded" --replicas 8
# Stop the launcher with Ctrl-C in its own terminal after both runs.
# Optional, restricted to locally generated or trusted records. Re-executes saved programs.
for name in run seeded; do
    python experiments/agents100/audit_trace.py --run "$out/$name" --out "$out/audit-$name.json"
done
```

Use a fresh destination for a new sample. Reusing the same destination resumes from saved prompts with matching configuration. Smaller installations can reduce both REPLICAS and --replicas. The original run used eight L20X GPUs, 13 in-flight requests per server, 16 slots with 12,288 tokens each, and 16 simulation workers. The server was llama.cpp revision `0f8f3d7`, with reasoning disabled, greedy decoding and seed 42. Changes in hardware, kernels, batching and CPU limits can change newly generated trajectories. Exact replay of archived decisions is a separate check.

Weights came from `unsloth/Qwen3.6-35B-A3B-GGUF`, revision `a483e9e6cbd595906af30beda3187c2663a1118c`, file `Qwen3.6-35B-A3B-Q8_0.gguf`, SHA-256 `d1a395809f65a43a13ad119eb4e7acdef1ac6d68120f39902c8ab96e72794a59`. The server binary and model weights are not part of the archive.
