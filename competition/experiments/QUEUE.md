# Cola de experimentos e hipótesis

Una sola palanca por experimento y la misma cantidad de pasos o tokens en cada comparación. Las conclusiones salen de val; el test solo se usa con los candidatos finales.

## Esta noche (tope de 30 USD en Modal)
1. **throughput-001.** Con 50 muestras v0 y 10 pasos, medir `per_device_train_batch_size` 1, 4 y 8 en H200 y en B200. En Hopper, el backward del GatedDeltaNet corre en el fallback de torch. Decide la GPU y el batch del SFT v1. Coste: ~2 USD.
2. **baseline-qwen-zs.** Qwen3.5-9B base, zero-shot, sobre 100–200 muestras de val, servido con vLLM en Modal. Coste: ≤ 5 USD. Es el número que tenemos que batir.
3. **sft-v1-001.** Sobre los datos v1 (6k): LoRA r32/α64 en las proyecciones de atención y MLP del modelo de lenguaje, torre de visión congelada, lr 1e-4 con coseno, **1 época**, batch efectivo 32 y `max_pixels` ≈ 1,0 M. Coste estimado: 10–15 USD; el número exacto sale de throughput-001.
4. **eval-sft-v1.** Puntuar sft-v1-001 sobre val con el mismo contrato. Coste: ~2 USD.

## Hipótesis para el sábado, ordenadas por valor esperado por dólar
- **H1, resolución** (`max_pixels` 0,6 M / 1,0 M / 1,6 M). Las cifras pequeñas de los PDFs densos y los tickets térmicos dependen de ella, y también el coste de servir. Es la palanca que más pesa en exactitud frente a coste.
- **H2, tamaño de datos** (6k frente a 18k). Si val sigue subiendo al final de la época, hay que generar más datos antes de tocar los hiperparámetros.
- **H3, LoRA también en la torre de visión.** Esperamos que ayude sobre todo en `photo` y `scan`, que tienen la distribución visual más lejana del preentrenamiento.
- **H4, mezcla de canales** (40/30/30 frente a 70/20/10). La ponderación del test castiga perder exactitud en `digital`.
- **H5, rank de LoRA** (16 frente a 64). Probablemente mueve poco; va el último.
- **H6, GRPO offline.**
  1. Se muestrean G=8 salidas del SFT sobre los ítems de train donde a veces acierta y a veces falla.
  2. Se puntúan con `0.6·campos + 0.2·F1_líneas + 0.2·arith`, y con 0 si el JSON no es válido.
  3. Se entrena con `scripts/training/grpo/offline.py` con `images`.

  Solo si el SFT v1 deja errores sistemáticos que la recompensa pueda medir, y con runs de 100–200 pasos.
- **H7, decodificación guiada por esquema** (JSON schema en vLLM), aplicada **por igual a todos los modelos** en una tabla aparte. Garantiza `json_valid`; se reporta separada para no mezclar el efecto del entrenamiento con el del decodificador.

## Medida a partir de ahora (11 dic, 10:50)
- Val v1 está saturado: el SFT v1 saca 99,2. Cada palanca se mide en un `fresh_heldout` con semilla nueva, de familias reservadas y fijo antes del run: s102, s103 y s104.
- En fresh_heldout_s101 el SFT v1 saca 98,0 [96,2–99,3] y el base 85,2.
  - Los errores que quedan son lecturas de 1–2 caracteres y, en plantillas nuevas, la fecha (emisión y vencimiento en la misma línea, `dd-mm-yy`).
- **Para H6 (GRPO):** el dígito de control del NIF detecta el 100 % de los NIF mal leídos sin falsos positivos. Es una recompensa sin etiqueta, útil también en datos reales.

## Riesgos que vigilar
- **Saturación.** Si las plantillas sintéticas son demasiado fáciles, `doc_exact` en plantillas vistas llega al ~100 % y no discrimina. La cifra honesta es la de plantillas nuevas y el test real.
- **Del sintético al real.** Los tickets reales del usuario son la prueba definitiva, y hay que conseguirlos el sábado.
- **Desajuste de formato** entre el render de entrenamiento y el de servicio (plantilla de chat, prompt y `max_pixels`). Se entrena y se sirve con el mismo render.

## Hoja de ruta desde el 11 dic por la tarde
1. **SFT final** en 4-8 H200 con gen-v5: v3 + v4 + 12k nuevos, sin ilegibles, con los catálogos de Muse y el realismo. Se entrena el sábado por la tarde, ~20-40 USD. La GPU no mejora la calidad, solo el tiempo de cada iteración. Opcional: LoRA r64.
2. **Refinamiento sobre los errores que queden**, si da tiempo. Primero lo más barato y seguro:
   - **RFT (rejection sampling):** muestrear K salidas del SFT final en los ítems difíciles de train, quedarse con las correctas y hacer otra ronda corta de SFT.
   - **DPO o SMPO con imagen:** pares de respuesta correcta frente al error típico del modelo (separador de miles, `vat_rate` null, ruteo de tickets a `no_factura`).
3. **GRPO iterado (casi online)**, solo si sobra margen. Muestrear con vLLM en Modal sobre el modelo actual, puntuar con recompensas verificables (JSON válido, campos, aritmética, dígito de control del NIF), entrenar GRPO offline y repetir 2-3 rondas.
   - El GRPO online de Halo no admite imágenes: su cliente de rollout solo manda texto. Adaptarlo costaría 1-2 días y tocaría partes sensibles, así que queda fuera hasta después de la entrega.
4. **Expectativa:** el refinamiento pule errores concretos y debería dar unos pocos puntos. El salto grande viene de acercar los datos sintéticos a lo real.
5. **Cifra final:** se mide una sola vez sobre `realtest2`, el test real final reservado.

Baselines por API: Mistral (en pausa con documentos reales hasta confirmar la privacidad de la key), Meta Muse Spark 1.3 en modo standard y, cuando estén los créditos, un VLM abierto grande en Nebius Token Factory (el usuario activó zero data retention).

## Experimentos del 11 dic por la noche y del 12 por la mañana
Los dos SFT finales (9B y 35B-A3B) se lanzan el sábado por la tarde, después de una revisión general. Hasta entonces se reúne evidencia. Con Modal hay que ir con cuidado, porque los créditos se reservan para los SFT finales.
- **Inferencia (hilo de evaluación, tope de 15 USD):** SFT v3 a 1 y 3,2 MP; barrido de sus checkpoints en el test real de desarrollo; decodificación guiada por esquema (tabla aparte); barrido de `max_pixels` entre 2 y 4 MP con coste y latencia; borrador de prompt_v4 con reglas de desambiguación; latencia y throughput en H100 frente a H200.
- **Análisis sin GPU:** taxonomía de los fallos del SFT en el test real de desarrollo (privado, solo agregados en el repo) y auditoría de las etiquetas donde Ember y Spark coinciden contra el gold.
- **Receta del 35B-A3B:** config de LoRA con EP8 en 8 H200, VLM a 3,2 MP, run de humo de 25 pasos y camino de servido con vLLM.
- **Datos:** gen-v5 (catálogos con un modelo abierto en Nebius, realismo, distribución de líneas y resolución reales). Galería el sábado a las 9:00 y combinado antes de las 12:00.
- **Pendiente de la key de Nebius:** VLM abiertos como baseline y como posible profesor sobre imágenes reales públicas (InvoicesReceiptsPT, CORD-v2).
