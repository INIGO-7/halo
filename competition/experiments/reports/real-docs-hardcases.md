# Casos difíciles en facturas y tickets españoles: taxonomía priorizada

Fuente: 658 fichas de revisores (`fichas/all.jsonl`): 360 `freq`, 238 `tail` y 60 generadas. El informe no contiene datos literales de ningún documento real. Las categorías y las descripciones son genéricas.

## Método

- **Categorías.** Cada ficha cae en todas las categorías cuya regla se cumple. Una regla busca patrones en el texto normalizado de `difficulty_tags` y `hard_case` (minúsculas, sin acentos) o mira un campo estructurado de la ficha (`dates.issue_vs_other_ambiguous`, `fiscal.*`, `layout.*`, `image_quality.*`, `doc_kind`, `parties.*`). Las reglas recogen el 67 % de las 2.952 apariciones de etiquetas. Lo que queda sin asignar son, casi siempre, etiquetas que aparecen una sola vez, y todas las fichas reales caen al menos en una categoría. Script: `scratchpad/tax.py` de la sesión, no está en el repo.
- **Prevalencia `freq`.** La muestra `freq` tiene 120 documentos de cada modalidad (PDF con texto, PDF escaneado e imagen). Aquí se reponderan a la mezcla real del inbox (779, 779 y 442 de 2.000). El muestreo limita los documentos por organización, así que el resultado se acerca a la frecuencia real pero sobrerrepresenta algo a los clientes pequeños.
- **`tail`.** Es una muestra dirigida: 17 estratos de 14 documentos cada uno. Su porcentaje no estima la población. Solo indica si el caso se concentra en la cola.
- **`gen`.** Es lo que los revisores vieron en 60 documentos generados. Con n = 60, cada documento vale 1,7 puntos. La cobertura real del generador se juzga leyendo el código (columna «Generador»), no por esta cifra.
- **Prioridad.** Se calcula como prevalencia `freq` × riesgo × facilidad:
  - riesgo 3: el error cambia el total, el IVA, el tipo de documento o el JSON entero; 2: estropea un campo; 1: menor;
  - facilidad 3: basta un parámetro o un ajuste de plantilla del generador actual; 2: hace falta una familia, una capa o un cambio de esquema previo; 1: muy difícil de sintetizar bien.
  
  La fórmula no descuenta lo que el generador ya cubre: una categoría «cubierta» puede salir arriba y no pedir trabajo (por ejemplo, `calidad_imagen` o `varios_numeros`).

## Tabla de categorías (ordenada por prioridad)

