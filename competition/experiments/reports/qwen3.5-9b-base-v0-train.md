Zero-shot baseline, draft eval_version 1 (null = 0 on optional charges). Data: v0/train snapshot of 2026-12-11 02:11 CET, 100 docs (the base model never saw it; test_heldout left untouched). vLLM 0.32.0 (Halo 1.3.1 image) on 1x Modal H100, temperature 0, max_tokens 4096, thinking off, prompt_v1. Under the strict null != 0 rule the same predictions score doc_exact 45.5 [34.4-57.9].

## qwen3.5-9b-modal on train

eval_version 1, 100 documents, 0 missing predictions, 0 errors. Channel weights: digital 0.70, photo 0.10, scan 0.20. 95% CI: percentile bootstrap, 1000 replicates, seed 0.

| Metric (channel-weighted, %) | Value | 95% CI |
|---|---|---|
| doc_exact (primary) | 96.7 | 92.1 – 99.7 |
| doc_exact with schema-valid JSON | 8.1 | 2.1 – 15.5 |
| json_valid | 8.1 | 2.1 – 15.5 |
| arith_consistent | 69.3 | 58.1 – 80.2 |
| mean field accuracy | 97.1 | 96.1 – 98.0 |
| line F1 | 99.9 | 99.7 – 100.0 |

| Field (unweighted accuracy, %) | Value |
|---|---|
| document_type | 99.0 |
| invoice_number | 99.0 |
| issue_date | 100.0 |
| supplier.name | 100.0 |
| supplier.tax_id | 99.0 |
| customer.name | 100.0 |
| customer.tax_id | 100.0 |
| withholding.rate | 100.0 |
| withholding.amount | 84.0 |
| supplied_expenses | 99.0 |
| total | 99.0 |
| regime_notes | 97.0 |
| tax_breakdown | 95.0 |

Lines (micro): precision 99.7, recall 99.7, F1 99.7, amount accuracy on matched lines 97.7. Labels that pass the arithmetic check: 100.0.

| channel | n | doc_exact | json_valid | field_accuracy | line_f1 | arith_consistent |
|---|---|---|---|---|---|---|
| digital | 35 | 97.1 | 8.6 | 96.5 | 100.0 | 65.7 |
| photo | 32 | 87.5 | 3.1 | 98.3 | 99.6 | 75.0 |
| scan | 33 | 100.0 | 9.1 | 98.6 | 99.6 | 78.8 |

| regime | n | doc_exact | json_valid | field_accuracy | line_f1 | arith_consistent |
|---|---|---|---|---|---|---|
| exento | 2 | 100.0 | 0.0 | 100.0 | 100.0 | 100.0 |
| general | 32 | 96.9 | 18.8 | 99.0 | 100.0 | 96.9 |
| intracom | 10 | 100.0 | 0.0 | 100.0 | 100.0 | 100.0 |
| irpf | 20 | 100.0 | 5.0 | 93.5 | 100.0 | 15.0 |
| isp | 7 | 100.0 | 0.0 | 98.9 | 100.0 | 100.0 |
| recargo | 7 | 100.0 | 0.0 | 100.0 | 99.1 | 85.7 |
| simplificada | 22 | 81.8 | 0.0 | 97.6 | 99.5 | 63.6 |

| n_lines | n | doc_exact | json_valid | field_accuracy | line_f1 | arith_consistent |
|---|---|---|---|---|---|---|
| 1-3 | 31 | 87.1 | 6.5 | 96.3 | 100.0 | 64.5 |
| 11-25 | 18 | 100.0 | 0.0 | 98.3 | 99.6 | 72.2 |
| 26+ | 3 | 66.7 | 0.0 | 97.4 | 98.9 | 33.3 |
| 4-10 | 48 | 100.0 | 10.4 | 98.6 | 100.0 | 81.2 |

Cost and latency: 3258.57 input and 863.41 output tokens per document, 16.44 s per document (p95 29.03 s), 0.74 EUR per 1,000 documents (at 0.86 EUR/USD).
