# Contrato de evaluación, `eval_version` 1 (CONGELADO el 2026-12-11)

Código: `invoice_vlm/eval/`. Tests: `invoice_vlm/tests/`. Lo aprobó el usuario el 2026-12-11; desde entonces, cualquier cambio en cómo se calcula una métrica sube `EVAL_VERSION` (`invoice_vlm/eval/__init__.py`).

## Prompt
Todo run nuevo usa `invoice_vlm/prompt_v2.txt` (por defecto en `score_model`; `--prompt` lo cambia). `prompt_v1.txt` se conserva solo para los modelos entrenados con él: un modelo se evalúa con el prompt con el que se entrenó: con `--adapter`, `--prompt` es obligatorio y `run.json` registra cuál fue. El prompt v2 corrige el desajuste con el esquema (`supplier`, `customer` y `withholding` son siempre objetos con sus dos claves) y fija el signo de la retención. El esquema v1 no cambia.

## Entradas
- `labels.jsonl`: una línea por documento con `id`, `image` (ruta absoluta o relativa al fichero), `label` (esquema v1) y, opcionales, `channel` (`digital` | `scan` | `photo`), `template_family` y `regime`.
- `predictions.jsonl`: una línea por documento con `id` y `raw` (el texto crudo del modelo), más `input_tokens`, `output_tokens`, `latency_s`, `cost_usd` y `error`. Si falta la predicción de un id, cuenta como fallo. Si aparece un id que no está en las etiquetas, el script se para con un error.

## Extracción del JSON (igual para todos los modelos)
1. Se quitan los bloques `<think>…</think>` cerrados y los espacios de los extremos.
2. Se prueban, por este orden: el texto entero; cada bloque de código (```` ```json ```` o ```` ``` ````); y el tramo que va del primer `{` al último `}`.
3. Gana el primer candidato que parsea como objeto JSON. No se repara nada (ni comas finales ni comillas).

## Métricas por documento
- `json_valid`: hay objeto y cumple `schema_v1.json`. `json_parsed`: hay objeto, cumpla o no el esquema.
- Campos: se leen de cualquier objeto parseado, aunque no cumpla el esquema; sin objeto, todos cuentan como error.
  - NIF/CIF: en mayúsculas y sin espacios, guiones, puntos ni barras; coincidencia exacta.
  - Importes y tipos: se aceptan `,` o `.` como separador decimal y separadores de miles; tolerancia de 0,01, incluida. `null` solo coincide con `null`, salvo en los cargos opcionales (retención, suplidos, recargo de equivalencia), donde `null` y 0 significan lo mismo y coinciden.
  - Fecha: ISO exacta.
  - Número de factura: en mayúsculas y sin espacios; los guiones y las barras se conservan.
  - Nombres: en mayúsculas, sin tildes ni puntuación y sin S.L., S.L.U., S.A., S.A.U., S.COOP. ni C.B.; aciertan si quedan iguales o con una similitud ≥ 0,9 (Ratcliff/Obershelp).
  - `tax_breakdown`: mismo número de filas y, tras ordenar las de ambos lados por (tipo, recargo, base), las cinco cifras de cada fila coinciden.
- Líneas: emparejamiento húngaro con coste 1 − similitud de la descripción normalizada; el importe solo desempata entre líneas con la misma descripción. Un par cuenta como acierto si la similitud es ≥ 0,7. De ahí salen la precisión, el recall y el F1 de línea (micro) y la exactitud del importe en los pares emparejados.
- **`doc_exact` (métrica principal):** acertar el NIF del proveedor, la fecha, el número, el total y el desglose de IVA. `doc_exact_valid` exige además `json_valid`.
- `arith_consistent` (sin etiqueta), con una tolerancia de 0,01 por término impreso:
  - en cada fila, cuota = base × tipo y recargo = base × tipo de recargo, con un paso de redondeo por cada línea de ese tipo (IVA redondeado línea a línea);
  - las líneas de cada tipo suman la base, o la base más los impuestos si los precios llevan el IVA incluido. Se admite un descuento global, el mismo factor (0, 1] para todos los tipos, porque el esquema v1 no tiene campo para él. Es una sola lectura para todo el documento;
  - total = Σ(base + IVA + recargo) − retención + suplidos.

  La misma comprobación aplicada a las etiquetas (`label_arith_consistent`) sirve para auditar el generador.

## Diagnóstico (fuera de las métricas versionadas)
- `diagnostics.tax_id_check_digit_valid`: % de NIF/NIE/CIF (con o sin `ES`) e IVA DE/FR/IT/PT predichos, de proveedor y cliente, cuyo dígito de control es válido. Los formatos sin dígito conocido no cuentan. No necesita etiqueta, así que también sirve con documentos reales. Añadirlo o cambiarlo no sube `eval_version`.

## Agregados
- Cifra principal: media ponderada por canal (digital 0,7, scan 0,2, photo 0,1; si falta algún canal, los pesos se renormalizan y la salida lo dice). El IC es bootstrap percentil al 95 %, con 1.000 réplicas, remuestreando documentos dentro de cada canal, y semilla 0. Un canal desconocido para el script da error.
- Desgloses por canal, por régimen, por tramos de número de líneas (0, 1-3, 4-10, 11-25, 26+) y por plantilla vista o nueva (con `--train-labels`).
- Coste y latencia: media, p50 y p95 de tokens y de segundos por documento, y €/1.000 documentos (USD × `--eur-per-usd`, 0,86 por defecto, que queda registrado).
- Salidas: `metrics.json`, `summary.md` y `per_doc.jsonl`.

## Contaminación
`python -m invoice_vlm.eval.contamination --train … --eval … --out …` comprueba cuatro cosas: que no se compartan `template_family` (val y test las comparten por diseño; `test_heldout`, no), que no haya etiquetas idénticas, que no haya dos etiquetas del mismo documento (mismo NIF de proveedor y número, o mismo total y, con 3 líneas o más, Jaccard de líneas ≥ 0,8) y que no haya imágenes casi duplicadas (pHash de 256 bits, distancia ≤ 6). El pHash de 64 bits no sirve: dos tickets distintos de familias distintas quedaban a distancia 4. Dos documentos cortos de una misma plantilla pueden quedar a distancia ≤ 6 sin ser el mismo, así que un aviso de imagen se revisa a ojo. Si encuentra algo, sale con código 1. No es una métrica, así que cambiarla no sube `eval_version`.

## Decisiones del usuario (2026-12-11)
1. **`null` ≡ 0 en los cargos opcionales** (retención, suplidos, recargo): aprobado. Ambos dicen que el cargo no está.
2. **Signo de la retención:** `withholding.amount` es la magnitud positiva que se resta del total; solo va en negativo en una rectificativa, donde también van en negativo las cantidades, los importes de línea, las bases, las cuotas y el total (el precio unitario sigue en positivo). Es la convención de las etiquetas v0 y v1, la dice el prompt v2 y la comparación es estricta: un signo distinto es un error de campo y rompe `arith_consistent`.
3. **Prompt frente a esquema:** se corrige el prompt (v2), no el esquema.
4. **Plantilla vista o nueva:** el desglose se mide en val (`--train-labels <train>/labels.jsonl`). Para que tenga las dos ramas, val necesita familias reservadas además de las vistas.
5. **Tolerancias:** aprobadas (0,01 €, similitud de nombre ≥ 0,9, similitud de línea ≥ 0,7).
