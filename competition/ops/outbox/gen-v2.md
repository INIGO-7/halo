# gen-v2: generador más difícil y dataset v2

- **Qué hay:** rama `gen-v2` (sale de `origin/work`, con `origin/eval-v1` fusionado). Hay 30 familias de plantilla, 24 de factura y 6 de ticket. Las 6 reservadas (20 %) son `cuadricula`, `factura_plataforma`, `iva_columnas`, `tienda_centrada`, `ticket_detallado` y `ticket_gasolinera`. Los ficheros SFT usan `prompt_v2.txt`, y el `manifest.json` de cada split registra el prompt.
- **Particiones:** train y test usan las 24 familias de train. val usa las 30: 125 de sus 600 muestras son de las 6 reservadas (`metadata.family_split`). test_heldout usa solo las 6 reservadas.
- **Más difícil que v1:**
  - **Plantillas:** 18 familias nuevas: cabecera lateral, subtotales intermedios, IVA en columnas, letra de 7–8 pt, conceptos en dos filas, estilo matricial, condiciones de pago como distractor y 4 tickets nuevos (restaurante, gasolinera, supermercado y TPV).
  - **Distractores junto a los campos clave:** pedido, albarán, código de cliente, IBAN, una segunda fecha en otro formato, el NIF repetido con otro formato y el VAT, y «Total factura» junto a «Total a pagar».
  - **Fechas** (pista de eval-v1):
    - Formatos numéricos ambiguos: en train, `dd-mm-yy` 1311, `dd/mm/yy` 1261, `yyyy-mm-dd` 1077, `dd-mm-yyyy` 639, `dd/mm/yyyy` 629, `dd.mm.yyyy` 641; el mes en letra baja a 442.
    - Emisión y vencimiento en la misma línea, ya sea en la fila de datos o en una línea «fecha · vencimiento · periodo facturado» de las leyendas. Está activo en 2932 muestras de train.
    - Fechas distractoras: pedido, albarán, periodo facturado y fecha de operación.
    - Fuentes estrechas (`Liberation Sans Narrow`, `Nimbus Sans Narrow`).
  - **Casos semánticos:** rectificativas totales, parciales y de abono (7 % en train); descuento global, suplidos y retención en la misma factura (176 en train); conceptos largos.
  - **Varias páginas:** son ~3 % de las facturas. Se representan como una sola imagen alta de ancho A4, con «Suma y sigue · Página 1 de 2» y «Suma anterior», y el total va al final. Elegí esto para respetar el contrato de una imagen por documento.
- **Degradación:** el 50 % de scan/photo es «dura»: menos resolución efectiva, JPEG con calidad 18–40 en scan y 30–55 en photo, tickets térmicos desvaídos, sombras fuertes, perspectiva de 0,07–0,13 y recortes dentro de la página. Los recortes no entran en la caja donde están impresos los campos de la etiqueta, y la reducción de escala nunca deja su letra por debajo de 13 px. Esa caja sale del render limpio, antes de degradar.
- **Ejecutar:** `python -m invoice_vlm.gen.build --version v2 --seed 2 --split <s> --n <n>`. Para val añade `--families all`.
- **v2** (`~/halo-data/invoices/v2/`, un parquet por split con las imágenes embebidas, tiempos con 6 CPUs):

  | split | muestras | parquet | tiempo | digital/scan/photo | normal/dura |
  |---|---|---|---|---|---|
  | train | 6.000 | 1,3 GB | 752 s | 2386/1817/1797 | 1744/1870 |
  | val | 600 | 146 MB | 50 s | 412/118/70 | 102/86 |
  | test | 600 | 134 MB | 47 s | 411/133/56 | 90/99 |
  | test_heldout | 300 | 76 MB | 26 s | 202/68/30 | 50/48 |

  Líneas en train: 1-5 = 2997, 6-15 = 1924, 16-30 = 729, 31+ = 350. Régimen en train: general 1795, simplificada 1575, irpf 1022, recargo 458, exento 408, isp 397, intracom 345. Rectificativas: 431 en train.
- **Comprobado:**
  - 100 % de las etiquetas valida contra el esquema, sin errores aritméticos y sin errores de la convención de signo. Por ejemplo, retención positiva, salvo en rectificativa; precio unitario siempre positivo.
  - Ninguna etiqueta repetida entre train y los otros tres splits.
  - Los parquets cargan con `datasets` y la imagen se reconstruye idéntica píxel a píxel.
  - Pasan los 103 casos de los tests del generador (`pytest invoice_vlm/tests/test_gen_*.py`); 68 son nuevos y cubren el recorte y la reducción de escala.
- **Generado desde:** el commit `09387c2a` de `gen-v2`. Los códigos opacos (referencia, verificación, firma, QR, operación, autorización, tarjeta, mesa y códigos de artículo) se sortean ahora por documento. Antes salían del número de factura y de `factura_plataforma`, que eran casi constantes.
- **Problemas:**
  - **Sector y plantilla:** no están ligados, así que puede salir un ticket de restaurante con productos de gasolinera.
  - **Texto del PDF:** en ~1 % de las muestras el texto del PDF pierde un espacio en mayúsculas («LA API» → «LAAPI»). Esas muestras se regeneran.
  - **Validación de familia:** ahora descarta una familia solo si fallan más de 2 de 10 muestras.
  - **Render no determinista:** ~1 % de las imágenes digitales no sale idéntico byte a byte entre dos ejecuciones con la misma semilla, por el render de Chromium. Las etiquetas sí son deterministas.
  - **v1 no reproducible:** v1 ya no se reproduce con este código, porque el muestreo cambió.
- **Prompt:** propongo añadir a `prompt_v2` lo siguiente: «issue_date es la fecha de expedición de la factura, no la de operación, entrega o vencimiento; total es el importe final a pagar (el "Total a pagar" o "Líquido a percibir" si aparece), no el "Total factura" antes de retención y suplidos». No lo he cambiado.
- **Hoja de contacto:** `~/halo-data/invoices/v2/contact_sheet.png`, con 16 muestras de train.
- **Siguiente:** medir el modelo base zero-shot sobre val y test_heldout de v2 para comprobar que ya no satura, y ligar las familias de ticket a sus sectores.