| # | Categoría | freq % | tail % | gen % | Campo v1 en riesgo | Riesgo | Facilidad | Puntuación | Generador | Acción |
|---|---|---:|---:|---:|---|:-:|:-:|---:|---|---|
| 1 | **Fecha de emisión ambigua entre varias fechas (vencimiento, operación, pedido, pago, impresión, período, por línea)** (`fecha_ambigua`) | 41.0 | 43.3 | 8.3 | issue_date | 3 | 3 | 369 | parcial | Fecha de operación o entrega distinta de la emisión, vencimiento igual o anterior, fechas por línea, fecha de impresión o pago en tickets. |
| 2 | **Varios totales o total ambiguo (bruto/neto, con y sin IVA, total repetido, total arriba, importe en letra)** (`varios_totales`) | 32.3 | 38.2 | 28.3 | total | 3 | 3 | 291 | parcial | Total grande en la cabecera, total en letra, cajas repetidas, cambio o entregado en tickets. |
| 3 | **NIF del emisor fuera de la cabecera, sin etiqueta o en formato raro (pie, lateral vertical, guion, puntos, ES)** (`nif_ubicacion`) | 42.1 | 37.0 | 18.3 | supplier.tax_id | 2 | 3 | 253 | parcial | Familias con el NIF del emisor solo en el pie o en un lateral vertical, sin etiqueta; estilos `dotted` y `spaced` en `format_tax_id`. |
| 4 | **Captura degradada (rotación, perspectiva, sombra, pliegues, desenfoque, térmico desvaído, baja resolución, recorte)** (`calidad_imagen`) | 36.0 | 19.3 | 46.7 | todo el JSON | 2 | 3 | 216 | cubierta | Añadir giro de 180° y transparencia del reverso con texto real; poco más. |
| 5 | **Precios con IVA incluido o sin desglose de IVA** (`iva_incluido`) | 34.9 | 43.3 | 40.0 | lines.unit_price/amount, tax_breakdown | 2 | 3 | 209 | parcial | Facturas con precios IVA incluido, columnas con y sin IVA, o sin desglose (solo total de IVA). |
| 6 | **Número de factura difícil: varios números de documento, números distractores (pedido, IBAN, tarjeta) o máscara rara** (`varios_numeros`) | 30.4 | 25.6 | 0.0 | invoice_number | 2 | 3 | 182 | cubierta | Más máscaras de número (espacios, barras, solo dígitos cortos) y número de la factura rectificada junto al propio. |
| 7 | **Formato numérico (punto decimal, separadores mixtos, 3+ decimales, sin símbolo de moneda)** (`formato_numerico`) | 30.3 | 35.3 | 48.3 | importes y cantidades | 2 | 3 | 182 | parcial | Estilo `1234.56`, mezcla de formatos en una página y negativos con menos final o entre paréntesis. |
| 8 | **Emisor y cliente confundibles (cliente duplicado, dos NIF, factura emitida, persona física, ticket con cliente, marca ≠ razón social)** (`partes_confusas`) | 26.7 | 17.6 | 10.0 | supplier, customer | 2 | 3 | 160 | parcial | Bloque de cliente repetido, logo con marca comercial, ticket con datos de cliente, emisor a la derecha y cliente a la izquierda. |
| 9 | **Tipografía difícil, texto diminuto, densidad muy alta, ticket pequeño en página grande o muchos campos vacíos** (`texto_pequeno`) | 23.5 | 20.2 | 16.7 | lines, tax_breakdown | 2 | 3 | 141 | parcial | Ticket pequeño en el centro de un A4 escaneado y texto legal diminuto. |
| 10 | **Estructura de líneas difícil (agrupadas por albarán, subtotales, sublíneas, multilínea, cantidad en otra línea, filas vacías, muchas líneas)** (`lineas_estructura`) | 31.6 | 32.8 | 41.7 | lines | 2 | 2 | 126 | parcial | Sublíneas que ya suman en la línea madre, cantidad en una línea aparte, filas vacías o a cero, líneas de texto sin importe. |
| 11 | **Rectificativa o abono: signos negativos y referencia a la factura original** (`rectificativa`) | 12.6 | 26.9 | 21.7 | document_type, signo de importes | 3 | 3 | 114 | cubierta | Título «abono», negativos entre paréntesis o con menos final, rectificativa de un ticket. |
| 12 | **Formato de fecha poco común (en letra, mes abreviado, año de 2 cifras, m/d/a, con hora)** (`fecha_formato`) | 17.6 | 30.7 | 13.3 | issue_date | 2 | 3 | 106 | parcial | Añadir formatos `dd-MMM-yy`, `d MMM yyyy` y `yyyymmdd`. |
| 13 | **Elementos superpuestos (sello, anotación manuscrita, marca de agua, subrayado)** (`superposiciones`) | 25.6 | 30.3 | 5.0 | campos tapados o cifras espurias | 2 | 2 | 103 | no | Capa de degradado con sellos, trazos manuscritos y marcas de agua sobre campos que no sean del label. |
| 14 | **Retención IRPF: total a pagar = líquido tras retención** (`retencion`) | 10.6 | 19.3 | 21.7 | withholding, total | 3 | 3 | 95 | cubierta | Retención como línea negativa y tipos menos comunes. |
| 15 | **Falta un campo obligatorio en v1 (sin número de factura, sin NIF del emisor, sin fecha)** (`campo_ausente`) | 9.9 | 19.3 | 0.0 | invoice_number, supplier.tax_id, issue_date | 3 | 3 | 89 | no | Primero hacer anulables `invoice_number` y `supplier.tax_id`; después generar tickets sin NIF y sin número. |
| 16 | **Sin IVA, exento, no sujeto o IVA 0 (con o sin leyenda)** (`sin_iva_exento`) | 14.3 | 34.9 | 10.0 | regime_notes, tax_breakdown | 2 | 3 | 86 | parcial | Régimen no sujeto y IVA 0 sin leyenda (requiere decidir `regime_notes`, ver esquema). |
| 17 | **Descuentos por línea, globales o como línea negativa** (`descuentos`) | 13.0 | 16.4 | 16.7 | lines.discount_pct, lines.amount | 2 | 3 | 78 | cubierta | Descuento como línea negativa y promociones en tickets. |
| 18 | **Otros impuestos o tasas (electricidad, envases, tasa, propina, contador, impuesto especial, IGIC)** (`otros_impuestos`) | 12.7 | 11.3 | 10.0 | tax_breakdown, total (sin sitio en v1) | 3 | 2 | 76 | parcial | Primero ampliar el esquema (`other_charges`); después generar envases y tasas fuera de base. |
| 19 | **Varios tipos de IVA, IVA mixto por línea** (`multi_iva`) | 12.5 | 11.8 | 46.7 | tax_breakdown, lines.vat_rate | 2 | 3 | 75 | cubierta | Nada urgente. |
| 20 | **Documento que no es factura (nómina, recibo, voucher TPV, albarán, proforma, presupuesto, extracto, billete)** (`no_factura`) | 11.9 | 29.4 | 0.0 | document_type (todo el JSON) | 3 | 2 | 71 | no | Negativos generados (nómina, albarán sin precios, proforma, voucher TPV, billete) con la etiqueta de no extraíble. |
| 21 | **Multipágina, suma y sigue, totales o líneas en otra página** (`multipagina`) | 10.9 | 22.7 | 0.0 | total, lines | 3 | 2 | 65 | parcial | Varias imágenes por documento, o páginas separadas en una sola imagen con totales solo en la última. |
| 22 | **Varios documentos en una imagen o PDF (dos tickets, copia, página 2 es otro documento)** (`multi_doc`) | 8.2 | 10.5 | 1.7 | todo el JSON (mezcla de documentos) | 3 | 2 | 49 | no | Composición de dos tickets o de un ticket con su voucher en una foto (con etiqueta de no extraíble o del documento principal). |
| 23 | **Suplidos o provisión de fondos fuera de la base** (`suplidos`) | 4.8 | 12.2 | 5.0 | supplied_expenses, total | 3 | 3 | 43 | cubierta | Provisión de fondos y suplidos con retención en la misma factura (ya hay `combo`). |
| 24 | **Anticipo, pago parcial o pagos a cuenta que cambian el importe final** (`pago_parcial`) | 4.6 | 6.7 | 0.0 | total | 3 | 3 | 41 | no | Línea de anticipo descontado o «pendiente», después de fijar en el prompt qué es `total`. |
| 25 | **Emisor extranjero con ID no español (EIN, VAT UE) o sin NIF válido** (`proveedor_extranjero`) | 6.9 | 26.9 | 0.0 | supplier.tax_id | 2 | 3 | 41 | parcial | Emisor de la UE o de fuera de la UE con su identificador fiscal y leyenda de ISP. |
| 26 | **Idioma distinto del castellano o bilingüe** (`idioma`) | 9.7 | 29.0 | 0.0 | descripciones, etiquetas de campos | 2 | 2 | 39 | no | Vocabularios de rótulos en catalán e inglés, y en bilingüe. |
| 27 | **Recargo de equivalencia** (`recargo`) | 3.9 | 8.4 | 5.0 | tax_breakdown.surcharge_* | 3 | 3 | 35 | cubierta | Nada urgente. |
| 28 | **Captura de pantalla o foto de pantalla con interfaz** (`captura_app`) | 5.1 | 6.7 | 0.0 | todo el JSON | 2 | 2 | 20 | no | Marco de navegador o app alrededor del render. |
| 29 | **Régimen especial: inversión del sujeto pasivo, intracomunitaria, importación, REBU** (`isp_intra`) | 2.3 | 12.2 | 1.7 | regime_notes, tax_breakdown | 2 | 3 | 14 | cubierta | Importación con DUA y REBU (ver esquema). |
| 30 | **Divisa extranjera o conversión a EUR** (`divisa`) | 1.7 | 13.4 | 0.0 | currency, total | 3 | 2 | 10 | no | Primero ampliar `currency`; después generar USD, GBP y CHF con y sin conversión. |
| 31 | **IVA indicado por letra o código (A/B/C) por línea** (`iva_letra`) | 1.5 | 1.3 | 16.7 | lines.vat_rate | 2 | 3 | 9 | parcial | Columna de código de IVA en facturas de mayorista o distribución. |
| 32 | **Factura manuscrita o talonario preimpreso** (`manuscrita`) | 2.9 | 2.5 | 0.0 | todo el JSON | 3 | 1 | 9 | no | Difícil de sintetizar bien: mejor como conjunto de evaluación real. |

