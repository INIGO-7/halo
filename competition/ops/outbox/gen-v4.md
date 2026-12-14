# gen-v4: delta de 3.000 documentos sobre v3

Rama `gen-v4`, que sale de `gen-v3`. Los datos actuales salen del commit que regenera v4 con la regla de regime_notes (ver «Regla de regime_notes»). Sale de los tres huecos que encontró el análisis de errores de sft-v2-002. El resto del pipeline no cambia: mismo esquema v2, mismo `prompt_v3.txt` y mismo formato parquet (`messages`, `images`, `metadata`).

## Rutas

Todo está en `~/halo-data/invoices/v4/`:

| ruta | muestras | tamaño |
|---|---|---|
| **`train_all.parquet`** | **18.000: v3 train + v4 train, barajado con seed 4** | **2,0 GB** |
| **`val_all.parquet`** | **900: v3 val + v4 val, barajado con seed 4** | **103 MB** |
| `train/train.parquet` | 3.000 (los tres deltas, barajados) | 293 MB |
| `val/val.parquet` | 300 (100 por delta) | 31 MB |
| `train_foreign_no_vat/`, `train_large_amounts/`, `train_ticket_boundary/` | 1.000 cada uno | 127 / 144 / 45 MB |
| `val_foreign_no_vat/`, `val_large_amounts/`, `val_ticket_boundary/` | 100 cada uno | 15 / 15 / 5,5 MB |

Para entrenar basta con `train_all.parquet`; se evalúa con `val_all.parquet`. Los ids empiezan por el nombre del delta (`train_foreign_no_vat-4-000123`), así que no chocan con los de v3. El val de v4 mide los tres huecos por separado: cada muestra lleva su delta en el id. La seed es 4; v3 usó 3.

## Los tres deltas

1. **`foreign_no_vat`: facturas extranjeras sin IVA.**
   - Son 1.000 facturas en USD 483, GBP 325 y CHF 192, de emisores de EE. UU., Irlanda, Reino Unido o Suiza.
   - Las plantillas son inglesas (`invoice_saas`, `invoice_uk_letterhead`) y una nueva bilingüe, `invoice_bilingue` («Factura / Invoice»).
   - El label lleva vat_rate "0" en todas las líneas y una fila de tax_breakdown con tipo "0" y cuota "0.00".
   - regime_notes es `no_sujeto` (363), `inversion_sujeto_pasivo` (361) o null cuando no se imprime ninguna leyenda (276).
   - En 491 de las 1.000 no se imprime nada de IVA: ni columna, ni fila, ni resumen. El label sigue con "0".
   - Las facturas extranjeras sin IVA traen una leyenda en inglés («VAT not applicable», «Outside the scope of VAT»…) en el 60 % de los casos. Las de reverse charge siempre la traen.
   - Hay importes grandes en 932 de las 1.000.
2. **`large_amounts`: importes de 4 a 6 cifras con separador de miles.**
   - Son 1.000 facturas y rectificativas con base de 1.000 a 600.000. El escalado reparte el factor entre la cantidad (pedidos más grandes) y el precio.
   - Formatos: ES con separador `es_grouped` / `es_grouped_eur` (665) y EN `en_eur_prefix` / `en_grouped` (335).
   - El 98 % tiene un total ≥ 1.000; el resto son rectificativas parciales.
   - El label siempre va normalizado (`"58062.24"`). Las líneas de solo importe mantienen quantity "1".
3. **`ticket_boundary`: la frontera entre ticket y `no_factura`.**
   - Hay 766 tickets `factura_simplificada`: 765 en foto y 235 en escaneo, el 75 % en calidad dura. La calidad dura combina:
     - térmico desvaído;
     - recorte que llega hasta los campos;
     - arrugas en el 90 % de las fotos (en v3, el 60 %);
     - JPEG agresivo;
     - sombras.
   - Los negativos son 234 `no_factura` con aspecto de ticket:
     - albarán sin precios en rollo térmico (102);
     - presupuesto en rollo térmico (78);
     - comprobante de pago con tarjeta (54).
   - Los dos primeros usan la familia nueva `ticket_no_fiscal`, con «NO VÁLIDO COMO FACTURA» y similares.

val usa también las familias reservadas: `invoice_consulting`, `ticket_detallado`, `ticket_gasolinera`, `billete_viaje` y las facturas reservadas. Fuera de val no se usan.

