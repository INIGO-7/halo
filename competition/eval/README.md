# Official eval

One command scores a model on the synthetic test set:

```bash
bash competition/eval/run.sh <model id or path> <seed> [<dataset dir or HF dataset repo id>]
```

Run it from the repo root inside `public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.1` on one H200. It:

1. puts the scorer in a venv of its own (`invoice_vlm/requirements-eval.txt`);
2. downloads the dataset when the third argument is not a local directory;
3. starts `vllm serve` with a 3.2 MP image budget;
4. extracts every document with `invoice_vlm/prompt_v4.txt`, thinking off, greedy;
5. scores the predictions with `invoice_vlm.eval` (eval_version 2);
6. prints one JSON line: `doc_exact` with its 95 % CI, `field_accuracy` and `json_valid`.

The headline is channel-weighted: digital 0.7, scan 0.2, photo 0.1. Outputs land in `$EVAL_OUT/<model>-seed<S>/` (default `/tmp/invoice-eval`); `eval/metrics.json` holds every breakdown.

The command needs no token and uploads nothing: it downloads the model, the dataset and pinned pip packages from public sources.

## What the seed changes

Decoding is greedy (temperature 0), so the seed has no sampling to drive. It is passed to the vLLM engine (`--seed`) and with every request. Between seeds, what differs is the server's floating-point reduction order under concurrent batching. The spread over three seeds therefore measures run-to-run noise, not sampling variance.

## The test set

300 documents, generated with seed 9001 from the 10 held-out template families. No training split uses these families:

- albaran_transporte
- billete_viaje
- cuadricula
- factura_plataforma
- invoice_consulting
- iva_columnas
- nomina_recuadros
- ticket_detallado
- ticket_gasolinera
- tienda_centrada

The mix by document type:

| document type | n |
|---|---|
| factura | 180 |
| factura_simplificada | 94 |
| rectificativa | 16 |
| no_factura | 10 |

The mix by channel:

| channel | n |
|---|---|
| digital | 200 |
| scan | 72 |
| photo | 28 |

Generation command:

```bash
uv run --no-project --python 3.12 --with-requirements invoice_vlm/requirements-gen.txt \
  python -m invoice_vlm.gen.build --version official --split fresh_eval --families heldout \
  --mix test --n 300 --seed 9001 --workers 6 --no-parquet --out-root <dir>
```

`labels.jsonl` stores image paths relative to the set (`images/<file>`).

## Fresh items

Change `--seed` in the command above to get a new set of the same distribution. Pass its `<dir>/official/fresh_eval` as the third argument of `run.sh`.

The generator needs:

- CPU only, with no GPU and no API key: 300 documents take about 35 s with 6 workers;
- Python 3.12 with `invoice_vlm/requirements-gen.txt`;
- a system Chrome or Chromium on `PATH` (`google-chrome`, `chromium` or `chromium-browser`), which renders the pages; playwright's own browser download is not used;
- fontconfig with `fonts-dejavu`, `fonts-liberation` and `fonts-urw-base35` (Ubuntu package names). The generator stops at import when one is missing, and names the package.

The generator is the `invoice_vlm/gen` of the submission branch (gen-v5).

Regeneration with the same seed gives byte-identical labels. Images can differ in a few pixels between Chrome builds: in the check, 295 of 300 images were byte-identical, and the other 5 differed in under 0.3 % of pixels.

## Contamination check

```bash
uv run --no-project --python 3.12 --with-requirements invoice_vlm/requirements-eval.txt \
  python -m invoice_vlm.eval.contamination --train <train>/labels.jsonl --eval <test>/labels.jsonl --out report.json
```

The check compares template families, identical labels and same-document labels, and looks for near-duplicate images with a 256-bit pHash. It exits 1 on any overlap.
