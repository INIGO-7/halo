# Final results

Aggregates only; no real-document content. Every number comes from an `eval/metrics.json` scored under the eval_version 2 contract ([eval-v2-contract.md](eval-v2-contract.md)), with the ES-prefix rule for Spanish tax IDs. Documents marked illegible are excluded.

How to read the tables:

- `doc_exact` is channel-weighted (digital 0.7, scan 0.2, photo 0.1), with a 95 % bootstrap CI (1,000 replicates, seed 0).
- A paired delta is B − A on the same documents, from `invoice_vlm.eval.compare`.
- "Ours" is `sft-final-35b-002` checkpoint 1000: Qwen3.5-35B-A3B fine-tuned on the v5 synthetic data, merged.

Unless a row says otherwise, ours and the final 9B checkpoints run with `prompt_v4`, a 3.2 MP image budget, thinking off and greedy decoding, on vLLM 0.32.0 (Halo's public image).

## 1. Dev real set (140 legible documents)

| model | prompt | image budget | doc_exact [95 % CI] | field_accuracy |
|---|---|---|---|---|
| Qwen3.5-9B base | v3 | 1.0 MP | 56.0 [47.6, 64.8] | 88.9 |
| Qwen3.5-9B base | v3 | 2.0 MP | 60.9 [51.9, 69.0] | 90.2 |
| Qwen3.5-9B base | v3 | 3.2 MP | 62.9 [54.6, 71.3] | 90.9 |
| Qwen3.5-35B-A3B base | v3 | 1.0 MP | 68.5 [59.9, 76.0] | 94.2 |
| Qwen3.5-35B-A3B base | v3 | 3.2 MP | 73.1 [65.1, 80.3] | 95.3 |
| Mistral Large 4 | v3 | provider | 74.6 [66.7, 82.3] | 91.6 |
| Mistral OCR + Large 4 (n = 91) | v3 | provider | 79.8 [69.8, 88.3] | 96.3 |
| Muse Spark 1.3 (high) | v3 | provider | 89.7 [83.5, 94.4] | 97.2 |
| Muse Ember 1.1 | v3 | provider | 93.5 [88.7, 97.3] | 97.6 |
| SFT v3 (9B LoRA) ck400 | v3 | 3.2 MP | 75.1 [67.1, 82.1] | 93.4 |
| final 9B ck100 | v4 | 3.2 MP | 76.0 [68.4, 83.1] | 94.2 |
| final 9B ck200 | v4 | 3.2 MP | 78.8 [71.5, 85.5] | 94.3 |
| final 9B ck300 | v4 | 3.2 MP | 78.8 [71.7, 85.5] | 94.7 |
| final 9B ck400 | v4 | 3.2 MP | 76.9 [69.9, 83.7] | 93.9 |
| final 9B ck500 | v4 | 3.2 MP | 79.8 [72.6, 86.4] | 94.2 |
| final 9B ck600 | v4 | 3.2 MP | 78.8 [71.2, 85.5] | 93.5 |
| final 9B ck700 | v4 | 3.2 MP | 78.4 [70.8, 85.0] | 95.1 |
| final 9B ck800 | v4 | 3.2 MP | 79.3 [71.8, 85.9] | 95.6 |
| final 9B ck900 | v4 | 3.2 MP | 78.4 [71.3, 85.1] | 94.8 |
| final 9B ck1000 | v4 | 3.2 MP | 78.4 [71.3, 85.1] | 94.9 |
| final 35B ck500 | v4 | 3.2 MP | 82.9 [75.8, 89.2] | 96.8 |
| **final 35B ck1000 (ours)** | v4 | 3.2 MP | **83.4 [76.8, 89.6]** | 96.7 |

The Mistral OCR + Large 4 row covers 91 of the 140 documents, so it is not directly comparable to the others and has no paired delta.

Paired deltas on the same 140 documents:

| A | B | A | B | B − A [95 % CI] | right only in A / only in B |
|---|---|---|---|---|---|
| SFT v3 ck400 | ours | 75.1 | 83.4 | +8.3 [+1.8, +15.6] | 4 / 18 |
| SFT v3 ck400 | final 35B ck500 | 75.1 | 82.9 | +7.8 [+1.3, +15.3] | 6 / 19 |
| SFT v3 ck400 | final 9B ck500 | 75.1 | 79.8 | +4.7 [−1.0, +11.0] | 6 / 13 |
| SFT v3 ck400 | final 9B ck1000 | 75.1 | 78.4 | +3.3 [−2.9, +10.5] | 8 / 12 |
| 35B-A3B base, 3.2 MP, v3 | ours | 73.1 | 83.4 | +10.3 [+3.3, +18.4] | 5 / 20 |
| 9B base, 3.2 MP, v3 | final 9B ck500 | 62.9 | 79.8 | +16.9 [+8.5, +25.5] | 6 / 30 |
| Mistral Large 4 | ours | 74.6 | 83.4 | +8.8 [+0.6, +17.5] | 9 / 24 |
| ours | Muse Spark 1.3 (high) | 83.4 | 89.7 | +6.2 [+0.6, +11.9] | 4 / 10 |
| ours | Muse Ember 1.1 | 83.4 | 93.5 | +10.1 [+3.9, +16.6] | 5 / 15 |

The 35B base rows used prompt_v3 and ours prompt_v4. On realtest2 (section 3), both ran with prompt_v4.

## 2. Gap to Muse Ember 1.1 per field (dev real, 140 documents)

| metric | ours | Ember | Ember − ours [95 % CI] |
|---|---|---|---|
| doc_exact | 83.4 | 93.5 | +10.1 [+3.9, +16.6] |
| json_valid | 96.8 | 100.0 | +3.2 [+0.9, +6.0] |
| arith_consistent | 85.9 | 96.2 | +10.3 [+5.6, +16.0] |
| field_accuracy | 96.7 | 97.6 | +0.9 [−0.8, +2.4] |
| line_f1 | 77.8 | 84.6 | +6.9 [+0.4, +14.6] |
| document_type | 96.8 | 95.9 | −0.9 [−4.6, +2.4] |
| invoice_number | 93.4 | 95.3 | +1.9 [−2.3, +6.1] |
| issue_date | 96.3 | 96.8 | +0.4 [−3.0, +4.0] |
| supplier.name | 95.9 | 95.8 | −0.1 [−4.3, +3.9] |
| supplier.tax_id | 94.8 | 97.7 | +2.9 [−0.7, +7.0] |
| customer.name | 93.4 | 97.1 | +3.7 [−0.7, +8.6] |
| customer.tax_id | 98.6 | 99.0 | +0.4 [+0.0, +1.3] |
| withholding.rate | 100.0 | 100.0 | +0.0 |
| withholding.amount | 100.0 | 100.0 | +0.0 |
| supplied_expenses | 98.6 | 99.5 | +1.0 [+0.0, +2.9] |
| total | 95.8 | 97.2 | +1.4 [−2.4, +5.1] |
| regime_notes | 97.1 | 98.1 | +1.0 [−1.9, +3.8] |
| currency | 97.7 | 97.2 | −0.5 [−3.4, +1.8] |
| other_charges | 99.6 | 99.5 | −0.0 [−1.4, +1.3] |
| tax_breakdown | 92.4 | 95.3 | +2.9 [−1.8, +7.7] |

Header fields: every gap is 3.0 points or less except customer.name (3.7). No header-field gap is significant: every CI includes 0. The doc_exact gap comes from line items and arithmetic: line_f1 +6.9 and arith_consistent +10.3, both significant.

## 3. realtest2 (second real set, measured once)

145 documents, 8 illegible, so n = 137: digital 76, scan 37, photo 24. Both models ran with identical settings (prompt_v4, 3.2 MP, H200, greedy). 0 errors, 0 missing predictions.

| metric | 35B-A3B base | ours | ours − base [95 % CI] |
|---|---|---|---|
| doc_exact | 75.7 [68.0, 82.8] | 87.9 [81.8, 93.1] | +12.2 [+3.5, +20.9] |
| doc_exact_valid | 60.9 | 87.0 | +26.1 [+15.9, +35.1] |
| json_valid | 82.6 | 99.1 | +16.5 [+10.3, +22.8] |
| arith_consistent | 84.8 | 87.6 | +2.9 [−2.3, +8.4] |
| field_accuracy | 94.9 [93.1, 96.5] | 96.7 [94.7, 98.2] | +1.8 [−0.2, +3.7] |
| line_f1 | 89.8 | 89.9 | +0.1 [−5.4, +5.4] |
| document_type | 92.0 | 95.1 | +3.1 [−0.7, +7.2] |
| invoice_number | 96.3 | 92.7 | −3.6 [−9.1, +1.6] |
| issue_date | 96.3 | 96.4 | +0.1 [−3.9, +4.1] |
| supplier.name | 91.3 | 93.2 | +1.9 [−3.0, +6.9] |
| supplier.tax_id | 92.4 | 97.2 | +4.7 [+0.9, +9.3] |
| customer.name | 93.0 | 96.7 | +3.7 [−1.1, +9.0] |
| customer.tax_id | 96.4 | 97.2 | +0.8 [−2.9, +4.5] |
| withholding.rate | 99.1 | 100.0 | +0.9 [+0.0, +2.8] |
| withholding.amount | 100.0 | 100.0 | +0.0 |
| supplied_expenses | 95.2 | 96.2 | +0.9 [+0.0, +2.8] |
| total | 97.3 | 97.3 | +0.0 [−2.9, +3.1] |
| regime_notes | 97.2 | 97.2 | +0.0 [−3.7, +3.7] |
| currency | 94.0 | 97.3 | +3.3 [−0.6, +7.6] |
| other_charges | 99.1 | 100.0 | +0.9 [+0.0, +2.8] |
| tax_breakdown | 83.9 | 93.6 | +9.7 [+3.2, +16.4] |

doc_exact discordant documents: 26 right only with ours, 7 only with base.

doc_exact per channel (unweighted):

| channel | n | base | ours |
|---|---|---|---|
| digital | 76 | 78.9 | 86.8 |
| scan | 37 | 64.9 | 91.9 |
| photo | 24 | 75.0 | 87.5 |

doc_exact per subset (unweighted):

| subset | n | base | ours |
|---|---|---|---|
| EUR | 114 | 72.8 | 87.7 |
| foreign currency (USD) | 7 | 85.7 | 100.0 |
| invoices | 121 | 73.6 | 88.4 |
| total < 1,000 | 105 | 74.3 | 88.6 |
| total ≥ 1,000 | 16 | 68.8 | 87.5 |
| gold no_factura | 16 | 81.2 | 87.5 |
| tax breakdown, 0 rows | 2 | 0.0 | 0.0 |
| tax breakdown, 1 row | 107 | 77.6 | 92.5 |
| tax breakdown, 2+ rows | 12 | 50.0 | 66.7 |

Error counts:

- invoices predicted as no_factura: base 0, ours 2;
- invoices with the wrong number of tax_breakdown rows (excluding those predicted as no_factura): base 13, ours 3.

Mean output tokens: base 507, ours 299. Latency at concurrency 16: p50 base 6.6 s, ours 4.9 s.

## 4. s201 (synthetic, 300 documents, held-out families)

| model | prompt | image budget | doc_exact [95 % CI] | field_accuracy |
|---|---|---|---|---|
| Qwen3.5-9B base | v3 | 1.0 MP | 82.1 [77.3, 85.9] | 93.0 |
| Qwen3.5-27B base | v3 | 1.0 MP | 77.0 [71.7, 81.6] | 94.0 |
| Qwen3.5-35B-A3B base | v3 | 1.0 MP | 86.3 [82.2, 90.1] | 95.5 |
| Mistral Large 4 | v3 | provider | 84.4 [79.9, 88.8] | 93.1 |
| Mistral OCR + Large 4 | v3 | provider | 88.8 [85.4, 92.3] | 98.0 |
| Muse Spark 1.3 (high) | v3 | provider | 93.5 [90.5, 96.4] | 98.8 |
| Muse Ember 1.1 | v3 | provider | 96.7 [94.5, 98.6] | 98.9 |
| SFT v1 (scored as v2) | v1 | 1.0 MP | 85.0 [80.8, 88.8] | 94.1 |
| SFT v2 | v3 | 1.0 MP | 93.9 [91.2, 96.7] | 99.4 |
| SFT v3 | v3 | 1.0 MP | 95.9 [93.5, 98.1] | 99.5 |
| SFT v3 | v3 | 3.2 MP | 96.9 [94.8, 98.8] | 99.7 |
| final 9B ck500 | v4 | 3.2 MP | 95.8 [93.4, 98.1] | 99.5 |
| final 9B ck1000 | v4 | 3.2 MP | 95.3 [92.8, 97.8] | 99.6 |
| **ours** | v4 | 3.2 MP | **98.2 [96.6, 99.7]** | 99.9 |

## 5. Official eval (`competition/eval/run.sh`)

The test set is 300 fresh documents, generated with seed 9001 from the 10 held-out template families. The setup and the seed's meaning are in [competition/eval/README.md](../../eval/README.md).

Each run was one H200 on Halo's public `vllm-0.32.0-1.3.1` image, at concurrency 32.

| model | seed 0 | seed 1 | seed 2 | mean doc_exact | field_accuracy (mean) | json_valid (mean) |
|---|---|---|---|---|---|---|
| Qwen3.5-35B-A3B base (`result.baseline`) | 84.5 [80.3, 88.1] | 84.8 [80.7, 88.6] | 84.8 [80.8, 88.5] | **84.7** | 95.7 | 86.7 |
| ours (`result.value`) | 98.5 [97.3, 99.7] | 98.5 [97.3, 99.7] | 98.5 [97.1, 99.7] | **98.5** | 99.7 | 100.0 |

The seed-to-seed spread is 0.35 points for base and 0.08 for ours.

Paired delta on seed 0, ours − base:

| metric | delta [95 % CI] |
|---|---|
| doc_exact | +14.1 [+10.4, +18.1] |
| field_accuracy | +3.9 [+2.7, +5.4] |
| json_valid | +14.0 [+10.4, +17.9] |
| line_f1 | +6.7 [+1.7, +13.0] |
| supplier.name | +16.0 [+12.3, +19.9] |
| total | +9.5 [+6.3, +13.0] |

doc_exact discordant documents: 43 right only with ours, 1 only with base.

**Contamination check** (`invoice_vlm.eval.contamination`): the test set was checked against every v5 training split. That covers the five `train_*` splits, the seven `hard_*` splits and the three `v5-mined/train_*` relabelings whose images resolve: 25,556 training documents in all.

Every split came back clean:

- 0 shared template families;
- 0 identical labels;
- 0 same-document labels;
- 0 near-duplicate images (256-bit pHash, distance ≤ 6).

The fourth relabeling, `v5-mined/train_large_amounts`, could not run because its labels point at image paths that do not exist; its source split, `v5/train_large_amounts`, checks clean.

**Generator determinism:** regenerating seed 9001 gave byte-identical labels. 295 of 300 images were byte-identical, and the other 5 differed in under 0.3 % of pixels (Chrome rasterization).

## 6. General capability (base vs ours)

These ran with lm-eval on vLLM (Halo's image), using the chat template with thinking off, greedy decoding and lm-eval seed 0. CIs come from a bootstrap over items (2,000 replicates), and the deltas are paired.

| benchmark | n | base [95 % CI] | ours [95 % CI] | ours − base [95 % CI] |
|---|---|---|---|---|
| IFEval, strict prompt-level | 300 | 86.0 [82.0, 90.0] | 85.0 [80.7, 89.0] | −1.0 [−3.7, +1.7] |
| GSM8K test, flexible extract | 300 | 92.0 [89.0, 95.0] | 93.0 [90.0, 95.7] | +1.0 [−1.7, +3.3] |
| MMLU (9 items × 57 subjects) | 513 | 61.2 [56.9, 65.3] | 69.4 [65.3, 73.3] | +8.2 [+5.1, +11.3] |

Neither IFEval nor GSM8K shows a significant change.

The MMLU gain should not be read as a knowledge gain. lm-eval scores MMLU by log-likelihood. With the chat template and thinking off, the base model's absolute MMLU score sits well below its published level. Our model was trained to answer directly with no thinking block, so it suffers less from that format. The safe reading is that MMLU shows no regression.

BFCL was skipped: it could not be wired within the time box.

## 7. Throughput and latency

| model | where | concurrency | docs/hour | latency p50 / p95 | USD per 1,000 docs |
|---|---|---|---|---|---|
| ours (35B-A3B, merged) | 1×H200, official eval, 3.2 MP | 32 | 9,760–10,320 (300 docs in 104.7–110.6 s) | 7.1 s / 39.4 s | 0.51 |
| 35B-A3B base | 1×H200, official eval, 3.2 MP | 32 | 7,530–7,750 (139.3–143.5 s) | 9.3 s / 54.2 s | 0.66 |
| SFT v3 9B LoRA ck400 | 1×H200, synthetic documents | 1 / 8 / 32 | 939 / 5,324 / 10,436 | p95 9.8 / 11.7 / 21.2 s | 5.31 / 0.94 / 0.48 |
| SFT v3 9B LoRA ck400 | 1×H100, synthetic documents | 1 / 8 / 32 | 766 / 4,735 / 9,991 | p95 12.3 / 13.6 / 22.1 s | 5.60 / 0.91 / 0.43 |

USD figures use 4.99 USD/h for an H200 and 4.29 USD/h for an H100, and leave out server start-up (about 3 minutes). Ours is faster than its base because it writes fewer tokens: a mean of 451 output tokens against 737 on the official set.
