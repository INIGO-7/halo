# Sonda de realismo: qué separa las imágenes sintéticas de las reales (11 dic)

Este informe solo contiene agregados y patrones abstractos de documentos reales. No incluye imágenes, textos, importes, identificadores ni ningún dato por documento real. Todo el cálculo se hizo en local; el código, los embeddings y las tablas por documento se quedan fuera del repo. Complementa la revisión cualitativa de [real-docs-realism.md](real-docs-realism.md) y la taxonomía de [real-docs-hardcases.md](real-docs-hardcases.md).

## Material

- **Reales:** 1.349 documentos de `inbox`: 536 PDF con texto, 566 PDF escaneados y 247 imágenes, de 134 organizaciones. Es todo lo que queda del inbox tras las exclusiones.
- **Excluidos:** 651 doc_id del inbox, que son todos los que usan el test real 1, el test real 2 y la muestra del análisis. Se cuentan también los documentos de `inbox-resampled` que son copias de uno del inbox (columna `also_in_inbox`).
- **Sintéticos:** 2.220 en total.
  - 1.500 de v4 (`train_all_legible`), estratificados por `template_family` (36 familias).
  - 720 de v5: `val_base`, los tres `val_*` especiales y `v5-preview` (54 familias). `train_base` aún se estaba generando y no tenía metadatos.
  - Por canal: 926 digitales, 676 escaneos y 618 fotos.
- **Emparejamiento de canales:** PDF con texto ↔ `digital`, PDF escaneado ↔ `scan`, imagen ↔ `photo`.

## Método

- **Rasterizado:** la página 1 de cada PDF real se rasteriza a 175 dpi, el punto medio del rango de v5. Las imágenes entran tal cual, con la orientación EXIF aplicada.
- **Escala del modelo:** todo se reduce a ≤3,2 MP, el `max_pixels` del extractor, antes de medir y de sacar embeddings. La blocosidad JPEG y el ruido se miden en un recorte central a resolución nativa.
- **Sonda de embeddings:** SigLIP base patch16-384 (torso de visión, fp16) más una regresión logística con clases equilibradas y validación cruzada de 5 particiones. Hay tres variantes de entrada:
  - `full_rgb`: la página entera, deformada a 384×384 igual para todos;
  - `full_gray`: lo mismo en escala de grises, para quitar el tinte de color;
  - `crop_gray`: un recorte central en grises de 768 px a escala del modelo, sin proporción ni bordes.
- **Controles:**
  - un clasificador que solo ve la proporción y los megapíxeles;
  - una validación cruzada por grupos que deja fuera organizaciones reales y familias sintéticas enteras;
  - los PDF reales re-rasterizados con pdfium, el mismo rasterizador que el generador.
- **Variedad (kNN):** para cada sintético se mide la similitud coseno media con sus 5 reales más cercanos del mismo canal. «Dentro del manifold real» quiere decir que el sintético cae dentro del radio de 5-NN de algún real.
- **Rasgos de bajo nivel:** se comparan por canal con cuartiles y el estadístico KS.

## AUC real frente a sintético

| Variante | Global | Digital | Escaneo | Foto |
|---|---:|---:|---:|---:|
| `full_rgb` | 0,997 | 0,995 | 0,996 | 1,000 |
| `full_gray` | 0,997 | 0,996 | 0,996 | 1,000 |
| `crop_gray` (sin proporción ni color) | 0,995 | 0,993 | 0,995 | 0,998 |
| `full_rgb`, CV por organización y familia | 0,990 | 0,983 | 0,992 | 0,998 |
| `crop_gray`, CV por organización y familia | 0,985 | 0,986 | 0,982 | 0,984 |
| Solo proporción + MP (atajo) | 0,78 | 0,84* | 0,66* | 0,81 |
| Rasgos de bajo nivel (GBM) | 0,998 | 1,000 | 0,997 | 0,996 |
| Rasgos de bajo nivel sin proporción ni MP | 0,993 | 0,998 | 0,988 | 0,993 |
| Digital con los reales rasterizados con pdfium | — | 0,996 | — | — |

\* En los PDF, los MP dependen de los 175 dpi que se eligieron al rasterizar, así que esa cifra mide sobre todo ese artefacto.

**Lectura:**
- La separación es casi perfecta y no depende de atajos. Quitar el color no cambia nada. Quitar la proporción y los bordes (`crop_gray`), dejar fuera familias y organizaciones enteras o usar el mismo rasterizador apenas la mueve.
- Un recorte de 768 px de texto basta para distinguir los dos lados: la diferencia está en la textura local, la tipografía y la tinta, no solo en la composición. Coincide con el 100 % de «parece sintético» de la revisión a ciegas.
- **Por canal:** la probabilidad media de ser real de los sintéticos es de 0,016 en foto, 0,040 en digital y 0,055 en escaneo. Solo el 0,8 %, el 1,7 % y el 2,8 % pasan de 0,5.
- **Variedad:** el 76 % de los digitales, el 65 % de los escaneos y solo el **32 % de las fotos** caen dentro del manifold real.
- **Fotos:** es el canal más lejano en todas las medidas.

