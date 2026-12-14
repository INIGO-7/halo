# gen-v4: legibilidad por muestra y realismo de fotos y vencimientos

Rama `gen-v4`. Cada muestra lleva ahora una medida de lo legibles que son sus campos clave a la resolución que ve el modelo. En train, las ilegibles se sustituyen por otras nuevas. En val y test solo se marcan. `train_all.parquet` no se ha tocado.

## Rutas nuevas

Todo está en `~/halo-data/invoices/v4/`:

| ruta | muestras | qué es |
|---|---|---|
| **`train_all_legible.parquet`** | **18.000** | v3 train + v4 train sin las 55 ilegibles, más 55 reemplazos; barajado con seed 4 |
| **`val_all_marked.parquet`** | **900** | el mismo `val_all` (mismas filas y orden), con `legibility` e `illegible` en metadata |
| `eval/test.parquet`, `eval/test_heldout.parquet` | 600 / 300 | v3 test y test_heldout en su orden, con las mismas marcas |
| `train_replace_v3/`, `train_replace_{foreign_no_vat,large_amounts,ticket_boundary}/` | 32 / 11 / 11 / 1 | los reemplazos |
| `<split>/legibility.jsonl` en cada split de v3 y v4 | | `{id, legibility, illegible}` por muestra |

Para el próximo SFT, usa `train_all_legible.parquet` en vez de `train_all.parquet`. Para evaluar sin las ilegibles, filtra `metadata.illegible`. En v3 test y test_heldout no hay ninguna ilegible, así que la métrica de siempre no cambia.

## La medida

`invoice_vlm/gen/legibility.py`. Los campos clave son el total, el número de factura y el NIF del emisor.

- **Altura de mayúscula.** Para cada campo clave, se toma la mediana de la altura ajustada de los glifos de sus dígitos y mayúsculas, en su mejor aparición en la página. El PDF da la altura exacta de cada glifo. La medida de la muestra es el mínimo sobre los campos. Si la muestra no tiene campos clave (no_factura), se usa la mediana de la página.
- **Escala.** La altura se pasa a píxeles del modelo. Para eso se aplica la reducción de la degradación y luego el `smart_resize` de Qwen3.5: factor 32 y `max_pixels` 1.003.520, los de `sft-v3.yaml`.
- **Desenfoque.** `blur_ratio` es la sigma del desenfoque dividida por la altura de mayúscula, medida a la resolución a la que se desenfoca.
- **JPEG.** También se guarda la calidad JPEG.
- **Altura efectiva.** `cap × (1 − 2,5·max(blur_ratio − 0,04, 0))`. Si la calidad JPEG es menor que 40, se multiplica además por 0,9.
- **Ilegible.** Una muestra es ilegible si `blur_ratio ≥ 0,14` o si la altura efectiva es menor que 3,8 px.

En metadata, `legibility` trae `cap_px` (modelo), `cap_px_image`, `blur_ratio`, `jpeg_quality`, `effective_cap_px` e `illegible`.

### Calibración

Revisé a ojo recortes de los campos clave a resolución de modelo, alrededor del corte:

- Lo digital a 5,1 px se lee bien. El primer umbral, 7 px, era demasiado estricto: habría tirado el 12 % de train, casi todo legible.
- Las fotos a 4,3–4,5 px con blur 0,05 y JPEG 43–52 se leen.
- Con blur ≥ 0,15 no se lee nada.
- Blur 0,12 con 4,9 px y JPEG 31 está en el límite y no se lee. Con 5,3–7 px sí se lee.

Las hojas de recortes están en el scratchpad de la sesión; no son datos de repo.

### Cómo se midió lo ya generado

Las imágenes de v3 y v4 no se tocaron. Volví a ejecutar cada muestra con el generador de su commit (`cf700148` para v3, `56c3c5de` para v4) y la misma seed, y medí la página antes de degradar. 189 de las 15.000 imágenes de v3 train salen con unos pocos píxeles distintos (antialias de Chromium, ~0,06 % de píxeles), pero la geometría es la misma. No hubo ningún error.

## Distribución

| conjunto | ilegibles | digital | scan | photo |
|---|---|---|---|---|
| v3 train | 32 / 15.000 (0,21 %) | 0 / 6.031 | 0 / 4.542 | 32 / 4.427 (0,7 %) |
| v4 train (deltas) | 23 / 3.000 (0,77 %) | 0 / 815 | 0 / 819 | 23 / 1.366 (1,7 %) |
| **train_all** | **55 / 18.000 (0,31 %)** | 0 / 6.846 | 0 / 5.361 | 55 / 5.793 (0,9 %) |
| **val_all** | **2 / 900 (0,22 %)** | 0 / 468 | 0 / 226 | 2 / 206 (1,0 %) |
| v3 test | 0 / 600 | 0 / 430 | 0 / 112 | 0 / 58 |
| v3 test_heldout | 0 / 300 | 0 / 208 | 0 / 63 | 0 / 29 |

Por delta de v4:

| delta | train | val |
|---|---|---|
| foreign_no_vat | 11 / 1.000 (photo 3,7 %) | 2 / 100 (photo 6,2 %) |
| large_amounts | 11 / 1.000 (photo 3,6 %) | 0 / 100 |
| ticket_boundary | 1 / 1.000 | 0 / 100 |

Todas las ilegibles son fotos.

## Filtro en el generador

`build.py --illegible {reject,mark}`. Por defecto es `reject` en los splits que empiezan por `train` y `mark` en el resto. Con `reject`, la muestra ilegible se descarta y se genera otra en el mismo canal, así que la mezcla se mantiene. El manifest cuenta `illegible_replaced` e `illegible_marked`.

`combine.py` gana `--annotations` (fusiona JSON lines en metadata por id) y `--drop-illegible`. Sin `--seed`, conserva el orden.

Los 55 reemplazos se generaron con mezcla 0,0,1 y con el perfil y las familias de su origen. Los tickets no pueden ir al 100 % en foto (`PHOTO_SHARE_OF_TICKETS`), así que 5 de los 55 salieron en scan. train_all_legible queda en scan 5.366 y photo 5.788, frente a 5.361 y 5.793. Ninguno de los 55 es ilegible.

## Realismo

- **Encuadre de las fotos.** La página ocupa ahora entre el 72 % y el 95 % del ancho o del alto del encuadre, el mayor de los dos (antes, 60–92 %). Cada foto guarda `frame_fill` y `camera_scale` en la degradación.
- **Vencimiento ↔ forma de pago.**
  - Con «Confirming 60 días», el vencimiento es la fecha de factura + 60 días.
  - Con «Tarjeta» o «Contado», el vencimiento es la fecha de factura.
  - Las condiciones de pago impresas («Pago a N días fecha factura», «Net N», «Due on receipt», «Pago al contado») se reescriben para que digan lo mismo que el vencimiento.
- Esto solo vale para los datos que se generen desde ahora: v3, v4 y train_all_legible conservan sus imágenes, salvo los 55 reemplazos.
