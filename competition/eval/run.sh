#!/bin/bash
# Official eval: serve a model with vLLM, extract every document of the synthetic test set, score it with
# invoice_vlm.eval (eval_version 2) and print doc_exact and field accuracy.
#
#   bash competition/eval/run.sh <model id or path> <seed> [<dataset dir or HF dataset repo id>]
#
# Runs from the repo root inside public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.1 on one H200 (80 GB+).
# Downloads only public files (the model, the dataset, pinned pip packages); needs no token and uploads nothing.
# Decoding is greedy (temperature 0). The seed goes to the vLLM engine and with every request; under greedy
# decoding it changes nothing by design, and what differs between seeds is the server's floating-point
# reduction order under concurrent batching, so the spread over seeds measures that run-to-run noise.
set -euo pipefail

MODEL=${1:?usage: run.sh <model> <seed> [<dataset>]}
SEED=${2:?usage: run.sh <model> <seed> [<dataset>]}
DATASET=${3:-${EVAL_DATASET:-competition/eval/data}}
OUT=${EVAL_OUT:-/tmp/invoice-eval}/$(basename "$MODEL")-seed$SEED
PORT=8000
MAX_PIXELS=3211264
CONCURRENCY=32

cd "$(dirname "$0")/../.."
mkdir -p "$OUT"

# The scorer and client live in a venv of their own, so their pins never touch the image's vLLM stack.
if [ ! -x /tmp/invoice-eval-venv/bin/python ]; then
  python -m venv /tmp/invoice-eval-venv
  env -u PYTHONPATH /tmp/invoice-eval-venv/bin/pip install --quiet -r invoice_vlm/requirements-eval.txt huggingface_hub==0.36.0
fi
# The image's PYTHONPATH carries vLLM's own packages, which would shadow the venv's.
py() { PYTHONPATH="$PWD" /tmp/invoice-eval-venv/bin/python "$@"; }

if [ ! -f "$DATASET/labels.jsonl" ]; then
  DATASET=$(py -c "import sys; from huggingface_hub import snapshot_download; print(snapshot_download(sys.argv[1], repo_type='dataset'))" "$DATASET")
fi

vllm serve "$MODEL" --served-model-name eval-model --port $PORT --seed "$SEED" \
  --max-model-len 16384 --limit-mm-per-prompt '{"image": 1}' \
  --mm-processor-kwargs "{\"max_pixels\": $MAX_PIXELS}" --no-enable-log-requests > "$OUT/vllm.log" 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null; wait $SERVER 2>/dev/null || true' EXIT
until curl -sf "http://localhost:$PORT/health" > /dev/null; do
  kill -0 $SERVER 2>/dev/null || { tail -n 40 "$OUT/vllm.log"; exit 1; }
  sleep 5
done

py -m invoice_vlm.score_model --model vllm-local --base-url "http://localhost:$PORT/v1" \
  --prompt invoice_vlm/prompt_v4.txt --seed "$SEED" --concurrency $CONCURRENCY \
  --labels "$DATASET/labels.jsonl" --out "$OUT"

py - "$OUT/eval/metrics.json" "$MODEL" "$SEED" <<'EOF'
import json, sys
m = json.load(open(sys.argv[1]))
h = m["headline"]["metrics"]
de = h["doc_exact"]
print(json.dumps({
    "model": sys.argv[2], "seed": int(sys.argv[3]), "n_docs": m["n_docs"],
    "doc_exact": round(de["value"], 4), "doc_exact_ci95": [round(de["ci_low"], 4), round(de["ci_high"], 4)],
    "field_accuracy": round(h["field_accuracy"]["value"], 4), "json_valid": round(h["json_valid"]["value"], 4),
}))
EOF
