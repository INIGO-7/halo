# Spanish invoices and receipts to JSON with Qwen3.5-35B-A3B

Team lead: @INIGO-7

We fine-tuned Qwen/Qwen3.5-35B-A3B with Halo to read a photo, scan or PDF render of a Spanish invoice or receipt. It returns one JSON object that a bookkeeping system can post: supplier and customer tax IDs, number, date, currency, line items, the VAT breakdown, withholding and the total. We tested it on 137 real invoices and receipts, used with permission under NDA, that were held out of every development step. On those, the share of documents with every critical field right rose from 75.7 % for the base model to 87.9 %, plus 12.2 points [+3.5, +20.9]. On the official synthetic eval of held-out layouts it rose from 84.7 % to 98.5 %. The model runs on one GPU, so a firm can keep its clients' documents on its own hardware.

## What we did and why

A Spanish bookkeeping service types in thousands of supplier invoices and till receipts a month. Each one has to become a ledger entry with the supplier's NIF, the invoice number and date, one row per VAT rate of 21, 10, 4 or 0 %, the *recargo de equivalencia* surcharge where it applies, the IRPF withholding and the total. A wrong tax ID or VAT row means a wrong tax return. The documents carry personal and commercial data, so many businesses cannot send them to a hosted API.

The task is one image in, one JSON object out, following a fixed schema (`invoice_vlm/schema_v2.json`). The schema also routes documents that are not invoices (delivery notes, card slips, payslips) to `no_factura`, so they leave the bookkeeping flow. Four document types appear: `factura`, `factura_simplificada` (a till receipt), `rectificativa` (a credit note) and `no_factura`.

We started from Qwen3.5-35B-A3B, a mixture-of-experts vision-language model with about 3 B active parameters, because it reads Spanish documents well zero-shot and vLLM serves it on one H200. We also trained a lighter Qwen3.5-9B variant on the same data.

The real documents are a private collection of Spanish business documents, used with permission under an NDA. They never left our own machines except as inference requests (see "Data, evals and privacy"), and nothing derived from them at the level of a single document is in the training data, the repository or this page.

## Method

### Training

Both models were trained with Halo 1.3.1's SFT trainer and LoRA, one epoch over 32,000 synthetic documents (1,000 steps of 32 documents).

| Setting | Qwen3.5-35B-A3B (final) | Qwen3.5-9B (light) |
|---|---|---|
| Config | `competition/experiments/configs/sft-final-35b.yaml` | `competition/experiments/configs/sft-final-9b.yaml` |
| LoRA | r 32, alpha 64, dropout 0.05 | r 32, alpha 64, dropout 0.05 |
| LoRA targets | attention q/k/v/o, GatedDeltaNet projections, routed experts (gate_up, down) | attention q/k/v/o, GatedDeltaNet projections, MLP |
| Parallelism | expert parallel 8 (EP8), 8×H200 | FSDP2, 2×H200 |
| Batch | 2 per GPU × 8 GPUs × 2 accumulation = 32 | 4 per GPU × 2 GPUs × 4 accumulation = 32 |
| Learning rate | 1e-4, cosine, 30 warmup steps | 1e-4, cosine, 30 warmup steps |
| Image budget | up to 3.2 MP (3,211,264 pixels, about 3,100 vision tokens) | same |
| Max length | 10,240 tokens | same |
| Output | merged full checkpoint at steps 500 and 1000 | adapter every 100 steps |
| Checkpoint shipped | step 1000 | step 500 |

The vision tower and the MoE router stay frozen. Under EP the 35B's expert LoRA is merged into the weights on every save, so vLLM serves the checkpoint with no LoRA support. The 9B adapter served unmerged by vLLM matched the merged model on 100 of 100 documents.

### Synthetic data

The generator (`invoice_vlm/gen/`) builds each document in three independent steps:

1. A semantic sample: sector, tax regime, supplier and customer with valid NIF/CIF check digits, lines and amounts. The amounts satisfy the schema's arithmetic exactly: `total = Σ(base + VAT + surcharge) − withholding + supplied expenses + other charges`.
2. A layout: one of 44 HTML template families (ERP printouts, office templates, till receipts, fuel and toll tickets, utility bills, platform invoices, English-language invoices and non-invoice documents), with randomized fonts, date and number formats and which columns are printed.
3. A render: HTML to PDF to image, then a digital, scan or phone-photo degradation (blur, noise, JPEG, skew, perspective, lighting, paper tint).

The label is what is printed: a column the template hides becomes `null`, not a computed value. A legibility check measures the cap height of the total, number and tax ID at the model's resolution and replaces any document a person could not read at that size.

