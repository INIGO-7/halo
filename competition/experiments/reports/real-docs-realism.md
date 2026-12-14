# Documentos reales frente al generador: distribución y realismo (11 dic)

Este informe solo contiene agregados y patrones abstractos de documentos reales privados (con permiso, bajo NDA), sin ningún dato literal. Los documentos viven fuera del repo (decisión del 11 dic en `DECISIONS.md`). La taxonomía de casos difíciles y los huecos del esquema están en [real-docs-hardcases.md](real-docs-hardcases.md).

## Material y método

- **Corpus:**
  - `inbox`: 2.000 documentos de producción, estratificados por organización (140 organizaciones). 779 son PDF con texto, 779 PDF escaneados y 442 imágenes. Esa mezcla de formatos viene de cómo se construyó la muestra y no es la frecuencia de producción.
  - `inbox-resampled`: 1.245 documentos de la cola larga, con al menos 100 por rasgo fiscal o tipo de documento.
- **Estadísticas deterministas** sobre los 3.245 documentos: tipografía, patrones de fecha y número, palabras clave fiscales y calidad de imagen (desenfoque, inclinación, iluminación, color y resolución).
- **Análisis visual a ciegas:** 20 revisores rellenaron una ficha estructurada para 658 documentos. Son 360 reales con la frecuencia de producción (`freq`), 238 reales de la cola (`tail`) y 60 generados por gen-v1 mezclados sin marcar.
- **Dos síntesis:** una crítica de realismo y una taxonomía de casos difíciles.

## Resultado principal: el generador se distingue a simple vista

Los revisores marcaron como «parece sintético» los **60 generados de 60 (100 %)**, frente al 4 % de los reales de `freq` y el 8 % de los de `tail`.

- **Salvedad:** las imágenes reales se rasterizaron a unos 910 px de ancho y las generadas medían de 1.260 a 2.200 px, así que el tamaño también pudo delatarlas.
- Lo que más pesa, sin embargo, es el **contenido y la composición**; la degradación de imagen pesa menos.

| Rasgo | Real (`freq`) | Generado |
|---|---|---|
| Logo | 56 % (20/30 en la crítica) | 0 % |
| Cabecera con logo a la izquierda y datos a la derecha | 38 % | 0 % |
| Cabecera con banda de color | 6 % | 35 % |
| Fecha de emisión ambigua frente a otras fechas | 34 % | 3 % |
| Una sola línea de detalle | 45 % | 8 % |
| Desglose de IVA en tabla por tipo | 51 % | 98 % |
| Letra «cómoda» | 61 % | 88 % |
| Letra «pequeña» | 31 % | 10 % |
| Datos bancarios | 31 % | 2 % |
| Condiciones legales largas | 24 % | 3 % |
| Anotación manuscrita | 11 % | 0 % |
| Sello (`tail`) | 17 % | 0 % |
| Varios documentos en una imagen | 7 % | 0 % |
| Ticket térmico desvaído | 6 % | 0 % |
| Idioma distinto del castellano | ~6 % | 0 % |
| NIF del emisor fuera de la cabecera | 31 % | 12 % |
| Cliente presente | 77 % | 60 % |

Otros rasgos que delatan al generador, con su causa en el código:
- **Identidades incoherentes** (22/24 en la crítica): la ciudad, la provincia y el código postal no casan, los correos son `.example.com`, el teléfono lleva «+34» y aparecen tipos de vía raros. Causa: `semantic._spanish_address` y `_email`.
- **El nombre comercial no casa con el sector,** y hay conceptos de subsectores distintos mezclados. Causa: `fake.company()` y sectores demasiado gruesos.
- **Tickets demasiado largos e implausibles** (hasta 35 líneas y 25 kg), con tipografía monoespaciada de escritorio y sin hora, comprobante de tarjeta ni QR o código de barras.
- **Fondos de foto** de color RGB plano o con textura sinusoidal, papel perfectamente plano y sombras poligonales.
- **Escaneos** con ruido gaussiano sobre toda la hoja; en el real, el papel satura a blanco y solo hay motas sueltas. Binarizado adaptativo con aspecto de sal y pimienta.
- **Pie de página** pegado al contenido; en el real va fijo al borde inferior. Además, textos fijos repetidos («Total Tipo IVA», «Importes expresados en euros»).
- **Tickets limpios en el canal digital.** En los PDF con texto reales casi no hay.

## Estadísticas de imagen (percentiles 10, 50 y 90)

