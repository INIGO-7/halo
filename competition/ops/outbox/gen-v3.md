# gen-v3: generador con esquema v2 y dataset v3

## Qué hay

Rama `gen-v3`, con `origin/work` fusionado. Incluye el esquema v2 (`schema_v2.json`) y el `prompt_v3.txt` de dca0234c, que ya trae la convención para líneas sin cantidad. Las etiquetas salen en esquema v2 y los ficheros SFT usan `prompt_v3.txt`. El `manifest.json` de cada split registra el prompt.

Hay 44 familias. La tabla da cuántas son de cada tipo y cuáles están reservadas:

| tipo | familias | reservadas |
|---|---|---|
| factura | 24 | `cuadricula`, `factura_plataforma`, `iva_columnas`, `tienda_centrada` |
| ticket | 8 | `ticket_detallado`, `ticket_gasolinera`, `billete_viaje` |
| factura en inglés | 3 | `invoice_consulting` |
| no_factura | 9 | `nomina_recuadros`, `albaran_transporte` |

En total hay 10 familias reservadas. train y test usan las 34 restantes. val usa las 44: 130 de sus 600 muestras salen de familias reservadas (`metadata.family_split`). test_heldout usa solo las 10 reservadas.

## Esquema v2

- **`no_factura`:** 7,4 % de train. La etiqueta va entera a null, con `lines` y `tax_breakdown` vacíos. Son 7 subtipos: albarán sin precios 214, nómina 209, presupuesto 157, comprobante de TPV suelto 175, proforma 136, recibo de cuota 126 y extracto bancario 86.
- **Trampas:**
  - un albarán-factura con precios e IVA es `factura`;
  - una «Factura proforma» es `no_factura`;
  - un ticket de peaje o un billete de autobús o tren titulado «factura simplificada» es `factura_simplificada`.
- **Divisa:** el 4,6 % de train va en USD 373, GBP 191 o CHF 133. El emisor es extranjero, con EIN, VAT de Irlanda o del Reino Unido o UID suizo. El texto va en inglés, con fechas en inglés (también `mm/dd/yyyy`) y números `1,234.56`. Son a 0 % de IVA, con leyenda de reverse charge (`inversion_sujeto_pasivo`) o sin ella.
- **`other_charges`:** 4,6 % de train. Son tasas, envases retornables, fianzas, ecotasas y propinas, también en tickets de hostelería. Van fuera de la base y después de la línea del total bruto. El total sigue la fórmula de la descripción del esquema.
- **Campos ausentes:** el 2,7 % de train (404) son tickets sin número (300) o sin NIF del emisor (349). En la etiqueta, ese campo va a null.
- **`no_sujeto`:** 198 facturas, con su leyenda (art. 7 o art. 69 LIVA).
- **Líneas sin cantidad ni precio unitario:** el 24 % de las facturas de train (2.438 de 10.027) imprimen solo concepto e importe, o concepto, tipo e importe. La etiqueta lleva quantity "1" y unit_price = amount. Cuando no hay columna de tipo, lleva el tipo único del documento. No hay ningún null dentro de `lines` ni de `tax_breakdown`. Quedan fuera las rectificativas, las facturas en divisa, las multipágina y las 2 familias que no usan la tabla compartida, así que no llega al 30 %.

## Realismo, según `real-docs-realism.md` y `real-docs-hardcases.md`

- **Fechas de emisión ambiguas:** el documento puede traer además vencimiento, pedido, albarán, periodo, operación, impresión o reimpresión y pago. En tickets hay fecha de reimpresión, comprobante de tarjeta y fecha del viaje. En las superposiciones, los sellos y las notas manuscritas llevan fechas posteriores. Los formatos incluyen `05-mar-25` y `5 mar 2025`.
- **Logos y nombres comerciales:**
  - Hay logos SVG procedurales en el 55 % de las facturas y el 30 % de los tickets, con la cabecera «logo a la izquierda, datos a la derecha».
  - Los nombres comerciales se generan por sector y se imprimen junto a la razón social. La etiqueta lleva la razón social.
  - Dirección, prefijo telefónico, código postal y dominio de correo coinciden con la provincia.