The training set (`train_all_legible`, 32,000 rows, sha256 `ff205f03…3f32`) contains:

| Slice | Documents |
|---|---|
| `factura` | 19,606 |
| `factura_simplificada` | 8,024 |
| `no_factura` | 2,348 |
| `rectificativa` | 2,022 |
| Digital / scan / photo | 12,048 / 9,650 / 10,302 |
| Invoices with two or more VAT rates | 7,903 (24.7 %) |
| Currency EUR / USD / GBP / CHF | 28,812 / 1,649 / 951 / 588 |
| Hard cases from adversarial mining | 2,000 |

### How the real documents were used

Real documents shaped the generator only as aggregate statistics. Over the real set we measured the distributions of document types, line counts, VAT-rate mixes, date and number formats, image sizes and aspect ratios. We also measured how many documents come from ERP software and how many from office templates. A reviewed sample gave the failure categories we then generated more of: foreign invoices without VAT, amounts above 1,000 with thousands separators, and receipts photographed on a table. No template copies a real supplier's layout or brand, and no name, tax ID, amount or text from a real document is in the generator. A brand veto list is applied privately and is not published.

### Adversarial mining

We generated 3,000 documents across the v5 template families and parameters and ran an earlier 9B checkpoint (SFT v3, step 400) on them. It scored 91.5 % doc_exact overall, but 0 % on the `resumen_app` family and 57 % on `albaran_valorado` (priced delivery notes). The failure rates per family and per generator parameter set the mix of a 2,000-document hard slice, with more weight on the failure categories that also appeared on the real development set. The slice covers tax tables, issuer identification, invoice numbers, totals, dates and scanned tickets.

### Realism discriminator

We trained a probe to tell real images from synthetic ones: a logistic regression on SigLIP base patch16-384 embeddings, with 5-fold cross-validation. It saw 1,349 real documents, none of them from either real test, and 2,220 synthetic ones. It separated them with AUC 0.997. On a grey-scale centre crop with whole organisations and template families held out it still reached 0.985, so the difference was in texture and ink, not in layout. Per-channel statistics showed where. Synthetic photos were brighter, noisier and sharper than real ones, and not framed like a phone's (real photos are mostly 9:16 at 1,080 px wide). Synthetic scans had no colour cast, and digital renders used grey ink where real documents use black. KS distances of the worst photo and scan features were about 0.6. The v5 render added phone framing, lower exposure, darker ink, residual scanner chroma and fewer office templates, which brought those features to KS 0.11–0.22 (photo paper brightness 0.61 → 0.17, photo lighting range 0.67 → 0.22, digital sharpness 0.46 → 0.11, scan tint 0.59 → 0.20). The probe still tells real from synthetic: the mean P(real) of digital and scan renders only rose from about 0.05 to 0.11, and photos stayed near 0.02.

## Results

All numbers below are in `competition/experiments/reports/final-results.md`, each from an `eval/metrics.json` of the frozen scorer.

### The metric

The primary metric is **doc_exact**: a document counts only if the supplier tax ID, invoice number, issue date, currency, total and the full VAT breakdown are all right. A `no_factura` counts if its type is right. These are the fields a ledger entry cannot be posted without. Scores weight the channels digital 0.7, scan 0.2 and photo 0.1 and carry a 95 % bootstrap interval. Deltas between models are paired on the same documents. The scorer and its contract are in `invoice_vlm/eval/`.

We report four sets:

- **realtest2**: 137 legible real documents held out of every development step and measured once, the real-world result.
- **Real development set**: 140 other real documents, on which we chose the checkpoint.
- **Official eval**: 300 synthetic documents from 10 template families held out of training, scored by one command.
- **s201**: an earlier synthetic set of 300 documents from held-out families, with the external baselines.

Both real sets were labelled from scratch, without any existing extraction system's output. Each document got two independent model reads, checked against the schema, the arithmetic, the NIF check digits and the PDF text layer. Disagreements were adjudicated against the image, and a sample of 20 labels was checked document by document.

### Held-out real documents (realtest2)

realtest2 has 145 documents, of which 8 are illegible at the model's resolution, so n = 137: 76 digital, 37 scans and 24 photos. None of them fed the generator statistics, the realism probe or any choice of data, prompt or checkpoint, and we measured it once, after the checkpoint was chosen. Both models ran with identical settings: prompt v4, 3.2 MP, greedy decoding, one H200.