## Regla de regime_notes

Sigue las etiquetas del test real: regime_notes solo se rellena si el documento imprime una leyenda de régimen. «VAT not applicable» o «no sujeto» → `no_sujeto`; «Reverse charge» o «inversión del sujeto pasivo» → `inversion_sujeto_pasivo`; sin leyenda, null. El tipo "0" se mantiene siempre.

- **Generador:** `Document.label()` pone null cuando la leyenda no se imprime. v4 se ha regenerado con las mismas seeds: las imágenes salen idénticas y solo cambian esos labels (20 en val y 276 en train de `foreign_no_vat`, más 17 en `large_amounts`).
- **v3:** las 225 `foreign_zero` de train no imprimían ninguna leyenda, porque el código de v3 no tenía leyendas para ellas, y ya llevaban null. Cumplen la regla tal como están. Los parquets de v3 no se han tocado.

## Comprobado

- Las 3.300 etiquetas de v4 validan contra `schema_v2.json`, y también las 18.000 de `train_all` y las 900 de `val_all`.
- `train_all` y `val_all` no tienen ids duplicados, y sus imágenes decodifican.
- En los dos, toda factura extranjera cumple la regla: tipo "0" en lines y tax_breakdown, y regime_notes según la leyenda impresa.
- No hay errores aritméticos ni de la convención de signo.
- Los parquets cargan con `datasets`, también los combinados, con imágenes idénticas píxel a píxel y el prompt `prompt_v3`.
- Ningún label (salvo los `no_factura`) se repite entre el train de v4 y el val de v4, ni con el train, val, test o test_heldout de v3.
- Pasan los 873 casos de `pytest invoice_vlm/tests/test_gen_*.py`. Entre ellos hay tests nuevos de dos convenciones y de `combine` (barajado reproducible, rechazo de ids duplicados y de labels fuera del esquema):
  - tipo "0" y regime en las facturas extranjeras;
  - aritmética y cantidad "1" con importes grandes.
- Stress sin fallos de las familias de factura e inglés con el perfil de importes grandes (12 por familia) y de tickets y no-facturas en rollo (20 por familia).

## Ejecutar

Los perfiles están en `invoice_vlm/gen/profiles/v4_*.yaml`. Las perillas nuevas de `distributions.py` tienen valores por defecto que reproducen v3, menos el label de `foreign_zero`:

- `foreign_reverse_charge`
- `foreign_zero_legend`
- `foreign_vat_hidden`
- `large_amounts`
- `photo_wrinkles_ticket`

Ejemplo:

```
python -m invoice_vlm.gen.build --version v4 --seed 4 --split train_foreign_no_vat --n 1000 --families train \
  --mix train --profile invoice_vlm/gen/profiles/v4_foreign_no_vat.yaml \
  --family-names invoice_saas invoice_uk_letterhead invoice_bilingue invoice_consulting
```

Los combinados se generan con `python -m invoice_vlm.gen.combine --seed 4 --out v4/train_all.parquet v3/train/train.parquet v4/train/train.parquet`. Este comando valida el esquema, rechaza ids duplicados y escribe en bloques de 1.000 filas, porque Arrow no admite columnas de más de 2 GiB.

`large_amounts` usa todas las familias `invoice` e `invoice_en`. `ticket_boundary` usa los tickets más `voucher_tpv` y `ticket_no_fiscal`, con `--mix 0,0.3,0.7`. Cada split tarda 2–3,5 min con 6 CPUs.

## Problemas

- **Negativos en `ticket_boundary`:** son el 23 % en train y el 18 % en val. Apunté al 30 %. Se sube con `no_factura` en el perfil.
- **Divisas:** solo hay USD, GBP y CHF. No he añadido otras porque cada una necesita sus datos bancarios y su formato de identificador fiscal.
- **Billetes de transporte en train:** el sector transporte cae en las plantillas genéricas de ticket, porque `billete_viaje` está reservada. Sale un billete de autobús con «Mesa nº 1». Ya pasaba en v3.
- **Precios grandes poco realistas:** escalar algún concepto barato da precios unitarios raros, como un bocadillo a 66 €. Los números son correctos y coherentes.

Hoja de contacto: `~/halo-data/invoices/v4/contact_sheet.png`, con 4 muestras de cada delta en mosaicos de 1.000 px.
