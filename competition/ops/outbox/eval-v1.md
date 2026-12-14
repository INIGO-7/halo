# eval-v1: resumen final (2026-12-13, noche)

- **Informe con todas las cifras:** `competition/experiments/reports/final-results.md` (solo agregados).
- **Test real dev (140, regla ES):** 35B ck1000 83,4 [76,8; 89,6]; +8,3 [+1,8; +15,6] frente a SFT v3 ck400 y +10,3 [+3,3; +18,4] frente al 35B base. Ember 93,5; brecha a Ember +10,1, sobre todo en líneas y aritmética.
- **realtest2 (137 legibles, una sola medida):** base 75,7 → ck1000 87,9, +12,2 [+3,5; +20,9]; field_accuracy 94,9 → 96,7.
- **Eval oficial** (`competition/eval/run.sh`, 300 docs de familias held-out, seed 9001, 1×H200): base 84,7, ck1000 98,5 (media de 3 seeds); +14,1 [+10,4; +18,1].
- **Contaminación** contra 15 splits v5 (25.556 docs): limpio. Etiquetas deterministas con la misma seed.
- **Capacidad general:** IFEval −1,0 [−3,7; +1,7]; GSM8K +1,0 [−1,7; +3,3]; MMLU +8,2 (efecto del formato, no conocimiento). BFCL omitido.
- **Throughput del 35B ck1000 en H200 a concurrencia 32:** ~10k docs/h, 0,51 USD por 1.000 docs.
- **Gasto Modal esta noche:** unos 9 USD (estimado).
