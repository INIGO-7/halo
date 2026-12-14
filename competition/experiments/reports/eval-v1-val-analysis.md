# Análisis de val v1 y de plantillas no vistas: prompt frente a SFT, errores residuales y contaminación

`eval_version` 1. Las tres corridas usan 600 documentos de val v1, una H100 con vLLM (imagen de Halo 1.3.1), temperatura 0, la imagen antes del texto y `max_pixels` 1.003.520, como en el entrenamiento. Las cifras van ponderadas por canal (70/20/10). Las diferencias llevan un IC bootstrap pareado al 95 % (`python -m invoice_vlm.eval.compare`).

| Run | Prompt | `doc_exact` | `json_valid` | `arith_consistent` | Exactitud por campo |
|---|---|---|---|---|---|
| Qwen3.5-9B base | v1 | 85,7 | 8,4 | 73,9 | 96,8 |
| Qwen3.5-9B base | v2 | 85,6 | 26,3 | 82,5 | 97,4 |
| SFT v1 (`sft-v1-001`, checkpoint 188) | v1 | 99,2 | 100,0 | 99,7 | 99,9 |

## Qué aporta el prompt y qué aporta el SFT
- **Prompt v2 sobre el base** (B − A, con IC):
  - `doc_exact` −0,1 [−2,1; +1,8]: no se mueve.
  - `json_valid` +17,8 [+14,6; +20,9].
  - `arith_consistent` +8,6 [+5,6; +11,6].
  - Importe de la retención +9,5 [+6,8; +12,1]: el prompt arregla parte del signo.
  - Coste: `regime_notes` −1,2 [−2,2; −0,5] y nombre del cliente −0,7 [−1,5; −0,1].
- **SFT v1 frente al base con prompt v2:**
  - `doc_exact` +13,6 [+11,1; +16,4]: 82 documentos pasan a estar bien y ninguno empeora.
  - `json_valid` +73,7.
  - Desglose de IVA +6,5.
  - El salto de `doc_exact` es todo del SFT; el prompt solo mejora el formato y el signo.
- **Por qué el base sigue con `json_valid` al 26 % con el prompt v2:** el esquema exige un decimal con punto y el modelo copia la coma española, como en "4.673,49". El total no cumple el patrón en 381 de 600 documentos y las bases en 379. Los objetos `customer` y `withholding` a `null` ya no aparecen. La exactitud por campo normaliza la coma, así que este fallo solo cuenta en `json_valid`.

## Los 8 documentos con algún error del SFT v1
Cinco fallan `doc_exact` (número, fecha, NIF del proveedor y desglose), dos fallan un campo no crítico y uno solo `arith_consistent`. Todos son lecturas erróneas de **uno o dos caracteres**. Ninguno es de formato ni de esquema.

| Documento | Canal | Familia | Campo | Predicción | Etiqueta |
|---|---|---|---|---|---|
| val-1-000024 | scan | ticket_basico | número | S0612254 | S0012254 |
| val-1-000430 | digital | ticket_basico | número | S0025226 | S0025526 |
| val-1-000280 | digital | clasica | fecha | 2024-10-20 | 2024-09-20 |
| val-1-000300 | photo | ticket_basico | NIF del proveedor | B56688236 | B56882236 |
| val-1-000342 | digital | moderna_banda | nombre del proveedor | Banco ZMC S.A. | Banco ZMG S.A. |
| val-1-000562 | scan | serif_profesional | NIF del cliente | F92612391 | F9261239I |
| val-1-000130 | photo | ticket_basico | base al 21 % | 133.18 | 143.18 |
| val-1-000167 | scan | moderna_banda | tipo de IVA de una línea (rompe la aritmética, no `doc_exact`) | 21 | 10 |

- **No hay un patrón por canal** (3 digital, 3 scan y 2 photo) **ni por régimen**: el recargo de equivalencia solo aparece en dos de los ocho.
- **Hay algo de concentración en `ticket_basico`:** 4 de 169 tickets frente a 4 de 431 facturas. Con 8 errores no es significativo.
- **El dígito de control del NIF detecta todos los NIF mal leídos.** Detecta los 2 de 2 del SFT y 8 de los 10 del base, sin marcar como erróneo ningún NIF bien leído (995 de 995 en el SFT). Es una señal gratuita para una recompensa de GRPO o para reordenar varias muestras.

## Plantillas no vistas (`fresh_heldout_s101`)
- **El set:** 300 documentos nuevos generados con las 3 familias reservadas (`factura_plataforma`, `tienda_centrada`, `ticket_detallado`), la semilla 101 y la mezcla de canales del test. Es lo mismo que harán los jueces y no gasta `test_heldout`. Se generó con `python -m invoice_vlm.gen.build --version v1 --split fresh_heldout_s101 --n 300 --seed 101 --families heldout --mix test --out-root ~/halo-data/eval-sets`.
- **Contaminación:** limpio frente a train. Frente a `test_heldout` solo comparte las familias, como se esperaba.

| Run | Prompt | `doc_exact` | `json_valid` | `arith_consistent` |
|---|---|---|---|---|
| Qwen3.5-9B base | v2 | 85,2 [81,2–89,1] | 29,7 | 84,8 |
| SFT v1 | v1 | 98,0 [96,2–99,3] | 100,0 | 98,6 |