**v4 frente a v5:**

| Canal | P(real) v4 | P(real) v5 | Dentro del manifold v4 | Dentro del manifold v5 |
|---|---:|---:|---:|---:|
| Foto | 0,013 | 0,023 | 35 % | 26 % |
| Digital | 0,034 | 0,053 | 77 % | 74 % |
| Escaneo | 0,054 | 0,056 | 67 % | 61 % |

v5 sube algo la P(real), pero cubre menos del manifold real: no es una mejora clara.

**Según los parámetros del generador:**
- La severidad (`hard` o `normal`) apenas cambia la P(real): en fotos, 0,017 frente a 0,016.
- Los escaneos binarizados son los menos falsos: 0,097, frente a 0,043 en grises y 0,055 en color.
- Dentro de cada canal, la P(real) sube con los dpi (ρ = +0,28 en digital) y con `font_size` (+0,16 en digital, +0,13 en escaneo).
- Baja con `shadow_strength` (−0,13 en foto), con `perspective_jitter` (−0,12) y con la fracción de píxeles oscuros de la foto (−0,16), que en las fotos es sobre todo fondo de mueble oscuro.

## Familias sintéticas más y menos falsas

El efecto del canal se descuenta: para cada documento se resta del logit de P(real) la media de su canal, y lo mismo para la similitud kNN. `score` es el rango medio de las tres columnas ajustadas (0 = la familia más falsa). Con n ≈ 50 por familia, el error típico del logit ajustado es de unos ±0,35. La tabla completa está en el directorio de trabajo.

| Familia | n | % foto | logit `full` ajustado | logit `crop` ajustado | kNN ajustado | Dentro del manifold | score |
|---|---:|---:|---:|---:|---:|---:|---:|
| corporativa_lateral | 64 | 14 | −1,40 | −2,39 | −0,012 | 64 % | 0,07 |
| nomina_clasica | 50 | 10 | −1,16 | −1,00 | −0,009 | 46 % | 0,15 |
| invoice_uk_letterhead | 62 | 24 | +0,17 | −0,96 | −0,067 | 55 % | 0,23 |
| presupuesto_factura | 54 | 15 | −1,26 | −1,08 | +0,013 | 87 % | 0,29 |
| invoice_saas | 59 | 14 | +0,22 | −0,41 | −0,046 | 64 % | 0,30 |
| letra_pequena | 56 | 18 | −1,03 | −1,30 | +0,011 | 89 % | 0,30 |
| moderna_banda | 54 | 15 | −0,32 | −0,44 | −0,007 | 76 % | 0,32 |
| cabecera_oscura | 62 | 16 | −1,03 | −0,81 | +0,010 | 81 % | 0,33 |
| subtotales_grupo | 54 | 13 | −0,69 | −0,33 | −0,001 | 72 % | 0,34 |
| notas_condiciones | 60 | 8 | −1,06 | −0,80 | +0,012 | 77 % | 0,35 |
| ticket_tpv_moderno | 73 | 75 | −0,56 | −0,28 | −0,006 | 15 % | 0,35 |
| clasica | 48 | 17 | −1,00 | −1,54 | +0,017 | 85 % | 0,37 |
| … | | | | | | | |
| retro_matricial | 52 | 12 | −0,39 | +1,08 | +0,036 | 96 % | 0,74 |
| iva_columnas | 11 | 0 | +1,65 | +0,29 | +0,014 | 91 % | 0,77 |
| ticket_basico | 71 | 79 | +0,67 | +0,53 | +0,024 | 27 % | 0,78 |
| erp_albaranes | 14 | 29 | +2,82 | +3,31 | −0,006 | 71 % | 0,79 |
| erp_denso | 10 | 10 | +1,98 | +2,37 | +0,011 | 80 % | 0,87 |
| ticket_supermercado | 73 | 75 | +1,17 | +1,13 | +0,024 | 33 % | 0,89 |
| factura_plataforma | 9 | 0 | +2,14 | +1,09 | +0,019 | 89 % | 0,91 |