| Metric | Qwen3.5-35B-A3B base | Ours | Ours − base [95 % CI] |
|---|---|---|---|
| doc_exact | 75.7 [68.0, 82.8] | **87.9** [81.8, 93.1] | +12.2 [+3.5, +20.9] |
| json_valid | 82.6 | 99.1 | +16.5 [+10.3, +22.8] |
| tax_breakdown | 83.9 | 93.6 | +9.7 [+3.2, +16.4] |
| supplier.tax_id | 92.4 | 97.2 | +4.7 [+0.9, +9.3] |
| invoice_number | 96.3 | 92.7 | −3.6 [−9.1, +1.6] |
| field_accuracy | 94.9 | 96.7 | +1.8 [−0.2, +3.7] |

![doc_exact on realtest2, base and ours, by channel](charts/realtest2.svg)

| Channel | n | Base | Ours |
|---|---|---|---|
| digital | 76 | 78.9 | 86.8 |
| scan | 37 | 64.9 | 91.9 |
| photo | 24 | 75.0 | 87.5 |

The per-channel numbers are unweighted. The largest gain is on scans, from 64.9 to 91.9 %. Ours got 26 documents right that the base missed, and the base got 7 right that ours missed. The VAT breakdown gained most: the base wrote the wrong number of VAT rows on 13 invoices, ours on 3.

One field got worse. Invoice number accuracy fell 3.6 points, from 96.3 to 92.7 %; the interval includes zero, so the drop is not significant, but it is the field to watch. Ours also sent 2 real invoices to `no_factura`, where the base sent none.

Ours writes 41 % fewer output tokens (299 against 507 on average) because it answers with the JSON alone. Its median latency at 16 concurrent requests was 4.9 s against the base's 6.6 s.

### Real development set (model selection)

| Model | doc_exact on 140 real documents |
|---|---|
| Qwen3.5-9B base | 62.9 % |
| Qwen3.5-35B-A3B base | 73.1 % |
| Mistral Large 4 | 74.6 % |
| Mistral OCR + Large 4, 91 of the 140 documents | 79.8 % |
| Our SFT v3, 9B (earlier data) | 75.1 % |
| **Ours, 9B, step 500** | 79.8 % |
| **Ours, 35B-A3B, step 1000** | **83.4 % [76.8, 89.6]** |
| Meta Muse Spark 1.3, high reasoning (API) | 89.7 % |
| Meta Muse Ember 1.1 (API) | 93.5 % |

![doc_exact on the real development set, by model](charts/real-dev.svg)

We picked checkpoints on this set, so it favours our models. The base and external rows used prompt v3, the prompt before our final one; ours used prompt v4. The final 35B is 10.3 points above its base (paired, [+3.3, +18.4]) and 8.3 above SFT v3 ([+1.8, +15.6]). The Mistral OCR pipeline was stopped after 91 legible documents while its data policy was unconfirmed, so that row is on a subset.

Meta's Muse Ember 1.1 is still ahead, by 10.1 points (paired, [+3.9, +16.6]). The gap is not in the header fields: on each of them ours is within about 4 points of Ember, the largest being customer.name at 3.7, and no header gap is significant. It comes from line items and arithmetic, where Ember leads by 6.9 points of line F1 and 10.3 points of arithmetic consistency, both significant.

### Official eval

The official eval scores a model on 300 synthetic documents generated with seed 9001 from the 10 template families no training split uses: 180 `factura`, 94 `factura_simplificada`, 16 `rectificativa` and 10 `no_factura`. Each run used one H200, prompt v4, 3.2 MP and greedy decoding.

| Model | Seed 0 | Seed 1 | Seed 2 | Mean doc_exact |
|---|---|---|---|---|
| Qwen3.5-35B-A3B base | 84.5 | 84.8 | 84.8 | 84.7 |
| **Ours** | 98.5 | 98.5 | 98.5 | **98.5** |

The paired difference on seed 0 is +14.1 points [+10.4, +18.1]: 43 documents right only with ours, 1 only with the base. The spread between seeds is 0.35 points for the base and 0.08 for ours; decoding is greedy, so the seed only changes the server's floating-point reduction order.

The contamination check compared the test set with all 25,556 training documents whose images resolve. It found 0 shared template families, 0 identical labels, 0 same-document labels and 0 near-duplicate images (256-bit pHash, distance 6 or less). Regenerating seed 9001 gave byte-identical labels.

### Earlier synthetic set with external baselines (s201)