- **El SFT generaliza a plantillas que no ha visto:** +12,8 [+9,2; +16,6] sobre el base (39 documentos mejoran y ninguno empeora), y solo pierde ~1 punto frente a val con plantillas vistas.
- **La fecha de emisión es el campo débil en plantillas nuevas:** 98,3 % en el SFT, la mitad de sus errores (5 de 10 documentos con algún fallo).
  - Todos los errores de fecha son de formatos numéricos; con el mes en letra (`long_es`) no falla nunca, ni el base ni el SFT.
  - En el caso que he revisado a mano, la plantilla imprime "Fecha factura 27/11/25 · Vence 12/12/25" en la misma línea y el SFT responde 2025-12-27: mezcla el día de la emisión con el mes del vencimiento. Otro caso intercambia año y día de un "dd-mm-yy".
  - El base, en cambio, sobre todo intercambia día y mes (22 de 41 errores de fecha en val).
- **Los otros fallos del SFT:** 3 documentos que solo rompen la aritmética (una línea mal leída), un suplido no leído y un NIF con la letra de control leída como "1" (el dígito de control lo detecta).

## Baselines de Mistral en plantillas no vistas (`fresh_heldout_s101`)
Los dos usan `prompt_v2`, `reasoning_effort` `high` (Mistral Large 4 siempre razona; `low` es el mínimo) y 16.384 tokens de salida. Con 4.096 tokens, 15 de 20 respuestas se quedaban razonando y no llegaban a escribir el JSON. El coste es a precio de lista; la latencia es con 6 peticiones a la vez para Mistral y 32 para Qwen. El coste de Qwen es el de la H100 amortizado sin el arranque en frío.

| Modelo | `doc_exact` | `json_valid` | Fecha | s/doc (p95) | €/1.000 docs |
|---|---|---|---|---|---|
| Qwen3.5-9B base (prompt v2) | 85,2 [81,2–89,1] | 29,7 | 91,6 | 14,6 (28,2) | 0,54 |
| Mistral Large 4, visión | 84,3 [79,8–88,2] | 56,2 | 91,8 | 70,4 (160,4) | 13,87 |
| Mistral OCR + Large 4 | 96,0 [93,7–98,1] | 92,9 | 99,3 | 46,9 (75,8) | 13,01 |
| **SFT v1** (prompt v1) | **98,0 [96,2–99,3]** | 100,0 | 98,3 | 12,8 (24,6) | 0,47 |

- **El SFT v1 frente a la cadena OCR de Mistral:** +2,0 [−0,8; +4,9], sin diferencia significativa; 13 documentos solo los acierta el SFT y 6 solo Mistral. El SFT sale unas 28 veces más barato y unas 4 veces más rápido.
- **Frente a Mistral Large 4 con visión:** +13,7 [+9,7; +18,3].
  - 23 de 300 respuestas de Mistral gastan los 16.384 tokens razonando y no escriben el JSON.
  - En los 277 documentos que sí responde acierta el 91,3 % (sin ponderar).
- **Fechas:** la cadena OCR de Mistral lee mejor las fechas que el SFT (99,3 frente a 98,3, diferencia −1,0 [−2,8; +0,7]), lo que confirma que la fecha es el punto débil del SFT en plantillas nuevas.
- **Siguiente paso:** con s101 no se separan el SFT y la mejor cadena de Mistral. Para demostrar que el SFT es mejor hace falta un set más difícil (gen-v2: varias páginas, distractores, degradación fuerte) o más documentos.

## Contaminación
- La comprobación con pHash de 64 bits marcaba más de 20.000 pares entre train y val, todos falsos. Ese hash solo ve "página clara sobre fondo": dos tickets distintos, de familias distintas, quedaban a distancia 4.
- La versión nueva usa un pHash de 256 bits y además compara las etiquetas (mismo documento). Resultado:
  - **v1:** ni val, ni test, ni `test_heldout` tienen etiquetas idénticas, documentos repetidos ni imágenes casi duplicadas respecto a train. Val y test comparten las 8 familias de train por diseño; `test_heldout`, ninguna.
  - Las 7.500 etiquetas de v1 cumplen el esquema y pasan la comprobación aritmética.

## Lectura
- **Val v1 ya no discrimina para el SFT:** 99,2 %, con 8 errores de 600. Para medir las siguientes palancas hacen falta datos más difíciles y plantillas no vistas.
- Lo que queda son errores visuales de un carácter y, en plantillas nuevas, la fecha cuando hay otra fecha al lado. Hipótesis para medir, de más barata a más cara:
  1. **Recompensas verificables** para un GRPO offline: dígito de control del NIF y `arith_consistent`. Detectan los NIF y las líneas mal leídas, la mitad de los errores residuales del SFT sin necesidad de etiqueta.
  2. **Datos:** más plantillas con varias fechas en la misma línea (vencimiento, entrega, periodo) y formatos cortos ambiguos (`dd-mm-yy`); tarea para gen-v2.
  3. **Resolución:** servir y entrenar con `max_pixels` mayor por encima de ~1 M, para los errores de un carácter en tickets y fotos.
- **Cada hipótesis se mide en un `fresh_heldout` con semilla nueva, no en val:** val v1 está saturado y `test_heldout` se reserva para los candidatos finales.