- **Superposiciones:**
  - Solo en scan y photo: sello (845), nota manuscrita (758), visto bueno (349) y círculo alrededor de un importe (26).
  - En cualquier canal: marca de agua (579).
  - Ningún sello ni trazo toca ninguna aparición de un campo de la etiqueta.
- **Varios documentos por imagen:** 239 tickets escaneados de train están sobre un A4. En 86 de ellos aparece al lado su comprobante de tarjeta suelto.
- **Pie, tickets y degradación:**
  - El pie va al final de la hoja, con «Página 1 de 1» y bloque de IBAN, y los textos legales varían.
  - Los tickets llevan hora, total a doble altura y fuentes estrechas.
  - Los escaneos y las fotos están ajustados al real: 96–150 dpi en digital, escáner de mediana 200 dpi, fotos de móvil de 1.000–1.600 px de ancho con fondo de mueble.

## v3

Los datos están en `~/halo-data/invoices/v3/`, con un parquet por split y las imágenes embebidas. Los tiempos son con 6 CPUs.

| split | muestras | parquet | tiempo | digital/scan/photo | limpia/normal/dura |
|---|---|---|---|---|---|
| train | 15.000 | 1,8 GB | 1.778 s | 6031/4542/4427 | 6031/4475/4494 |
| val | 600 | 75 MB | 48 s | 404/137/59 | 404/100/96 |
| test | 600 | 76 MB | 43 s | 430/112/58 | 430/96/74 |
| test_heldout | 300 | 39 MB | 21 s | 208/63/29 | 208/51/41 |

Tipos en train: factura 9.138, factura_simplificada 3.870, no_factura 1.103, rectificativa 889.

Líneas por documento en train: 1–5 = 12.551, 6–15 = 1.658, 16–30 = 217, 31+ = 574. Hay 3.592 documentos con una sola línea.

Los parquets pesan menos que en v2 porque las imágenes se rasterizan ahora a unos 1.000 px de ancho, como las reales.

## Comprobado

- Las 16.500 etiquetas validan contra `schema_v2.json`.
- No hay errores aritméticos con la fórmula v2 del total.
- No hay errores de la convención de signo.
- Ninguna etiqueta de train se repite en val, test ni test_heldout.
- Los parquets cargan con `datasets`, la imagen se reconstruye idéntica píxel a píxel y el prompt es `prompt_v3`.
- Pasan los 868 casos de `pytest invoice_vlm/tests/test_gen_*.py`. Cubren superposiciones, la composición en A4, el módulo `no_factura`, las fechas y números en inglés, la fórmula del total y la convención de las líneas sin cantidad.
- Un stress de las familias × 20 muestras terminó sin fallos.

## Ejecutar y origen

Se ejecuta con `python -m invoice_vlm.gen.build --version v3 --seed 3 --split <s> --n <n>`; para val se añade `--families all`. Las frecuencias se cambian sin tocar código con `--profile <yaml>` (`invoice_vlm/gen/distributions.py`).

Generado desde el commit `cf700148` de `gen-v3`.

## Problemas

- **`no_factura` en test_heldout:** solo son 14, porque las únicas familias reservadas de ese tipo son una nómina y un albarán.
- **`no_factura` en train:** queda en el 7,4 %, por debajo del 8–10 % pedido. Para subirlo basta con `--profile` y `probabilities: {no_factura: 0.12}`.
- **Plantilla y sector en tickets:** las familias genéricas no están ligadas al sector. Puede salir un ticket de restaurante con productos de gasolinera. Los peajes y los billetes sí tienen familia propia.
- **Nombres de empresa:** un 25 % viene del `company()` de Faker, que a veces da nombres como «Banca Privada … S.A.» en un supermercado.
- **ERP denso y NIF fuera de la cabecera:** no he añadido plantillas nuevas de este estilo. Hay familias densas de 6,5–8 pt y el NIF se repite en el pie.

## Siguiente

Medir el SFT v2 sobre val, test_heldout y el test real. Con sus fallos, decidir si suben `no_factura`, las líneas de solo importe o las plantillas densas de ERP.

Hoja de contacto: `~/halo-data/invoices/v3/contact_sheet.png`, con 16 muestras de train a 1.000 px de ancho cada una.