### Lectura rápida

- **Huecos de mayor valor, todos fáciles de cerrar en el generador:** fecha de emisión ambigua (sobre todo en tickets), varios totales, NIF fuera de la cabecera, IVA incluido en facturas, partes confundibles y formatos numéricos y de fecha. Juntos aparecen en la mayoría de los documentos reales.
- **Lo que el generador no produce nada:** superposiciones (sellos, manuscrito, marcas de agua), documentos que no son factura, varios documentos en una imagen, idioma, campos ausentes, pago parcial y capturas de app. Los cuatro primeros superan el 8 % en `freq`.
- **Lo que está bien cubierto:** retención, suplidos, recargo, ISP e intracomunitaria, varios tipos de IVA, rectificativas, descuentos y la degradación de imagen. Aquí el generador incluso los sobrerrepresenta: el régimen fiscal especial aparece mucho más en `gen` que en `freq`, lo cual sirve para entrenar, pero conviene vigilar que el modelo no aplique retención o recargo donde no hay.
- **Por dificultad media de los revisores** (1–5, solo en reales), lo más duro son varios documentos en una imagen (4,1), manuscrito, IVA por letra, otros impuestos, multipágina, suplidos y superposiciones (≈3,8–3,9).

## Cobertura del generador, comprobada en el código

