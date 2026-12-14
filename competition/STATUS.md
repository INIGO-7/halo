# STATUS

Actualizado: 2026-12-11 (vie), 17:30 CET.

- **Fase:** 2. SFT v2 entrenado (gen-v3, esquema v2, `prompt_v3.txt`) y evaluado.
- **Track:** `ft-hf`, `Qwen/Qwen3.5-9B` + LoRA r32, Halo 1.3.1, rama `work`.
- **Esquema:** v2 aprobado (`no_factura`, ids nulables, divisa ISO, `other_charges`, `no_sujeto`). `eval_version` 2 sigue en borrador hasta decidir si la divisa es campo crítico.
- **Runs vivos:** ninguno de entrenamiento. sft-v3-003 terminado (checkpoint-563), en evaluación.
- **Números (`doc_exact`, IC 95 %):**

  | Modelo | val v3 (600) | s201 (300) | realtest privado (148) |
  |---|---|---|---|
  | Base, `prompt_v3` | — | — | 55,2 [47,1–63,3] |
  | SFT v1 (pasado a v2) | — | — | 49,1 [40,6–57,5] |
  | **SFT v2** | **95,3 [93,6–96,8]** | **93,9 [91,2–96,7]** | **59,0 [50,9–67,3]** |

  - realtest del SFT v2: `json_valid` 90; factura 53,3 (SFT v1: 57,9); `no_factura` recall 95,2, precisión 71,4; 8 facturas mandadas a `no_factura` (7 son fotos o escaneos de tickets); USD 0 de 6.
- **Causas ya identificadas en el realtest:**
  - facturas extranjeras sin IVA (todas las USD): el modelo pone `vat_rate` null en vez de "0";
  - importes de más de 1000 con separador de miles ("1.096.68");
  - tickets en foto o escaneo enviados a `no_factura`.
- **Gasto en Modal:** 60,75 USD de 230 (`modal billing summary`, 11 dic 21:15) en créditos (código de la competición canjeado); tope de agente 200.
- **Etiquetas del test real:** muestra de 20 verificada documento a documento por subagentes contra la imagen; 20 de 20 correctas (validado por delegación del usuario).
- **Pendiente del usuario:** nada bloqueante.

Threads de T3 en marcha: generador y evaluación (ver `DECISIONS.md`).