**Patrón:**
- Las familias de «plantilla de oficina» con banda, cabecera oscura o lateral corporativo son las más falsas. También `letra_pequena` y las inglesas con membrete.
- Las densas de tipo ERP y los tickets de supermercado son las menos falsas.
- Cuadra con la revisión cualitativa: en el real, el 46 % de los documentos sale de un ERP y el 13 % de una plantilla de oficina; en el generador revisado, el 10 % y el 50 %.
- Las familias de tickets quedan bien dentro de su canal, pero casi todas sus fotos caen fuera del manifold real: les afecta el problema de la foto, no la plantilla.

## Rasgos de bajo nivel que más se desvían (v5 frente a real)

La tabla da la mediana y el rango intercuartílico, a escala del modelo (≤3,2 MP). Se omiten los MP y la proporción de los PDF, que dependen de los dpi elegidos al rasterizar.

| Canal | Rasgo | KS v5 | KS v4 | Real | v5 |
|---|---|---:|---:|---|---|
| Foto | Rango de iluminación (p95−p5 de la luminancia suavizada) | 0,67 | 0,65 | 62 [40–82] | 140 [108–180] |
| Escaneo | Saturación media | 0,64 | 0,62 | 1,7 [0,1–6,3] | 0 [0–0] |
| Foto | Brillo del papel (p90 de la luminancia) | 0,61 | 0,58 | 197 [184–210] | 235 [221–244] |
| Foto | Megapíxeles | 0,60 | 0,63 | 2,07 [2,07–2,07] | 1,35 [0,51–1,98] |
| Escaneo | Tinte (G−(R+B)/2 del fondo) | 0,59 | 0,55 | 0,005 [0–0,02] | 0 [0–0] |
| Foto | Proporción alto/ancho | 0,48 | 0,58 | 1,78 [1,78–1,78] | 1,59 [1,37–1,80] |
| Digital | Nitidez (varianza del laplaciano) | 0,46 | 0,17 | 2.171 [1.427–3.093] | 1.095 [741–1.676] |
| Digital | Fracción de píxeles muy oscuros (<60) | 0,43 | 0,57 | 0,020 [0,012–0,028] | 0,006 [0,003–0,016] |
| Foto | Alto de línea de texto (px) | 0,39 | 0,50 | 27 [22–33] | 18,5 [14–25] |
| Foto | Dominante cálida/verde (R−B; G−(R+B)/2) | 0,39 / 0,37 | 0,38 / 0,42 | 6,3; 0,27 | 10,8; 2,0 |
| Foto | Ruido (sigma de Immerkær en zonas planas) | 0,35 | 0,40 | 0,10 [0,08–0,14] | 0,19 [0,09–0,43] |
| Escaneo | Ruido | 0,34 | 0,36 | 0,023 [0,004–0,13] | 0,035 [0,021–0,051] |
| Digital | Margen izquierdo (fracción del ancho) | 0,32 | 0,43 | 0,048 [0,029–0,070] | 0,066 [0,049–0,072] |
| Foto | Blocosidad JPEG | 0,30 | 0,35 | 1,16 [1,09–1,20] | 1,15 [1,04–1,41] |
| Foto | Nitidez | 0,28 | 0,20 | 240 [149–560] | 464 [212–826] |
| Digital | Márgenes derecho e inferior | 0,26 | 0,33–0,37 | más estrechos y variables | uniformes, ~0,045–0,065 |
| Foto | Fracción de píxeles con color | 0,25 | 0,21 | p75 0,08 | p75 0,35 |
| Escaneo | Fondo no saturado (desviación del papel > 0) | 0,25 | 0,24 | p75 0,35 | p75 0 |

**Datos de apoyo, todos agregados:**
- **Formato de las fotos reales:** el 69 % son exactamente 9:16, el 62 % tiene 1.080 px de lado corto y solo el 4,5 % son apaisadas. En v5, ninguna foto tiene 1.080 px de lado corto, el 5 % son 9:16 y el 9 % son apaisadas.
- **Color de los escaneos:** el 58 % de los escaneos reales lleva croma (saturación media > 1), frente al 11 % de los sintéticos. No es contenido de color: es el croma residual de un escaneo RGB.
- **Papel de los PDF de texto reales:** el 90 % es A4.
- **Alto de línea en digital:** 15 px en real, 14 en v5 y 10 en v4, a dpi comparables. v5 ya corrigió casi todo el tamaño de letra; queda el peso de la tinta.
- **Control de rasterizador:** con pdfium, la nitidez real baja a 1.853 y la desviación de v5 se queda en KS 0,34. La de los píxeles oscuros no cambia (KS 0,43).

**Cruce con la revisión cualitativa:** la sonda confirma lo que vieron los revisores en las fotos (fondo de color, iluminación dura, demasiada inclinación y perspectiva) y en las familias (exceso de plantilla de oficina). Añade cuatro hallazgos que la revisión no podía medir:
- el encuadre de las fotos;
- la tinta clara del canal digital;
- el croma de los escaneos;
- que la degradación `hard` no es lo que delata a las imágenes.