Generador `gen-v0` (`semantic.py`, `layout.py`, `formats.py`, `degrade.py`, `build.py`, `sectors.yaml`, `templates/*`). Datos que fijan el alcance:
- solo hay tres tipos de documento;
- `currency` es la constante EUR;
- todo está en castellano;
- `build.py` rechaza cualquier render de más de una página o al que le falte un campo del label en la página;
- el NIF del emisor siempre está en el bloque de la cabecera (macro `party`);
- los regímenes son general, irpf, recargo, isp, intracom y exento.

| Categoría | Cobertura | Qué hay en el código |
|---|---|---|
| `fecha_ambigua` | parcial | Facturas: vencimiento, pedido, albarán, período, fecha de operación y `date_line`. Tickets: solo la fecha y a veces la hora; la fecha alternativa siempre es la misma fecha en otro formato. |
| `varios_totales` | parcial | `has_payable_split` imprime el total de la factura y el total a pagar; subtotal y base siempre. No hay total arriba, importe en letra, total repetido en varias cajas ni importe entregado o cambio. |
| `nif_ubicacion` | parcial | El bloque `party` pone siempre el NIF en la cabecera; el pie legal lo repite en otro formato y con prefijo ES, y hay estilo con guion. No hay NIF solo en el pie, en vertical, sin etiqueta ni con puntos o espacios. |
| `calidad_imagen` | cubierta | `degrade.py`: escaneo y foto con inclinación, perspectiva, sombra, arrugas, ticket térmico desvaído, desenfoque, JPEG, recorte y giro de 90°. |
| `iva_incluido` | parcial | IVA incluido solo en tickets (`prices_include_vat=ticket`); todas las facturas llevan tabla de desglose. |
| `varios_numeros` | cubierta | `_references` y `_document_codes`: pedido, albarán, código de cliente, IBAN, operación, autorización, tarjeta y códigos de artículo. |
| `formato_numerico` | parcial | `NUMBER_STYLES`: coma decimal con o sin miles y `EUR 1,234.56`; precios con 3 a 5 decimales. Falta el punto decimal sin miles, el formato mixto en una misma página y los importes sin símbolo en todos los casos. |
| `partes_confusas` | parcial | Cliente empresa o persona y emisor autónomo; cliente UE en intracomunitarias. Nunca cliente repetido, dos NIF, nombre comercial distinto de la razón social ni ticket con cliente. |
| `texto_pequeno` | parcial | Familia `letra_pequena`, densidades `compact` y `tight`, tickets de 58 mm y familia `retro_matricial`. |
| `lineas_estructura` | parcial | `subtotales_grupo`, `albaran_factura`, descripciones largas y cola de muchas líneas. |
| `rectificativa` | cubierta | 10 % de las facturas, modos total, parcial y rappel, con referencia a la original. |
| `fecha_formato` | parcial | `DATE_FORMATS`: con barras, guiones, puntos, ISO, 2 cifras y en letra. Falta el mes abreviado, el orden mes/día en inglés, la hora en facturas y la fecha pegada sin separadores. |
| `superposiciones` | no | `centrada_firma` dibuja una caja con un texto, no un sello encima. No hay manuscrito, marca de agua ni subrayado (no aparece en ninguna plantilla). |
| `retencion` | cubierta | Régimen `irpf` (profesional, alquiler) con total de la factura y líquido a pagar. |
| `campo_ausente` | no | Siempre hay número, fecha y NIF del emisor; el v1 los exige. |
| `sin_iva_exento` | parcial | Régimen `exento` (formación) con leyenda. No hay no sujeto, IVA 0 sin leyenda ni factura sin IVA de un profesional no sujeto. |
| `descuentos` | cubierta | Descuento por línea (20 % de las facturas) y global (12 %). |
| `otros_impuestos` | parcial | Suministros incluye el impuesto de la electricidad y el alquiler del contador como líneas con IVA; las tasas van como suplidos. No hay envases ni tasas fuera de base, y el v1 no tiene campo para ellas. |
| `multi_iva` | cubierta | Conceptos con tipos distintos dentro de un sector; tabla por tipo. |
| `no_factura` | no | El generador solo produce factura, simplificada y rectificativa. |
| `multipagina` | parcial | 5 % de las facturas: una sola imagen alta con «suma y sigue»; `build.py` rechaza todo render de más de una página. |
| `multi_doc` | no | Una página por muestra. |
| `suplidos` | cubierta | Profesional, construcción y alquiler; suplidos fuera de base. |
| `pago_parcial` | no | No hay anticipos, entregas a cuenta ni sellos de pagado. |
| `proveedor_extranjero` | parcial | Solo el cliente puede ser de la UE (intracomunitaria); el emisor siempre es español. |
| `idioma` | no | Todo en castellano (`words` y `sectors.yaml`). |
| `recargo` | cubierta | Comercio minorista con recargo de equivalencia en el 80 % de las facturas. |
| `captura_app` | no | `factura_plataforma` imita una plataforma, pero no hay capturas con la interfaz de una app. |
| `isp_intra` | cubierta | Construcción (ISP) y SaaS UE (intracomunitaria), con leyendas. |
| `divisa` | no | `currency` es la constante EUR en el esquema y en `label()`. |
| `iva_letra` | parcial | Tickets: `vat_codes` sustituye el tipo por la letra A-E y la tabla final la traduce. En facturas no existe. |
| `manuscrita` | no | Solo una plantilla de fuente matricial; no hay letra a mano. |

