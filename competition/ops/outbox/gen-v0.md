# gen-v0 → v1: generador sintético de facturas y tickets

- **Qué hay:** `invoice_vlm/gen/` en 3 capas con semilla propia: semántica (10 sectores, 244 conceptos, 7 regímenes), layout (10 familias de factura y 2 de ticket en `templates/`, sin tocar código) y render (digital/scan/photo con OpenCV). Reservadas: `factura_plataforma`, `tienda_centrada`, `ticket_detallado`.
- **Ejecutar** (host): `PYTHONPATH=$PWD uv run --no-project --python 3.12 --with-requirements invoice_vlm/requirements-gen.txt python -m invoice_vlm.gen.build --version v1 --split train --n 6000 --seed 1`. Eval fresca: `--split fresh_eval --families heldout --mix test --n 500 --seed N`. Tests: `pytest invoice_vlm/tests`.
- **Salida por split** (`~/halo-data/invoices/<ver>/<split>/`): imágenes, `labels.jsonl`, `sft.jsonl`, `<split>.parquet` (imágenes embebidas; `conversation_field: messages`, `images_field: images`; todas las partes `{type,text,image}`) y `manifest.json`.
- **Validación:** 100 % de etiquetas contra `schema_v1.json` y 0 errores aritméticos en v0 y v1. Visibilidad: cada campo se busca impreso en el texto del PDF; si no aparece, se remuestrea.
- **v1, parquet (tiempo con 6 CPUs):**
  - train: 6.000 muestras, 1,8 GB, 652 s.
  - val y test: 600 cada uno, 154 MB, 40 s.
  - test_heldout: 300, 82 MB, 23 s.
- **Canal (dig/scan/photo):** train 2376/1763/1861, val 424/107/69, test 427/114/59, test_heldout 203/75/22.
- **Régimen en train:** general 1690, simplificada 1584, irpf 1127, recargo 497, isp 386, exento 370, intracom 346. En val/test/heldout las proporciones son parecidas (detalle en cada `manifest.json`).
- **Líneas (1-5/6-15/16-30/31-40):** train 3035/2021/782/162, val 290/195/96/19, test 261/245/77/17, test_heldout 163/95/35/7.
- **Comprobaciones:** 0 etiquetas repetidas entre train y val/test/test_heldout. Los parquets cargan con `datasets` 5.2 como struct y la imagen sale idéntica píxel a píxel.
- **Problemas:** DNI/NIE aleatorios con letra válida, sin vínculo con nadie, aunque alguno puede coincidir con uno real. Solo hay documentos de una página. Hay 1 de 960 fallos de texto en `serif_profesional`, que se remuestrea.
- **Siguiente:** primer SFT con `train.parquet` y `val.parquet`. Más familias de plantilla, documentos multipágina y casos de rectificativa parcial.