| Model | doc_exact | 95 % CI |
|---|---|---|
| Qwen3.5-9B base | 82.1 % | [77.3, 85.9] |
| Qwen3.5-35B-A3B base | 86.3 % | [82.2, 90.1] |
| Mistral Large 4 | 84.4 % | [79.9, 88.8] |
| Mistral OCR + Mistral Large 4 | 88.8 % | [85.4, 92.3] |
| Meta Muse Spark 1.3, high | 93.5 % | [90.5, 96.4] |
| Ours, 9B, step 500 | 95.8 % | [93.4, 98.1] |
| Meta Muse Ember 1.1 | 96.7 % | [94.5, 98.6] |
| **Ours, 35B-A3B, step 1000** | **98.2 %** | [96.6, 99.7] |

![doc_exact on s201 with 95 % intervals, by model](charts/s201.svg)

The Qwen base rows here ran at the processor's default image budget of about 1 MP with prompt v3; ours at 3.2 MP with prompt v4.

### General capability

We ran lm-eval on vLLM with the chat template, thinking off and greedy decoding, on samples of each benchmark.

| Benchmark | n | Base | Ours | Ours − base [95 % CI] |
|---|---|---|---|---|
| IFEval, strict prompt-level | 300 | 86.0 | 85.0 | −1.0 [−3.7, +1.7] |
| GSM8K test, flexible extract | 300 | 92.0 | 93.0 | +1.0 [−1.7, +3.3] |
| MMLU, 9 items × 57 subjects | 513 | 61.2 | 69.4 | +8.2 [+5.1, +11.3] |

IFEval and GSM8K show no significant change. We do not read the MMLU number as a gain. lm-eval scores MMLU by log-likelihood, and with the chat template and thinking off the base model scores well below its published level. Our model was trained to answer directly without a thinking block, so that format hurts it less. MMLU shows no regression, and that is all we claim from it. We did not run BFCL.

### What did not help

- Schema-guided decoding: no change on SFT v3 (−0.5 points, paired [−2.9, +0.9]), and 15.6 points worse on the 9B base, which ran into whitespace loops.
- Prompt changes alone: the new rules of prompt v4 moved an adapter trained on prompt v3 by ±0.5 points. The gains came from training.
- Other image budgets: 2.0, 2.5, 3.2 and 4.0 MP gave 72.9, 75.2, 74.6 and 73.7 % on SFT v3 (real development set), a plateau from 2.5 MP, so we kept 3.2 MP. The step that mattered was from 1 MP to 3.2 MP: plus 11.1 points on SFT v2 (paired, [+5.6, +17.1]) with no retraining.
- Training longer: on SFT v3, later checkpoints lost rare cases (two or more VAT rows, amounts above 1,000, USD invoices). The 9B final stayed between 76 and 80 % from step 100 to 1000, with its best checkpoint at step 500.

### Real use

realtest2 is the application test: real documents as businesses actually send them, labelled from scratch and kept out of development until the final run. In a bookkeeping pipeline a `no_factura` answer sends the document to a document store instead of the ledger. On one H200 with 32 concurrent requests, ours processed 9,760 to 10,320 documents of the official eval set an hour. At Modal's GPU price that is about 0.51 USD per thousand documents, against 0.66 USD for the base, which writes longer answers.

## How to reproduce