## Cambios propuestos al generador (por efecto esperado)

1. **Encuadre de foto de móvil (canal foto, el más lejano).**
   - El encuadre final debe ser el del teléfono: unos 9:16 en vertical y 1.080 px de lado corto, que da unos 2,07 MP.
   - Hoy `_crop_around` y `_hard_downscale` se aplican después de fijar el ancho, y por eso ninguna foto acaba en 1.080. Cambio: reescalar el lienzo al ancho final después del recorte.
   - Parámetros:
     - `PHOTO_ASPECTS` con 16:9 ≈ 0,75;
     - `photo_messaging_width` ≈ 0,65;
     - en `normal`, recortar 0 o casi 0 (`reach` 0,3 → ~0,05);
     - `rotate_90` total ≈ 4 %.
   - Con esto el texto sube de 18 a ~27 px de alto de línea.
2. **Exposición y fondo de la foto.**
   - Ganancia global de 0,75 a 0,9 para que el papel quede en 185–210, no cerca de 235.
   - `PHOTO_FILL` de (0,72, 0,95) a ~(0,85, 1,0), para que se vea menos mesa.
   - Quitar o bajar el peso de los colores oscuros y saturados de `FURNITURE_RGB`.
   - Bajar `slope`/`falloff` de la luz y `shadow_strength`.
   - En `paper_tint`, el canal azul de 0,9–1,0 a ~0,96–1,0, para quitar la dominante amarillo-verdosa.
3. **Ruido y nitidez de la foto.**
   - Las fotos reales son más suaves y limpias, por el procesado del móvil.
   - `noise_sigma` normal de 1–3 a ~0,5–1,5, con un desenfoque mínimo de 0,4–0,8 siempre aplicado.
   - `jpeg_quality` `hard` de 30–55 a ~55–80.
   - `tilt_deg` con desviación de 0,6/1,0 a ~0,4/0,7, y `perspective_jitter` `hard` de 0,05–0,10 a ~0,02–0,05.
4. **Tinta del canal digital.**
   - El texto real tiene 3 veces más píxeles casi negros y bordes más nítidos.
   - Usar `#000`/`#111`–`#222` en el cuerpo en lugar de `#444`–`#777` (las plantillas usan grises en más de 100 reglas `color:`).
   - Más negrita en los rótulos y los totales.
   - Desplazar los pesos de `font_size` hacia 9–10 pt.
5. **Mezcla de familias.**
   - Bajar `family_weights` de `corporativa_lateral`, `presupuesto_factura`, `letra_pequena`, `cabecera_oscura`, `clasica`, `notas_condiciones` y las inglesas con membrete.
   - Subir las de tipo ERP (`erp_denso`, `erp_albaranes`, `factura_plataforma`, `iva_columnas`), que hoy son pocas (n de 9 a 14 en v5), y escribir más familias de ese estilo.
6. **Croma y papel del escaneo.**
   - `gray` de 0,78 a ~0,4. En los escaneos en «gris», conservar RGB con un croma leve.
   - `scan_saturated_paper` de 0,8 a ~0,6.
   - `binarized` de 0,2 a ~0,3, porque es la variante que más se parece a lo real.
7. **Márgenes digitales.** Sortear el margen de página por documento, de unos 8 a 25 mm, en lugar del margen casi fijo de las plantillas: en el real los márgenes son más estrechos y más variables.

## Salvedades

- La sonda satura (AUC ≈ 0,99), así que las diferencias entre familias son relativas.
- La blocosidad y el ruido de los escaneos reales se miden sobre el PDF rasterizado a 175 dpi, que suaviza la imagen incrustada.
- La muestra v5 sale de los splits de validación y la vista previa, no de `train_base`.

## Anexo: remedición tras el render v5 (gen 5fcb14b3)

Remedición puntual que hizo el carril del generador el 11-12 de diciembre con el render corregido, sobre los mismos rasgos y los mismos documentos reales. Son agregados, y no se volvió a entrenar la sonda completa.

| Canal | Rasgo | KS antes | KS después |
|---|---|---:|---:|
| Foto | Brillo del papel | 0,61 | 0,17 |
| Foto | Rango de iluminación | 0,67 | 0,22 |
| Digital | Nitidez | 0,46 | 0,11 |
| Escaneo | Tinte | 0,59 | 0,20 |

La P(real) media según la sonda subió de 0,05 a 0,11 en digital y de 0,056 a 0,113 en escaneo; en foto se quedó en ~0,02. La sonda sigue separando real de sintético: el render se acercó en estos rasgos, pero no basta para engañarla.
