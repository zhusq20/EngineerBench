#!/bin/bash
# Usage: bash serve.sh /path/to/llama-bin /path/to/model.gguf /path/to/logs
set -euo pipefail
bindir=$1
model=$2
out=$3
mkdir -p "$out"
echo "d1a395809f65a43a13ad119eb4e7acdef1ac6d68120f39902c8ab96e72794a59  $model" | sha256sum --check
export LD_LIBRARY_PATH="$bindir:${LD_LIBRARY_PATH:-}"
pids=()
function stop_benchmark_servers() {
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    wait || true
}
trap stop_benchmark_servers EXIT
trap 'exit 0' TERM INT
echo $$ > "$out/launcher.pid"
for device in $(seq 0 "$((${REPLICAS:-8}-1))"); do
    CUDA_VISIBLE_DEVICES=$device "$bindir/llama-server" --model "$model" \
        --host 127.0.0.1 --port "$((28730+device))" --alias qwen36-35b \
        --no-webui --jinja --reasoning off --no-cache-prompt --cache-ram 0 \
        -ngl 99 -np 16 -c 196608 -b 4096 -ub 1024 -fa on -t 4 \
        >"$out/gpu$device.log" 2>&1 &
    pids+=("$!")
done
wait -n