The code is the `work` branch of the public fork, [github.com/INIGO-7/halo](https://github.com/INIGO-7/halo/tree/work). Commands run from its root. Training runs Halo 1.3.1 inside its Docker image.

```bash
# 1. Data: the training set (or regenerate it with invoice_vlm/gen, see the dataset card)
hf download INIGOGGLLTN-00/invoices-es-synthetic --repo-type dataset --local-dir data/

# 2. Train the 35B on 8×H200 through Modal, or with torchrun inside the Halo image on any 8-GPU Hopper node
python -m invoice_vlm.modal_submit --config sft-final-35b.yaml --gpu H200 --nproc 8 \
    --overrides "--save_steps=500 --output_dir=/mnt/halo/checkpoints/sft-final-35b-002"
torchrun --nproc_per_node=8 scripts/training/sft.py competition/experiments/configs/sft-final-35b.yaml

# 3. Official eval: one H200, inside public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.1
bash competition/eval/run.sh Qwen/Qwen3.5-35B-A3B 0 INIGOGGLLTN-00/invoices-es-synthetic-eval
bash competition/eval/run.sh INIGOGGLLTN-00/qwen3.5-35b-a3b-invoices-es 0 INIGOGGLLTN-00/invoices-es-synthetic-eval
```

`run.sh` serves the model with vLLM at 3.2 MP, extracts every document with prompt v4, scores it and prints one JSON line with doc_exact and its interval. It needs no token. Repeat with seeds 1 and 2 for the three-seed numbers.

To test on fresh items, generate a new set from the same held-out families with another seed. It needs only a CPU, Python 3.12, a system Chrome or Chromium and the fonts listed in `competition/eval/README.md`; 300 documents take about 35 s with 6 workers.

```bash
uv run --no-project --python 3.12 --with-requirements invoice_vlm/requirements-gen.txt \
  python -m invoice_vlm.gen.build --version official --split fresh_eval --families heldout \
  --mix test --n 300 --seed <new seed> --workers 6 --no-parquet --out-root <dir>
bash competition/eval/run.sh <model> 0 <dir>/official/fresh_eval
```

## Third-party materials

| Material | Version | Use |
|---|---|---|
| Qwen/Qwen3.5-35B-A3B | Hugging Face Hub, revision `2508b243` | base of the final model |
| Qwen/Qwen3.5-9B | Hugging Face Hub, revision `c2022362` | base of the light model |
| google/siglip-base-patch16-384 | Hugging Face Hub, latest revision at the time (not pinned) | realism probe only |
| Halo | 1.3.1, image `public.ecr.aws/whitecircle/halo:hopper-1.3.1` | training |
| vLLM | 0.32.0, image `public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.1` | evaluation and serving |
| Faker, Jinja2, Playwright (Chromium), pypdfium2, OpenCV, Pillow | versions in `invoice_vlm/requirements-gen.txt` | synthetic data |
| Liberation, Nimbus, Lato and other open fonts | system packages | synthetic data |
| Mistral Large 4, Mistral OCR | Mistral API, December 2026 | baselines only |
| Meta Muse Spark 1.3, Muse Ember 1.1 | Meta Model API, December 2026 | baselines only |

No third-party dataset was used. All training data is synthetic and generated by our code.

Our releases, all made for the White Circle Halo Competition:

- Model: [INIGOGGLLTN-00/qwen3.5-35b-a3b-invoices-es](https://huggingface.co/INIGOGGLLTN-00/qwen3.5-35b-a3b-invoices-es), the merged step-1000 checkpoint.
- Light model: [INIGOGGLLTN-00/qwen3.5-9b-invoices-es-lora](https://huggingface.co/INIGOGGLLTN-00/qwen3.5-9b-invoices-es-lora), the step-500 LoRA adapter.
- Training and validation data: [INIGOGGLLTN-00/invoices-es-synthetic](https://huggingface.co/datasets/INIGOGGLLTN-00/invoices-es-synthetic).
- Official eval set: [INIGOGGLLTN-00/invoices-es-synthetic-eval](https://huggingface.co/datasets/INIGOGGLLTN-00/invoices-es-synthetic-eval).
- Code: [github.com/INIGO-7/halo](https://github.com/INIGO-7/halo/tree/work), branch `work`.

## Data, evals and privacy

The real documents stay on our machines. For evaluation they left only as inference requests, to three places:

- our own vLLM server on Modal, with the image inside the request and nothing written to disk or logs;
- Mistral, through its API, as a baseline only;
- Meta's Model API in standard mode, which does not train on inputs.

Outputs of Meta's API were used only for evaluation, as its terms require, and never for training data.

## Platforms used

- **Modal**: all training, evaluation, adversarial mining and serving.
  - Final 35B run: 8×H200, 1,000 steps in 1.08 hours (3,782 s), about 55 USD.
  - Final 9B run: 2×H200, 3.36 hours, about 43 USD.
  - A first 35B attempt cancelled after 44 steps (about 16 USD), earlier SFT runs on 1×H200 and smoke tests on 1, 2, 4 and 8 H200.
  - Evaluation, adversarial mining and serving on 1×H100 or 1×H200 with vLLM. The final evaluations (realtest2, the official eval over three seeds, lm-eval) took about 1.75 H200-hours, about 9 USD.
  - Uploading the models and datasets to Hugging Face ran on Modal CPU containers, about 2.4 USD.
  - The live demo on this page runs on one H200 that scales to zero after 5 idle minutes, behind a CPU gateway that caps requests per day.
  - Modal bills about 6.4 USD per H200-hour with the CPU and memory we requested. The project's metered Modal cost was 201.61 USD on Dec 13 at 21:30 UTC, all of it paid with competition credits.
- **Hugging Face**: hosts the two models, the two datasets and this Space.
- **Mistral API**: baselines only (Mistral Large 4 and Mistral OCR), about 21 USD at list price.
- **Meta Model API**: baselines only (Muse Spark 1.3 and Muse Ember 1.1), about 6 USD; never used for training data.