| Métrica | Escaneo real | Escaneo gen | Foto real | Foto gen |
|---|---|---|---|---|
| Inclinación (°) | −0,5 / 0 / 0,7 | −2,5 / 0,2 / 2,0 | −1,8 / 0 / 1,5 | −2,9 / 0 / 2,7 |
| Irregularidad de iluminación | 12 / 34 / 83 | 22 / 47 / 171 | 33 / 72 / 178 | 89 / 142 / 187 |
| Fracción de píxeles con color | 0 / 0 / 0,06 | 0 / 0 / 0,12 | 0 / 0,02 / 0,41 | 0,01 / 0,26 / 0,46 |
| Proporción alto/ancho | 1,33 / 1,41 / 2,15 | 1,41 / 1,42 / 1,42 | 1,33 / 1,78 / 1,88 | 0,73 / 1,42 / 2,64 |
| Ancho en píxeles | ~200 dpi (p10: 72) | — | 761 / 1.080 / 2.048 | 467 / 727 / 1.649 |

- **Escaneos reales:** el 78 % está en escala de grises, la mediana es de 200 dpi y un 10 % está a 72 dpi. Hay tickets escaneados (proporción de 2,15 en el p90); el generador solo escanea A4.
- **Fotos reales:** son de móvil, la mayoría con proporción vertical de unos 16:9 y unos 1.080 px de ancho (la compresión típica de WhatsApp). Tienen menos fondo de color y una iluminación más suave que las generadas. El generador inclina y deforma de más.

## PDF con texto reales (779)

- **Páginas:** el 80 % tiene 1 página, el 12 % tiene 2 y el 8 % tiene 3 o más.
- **Tipografía:** tamaño mínimo de letra de 5 / 7 / 9 pt (p10 / p50 / p90) y mediana de 7 / 9 / 10,8 pt. Fuentes más comunes: Arial, Helvetica, Calibri, DejaVu Condensed, Inter, Verdana, Times, Arial Narrow, Cambria y Tahoma.
- **Formatos de fecha** (% de documentos): dd/mm/yyyy 68, d de mes yyyy 12, dd/mm/yy 11, dd.mm.yyyy 9, dd-mm-yyyy 8, dd-MMM-yy 7, mes en catalán 7, mes en inglés 3, ISO 0,4.
- **Formatos numéricos:**
  - coma decimal sin separador de miles: 87 %;
  - `1.234,56`: 22 %;
  - punto decimal: 15 %;
  - € como sufijo: 54 %; € como prefijo: 40 %; «EUR»: 17 %;
  - negativos con signo menos: 17 %;
  - precios con 3 o 4 decimales: 13–16 %.
- **Palabras clave** (% de documentos): vencimiento 45, albarán 20, IBAN 39, retención 13, descuento 35, en inglés 25, en catalán 6, Verifactu/TicketBAI 6, IGIC 3.

## Qué funciona ya

La aritmética y el desglose por tipo de IVA, el vocabulario fiscal, las rectificativas, la mezcla de canales (digital, escaneo y foto: 35/22/30 en el generador frente a 35/26/33 en el real), la variedad de estilos de tabla y de totales, los NIF válidos y la protección de campos en la degradación (`keep_box`).

## Prioridades para el generador v3

**Menos de 1 h cada una:**
1. Geografía coherente (provincia, código postal y prefijo de teléfono), correos y teléfonos realistas y tipos de vía comunes.
2. Etiquetas fijas variadas y textos legales con unas 10 variantes.
3. Número de líneas con distribución geométrica (P(1) ≈ 0,4) y cantidades de ticket plausibles.
4. Tickets en el canal digital por debajo del 5 %.
5. Escaneo con niveles que saturan a blanco, ruido de 0 a 3, motas y Otsu.
6. Fondos de foto con paleta de colores de mueble y sombra elíptica.
7. Tickets con hora, comprobante de tarjeta y total a doble altura.
8. Pesos de formato de fecha según la tabla de arriba, vencimiento en el 30 % y letra de 6,5 a 9,5 pt.
9. Pie fijo al borde inferior, «Página 1 de 1» y bloque con el IBAN.
10. Resolución digital de 96 a 150 dpi y fotos de unos 1.080 a 1.600 px.

**Más de 1 h, ordenadas por impacto:**
1. Logos SVG procedurales.
2. Nombres comerciales por sector y subsectores.
3. Fechas de emisión ambiguas también en tickets y facturas.
4. Superposiciones: sellos, anotaciones manuscritas y marcas de agua.
5. Varios documentos en una imagen (por ejemplo, un ticket con su comprobante de tarjeta) y tickets escaneados sobre un A4.
6. Texturas reales de fondo y curvatura del papel.
7. Rótulos en catalán y en inglés.
8. Familias de ERP y de facturas de suministros.