## Casos que el esquema v1 no puede representar

Frecuencia real estimada con la muestra `freq` reponderada; `tail` como referencia. «n» cuenta documentos reales en las dos muestras.

| Caso | freq % | tail % | n | Qué falla en v1 | Propuesta |
|---|---:|---:|---:|---|---|
| Documento que no es factura (en total) | 5,1 | 24,8 | 80 | `document_type` solo admite factura, simplificada y rectificativa, y `invoice_number`, `supplier.tax_id` e `issue_date` son obligatorios: el modelo tiene que inventar | **(a)+(b)**: añadir `document_type: "no_factura"` con todo lo demás a null (o un `extractable: false`). Es la ampliación que más rinde |
| · otro no factura (voucher TPV, recibo, billete, justificante) | 3,1 | 7,1 | 31 | igual | (b). Si el billete o el peaje se titula «factura simplificada», se extrae como simplificada |
| · nómina | 0,6 | 8,0 | 21 | igual; además el IRPF y el líquido se confunden con retención y total | (b) |
| · albarán | 0,8 | 3,4 | 11 | igual (sin precios no hay total) | (b). Un «albarán-factura» con IVA se extrae como factura |
| · proforma o presupuesto | 0,0 | 3,4 | 8 | igual | (b) |
| · recibo de cuota, extracto | 0,5 | 2,9 | 9 | igual | (b) |
| Varios documentos en una imagen o PDF | 5,6 | 4,2 | 36 | un objeto por imagen | (b) con marca `varios_documentos`; (a) una lista de documentos solo si producción lo pide |
| Otros impuestos o cargos fuera de la base del IVA (tasas, envases, otros) | 10,2 | 8,4 | 58 | el total no cuadra con base + IVA − retención + suplidos y no hay campo | **(a)** `other_charges` (decimal o null), igual que `supplied_expenses`. El impuesto de la electricidad (1,8 %) y el alquiler del contador (1,6 %) están dentro de la base y caben como líneas: documentarlo en el prompt |
| Falta el NIF del emisor | 5,8 | 10,1 | 47 | `supplier.tax_id` exige `minLength 1` | **(a)** hacerlo anulable |
| Falta el número de factura | 2,8 | 4,2 | 22 | `invoice_number` exige `minLength 1` | **(a)** hacerlo anulable |
| Divisa distinta del euro | 1,3 | 13,0 | 36 | `currency` es constante EUR: un USD se etiqueta como EUR sin aviso | **(a)** `currency` como código ISO 4217 (cambio barato). Si hay conversión, extraer los importes del documento en su divisa |
| Operación no sujeta | 1,9 | 5,5 | 19 | `regime_notes` no tiene `no_sujeto` | **(a)** añadir el valor al enum |
| Tipo de impuesto «otro» (tipos fuera de 21/10/4/0, p. ej. 5 o 2) | 1,4 | 5,0 | 19 | sí cabe (`vat_rate` es decimal libre) | Nada; verificar que el prompt no suponga solo 21/10/4 |
| IGIC o IPSI (Canarias, Ceuta, Melilla) | 0,3 | 0,0 | 1 | se etiquetaría como IVA | **(c)** documentarlo de momento; **(a)** `tax_type` por fila de `tax_breakdown` si entran clientes canarios |
| Importación con DUA | 0,0 | 2,1 | 5 | sin régimen ni campo para el IVA de aduana | **(c)** |
| REBU (bienes usados) | 0,0 | 0,4 | 1 | `regime_notes` no lo admite | **(c)** |
| Descuento global | 1,6 | 4,2 | 15 | no hay campo y las líneas no suman la base | **(c)** documentar que la base de `tax_breakdown` es la que manda (el generador ya lo hace así) |
| Anticipo o pago parcial | 1,2 | 2,5 | 10 | `total` no define si es el total de la factura o lo pendiente | **(c)** fijar en el prompt que `total` es el total de la factura menos la retención y más los suplidos, no lo pagado ni lo pendiente |
| Abono (como tipo de documento) | 1,0 | 3,4 | 11 | sí cabe como `rectificativa` en negativo | Nada; documentarlo en el prompt |
| Emisor extranjero (VAT UE, EIN u otro) | 6,2 | 23,9 | 80 | sí cabe (`tax_id` es texto libre) | Nada; documentar que se copia el identificador sin el prefijo de país, o con él, y elegir una sola regla |

**Recomendación sobre el esquema.** Hacer un v2 pequeño en vez de dejarlo fuera de alcance:
1. Añadir `document_type: "no_factura"` (los demás campos a null).
2. Hacer anulables `invoice_number`, `supplier.tax_id` e `issue_date`.
3. `currency` como código ISO.
4. Añadir `other_charges`.
5. Añadir `no_sujeto` a `regime_notes`.

Esos cinco cambios cubren la unión de los casos de la tabla que hoy obligan al modelo a inventar o a callar un importe: el 25 % de la frecuencia real (el 51 % de `tail`), ya descontados los solapes. Lo demás (IGIC, DUA, REBU, pago parcial, descuento global) se documenta en el prompt y queda fuera de alcance.
