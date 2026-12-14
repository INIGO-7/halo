# Submission

<!-- One page at most. This file says in words what submission.yaml says in fields, so keep the two in step:
update this file in the same commit as the manifest, and state no number here that the manifest does not hold. -->

## Track

- Track: ft-hf
- Model: Qwen/Qwen3.5-35B-A3B
- Best-use tracks: modal
- Team lead: @INIGO-7
- Branch of the public fork that holds the final code: work

## What changed and why

Qwen/Qwen3.5-35B-A3B learns to read a Spanish invoice, simplified invoice or receipt from its image and write one JSON object of a fixed schema (schema v2, `invoice_vlm/schema_v2.json`): document type, issuer and customer with tax IDs, dates, VAT lines, withholding, other charges, totals and currency. A document that is not an invoice is marked `no_factura`. The training data is 32,000 fully synthetic documents from our generator (`invoice_vlm/gen`): digital, scanned and photographed renders, paired with the prompt `invoice_vlm/prompt_v4.txt`. Private real documents shaped the generator's distribution through aggregate statistics only; none of them is published. Training is LoRA SFT with Halo 1.3.1 at EP8 on 8 H200 on Modal: 1,000 steps, global batch 32, learning rate 1e-4, LoRA r32 alpha 64 on full attention, the GatedDeltaNet projections and the routed experts, merged into a full checkpoint on save. A Qwen/Qwen3.5-9B LoRA variant on the same data is kept for local use.

## Result

doc_exact (%, the share of documents whose critical fields all match the label) on the official eval: 300 synthetic documents from 10 template families held out of training. Base Qwen/Qwen3.5-35B-A3B **84.7**, ours **98.5**, the mean of seeds 0, 1 and 2 on each side (per seed: base 84.5, 84.8, 84.8; ours 98.5 each). Greedy, thinking off, vLLM 0.32.0 in Halo's public image, 3.2 MP, prompt_v4, 1×H200. Under greedy decoding the seed only changes the server's floating-point reduction order, so the spread is run-to-run noise.

Other points, base → ours:

- realtest2, 137 legible real Spanish documents (private, measured once, prompt_v4 on both sides): 75.7 → 87.9.
- Dev real test, 140 legible real documents (private; base with prompt_v3): 73.1 → 83.4.
- s201, 300 synthetic documents of held-out families (base with prompt_v3 at 1.0 MP): 86.3 → 98.2.
- General capability: IFEval 86.0 → 85.0, GSM8K 92.0 → 93.0 (neither significant), MMLU 61.2 → 69.4 (read as no regression).

Every number comes from `competition/experiments/reports/final-results.md`.

## How to reproduce

Evaluation, from the repo root inside `public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.1` on one H200, about 4 minutes per run once the model is downloaded (seeds 0, 1 and 2; swap in `Qwen/Qwen3.5-35B-A3B` for the base):

```bash
bash competition/eval/run.sh INIGOGGLLTN-00/qwen3.5-35b-a3b-invoices-es 0 INIGOGGLLTN-00/invoices-es-synthetic-eval
```

Training, as run (recipe `competition/experiments/configs/sft-final-35b.yaml`, seed 0, 8 H200 on Modal):

```bash
python -m invoice_vlm.modal_submit --config sft-final-35b.yaml --gpu H200 --nproc 8 --overrides="--save_steps=500 --output_dir=/mnt/halo/checkpoints/sft-final-35b-002"
```

- Model: https://huggingface.co/INIGOGGLLTN-00/qwen3.5-35b-a3b-invoices-es
- Training data: https://huggingface.co/datasets/INIGOGGLLTN-00/invoices-es-synthetic (generator: `invoice_vlm/gen`)
- Eval data: https://huggingface.co/datasets/INIGOGGLLTN-00/invoices-es-synthetic-eval
- Writeup: https://huggingface.co/spaces/INIGOGGLLTN-00/invoices-es-halo
- Post: https://x.com/iFerSlashV1/status/2132380511498547451

Modal ran every training and evaluation job (best-use track `modal`; the details are in `partner.used`). Agent trajectories are not submitted: the sessions read real client documents under NDA.

The Space demo uses recorded model predictions for the sample invoices. Codex helped redesign the demo on this branch.

## What it builds on

Nothing beyond the base model and Halo.

## Limits

Spanish documents only, one page per document. The training documents are synthetic, so layouts, fonts and capture conditions the generator does not cover can still fail; documents illegible at about 3.2 MP were left out of training and out of the headline score. The private real test used to pick the checkpoint is not published. The merged 35B-A3B checkpoint needs one H200, or two 80 GB GPUs with tensor parallelism; the 9B variant is the local option.

## Acknowledgment

<!-- Filled once per participant, after reading the Competition Terms and the README of this branch. -->

- Rules read and accepted by: @INIGO-7, 2026-12-11
