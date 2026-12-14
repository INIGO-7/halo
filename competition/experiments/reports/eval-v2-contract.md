# Contrato de evaluación, `eval_version` 2 (CONGELADO el 2026-12-11)

Esta versión puntúa las etiquetas de `schema_v2.json`. Todo lo que no aparece aquí es igual que en el [contrato v1](eval-v1-contract.md), que sigue congelado.

El contrato se elige por el `schema_version` de las etiquetas, en `invoice_vlm/eval/contracts.py`. Un split que mezcla versiones se rechaza, y también uno con una versión sin contrato. `aggregate` y `paired_difference` no aceptan puntuaciones de dos contratos distintos. Se volvieron a puntuar los seis runs reales de v1 y las métricas salen idénticas; solo se añaden claves (`eval_version`, `eval_status`, `schema_version`).

## Qué cambia

- **Campos nuevos.**
  - `currency`: código ISO 4217, comparado tras quitar espacios y pasar a mayúsculas. Un símbolo (`€`) cuenta como fallo.
  - `other_charges`: importe opcional, con null igual a 0.
- **Campos críticos.** Son los de v1 más `currency`, porque un total leído en otra moneda es un total erróneo para la contabilidad. Lo aprobó el usuario el 2026-12-11 (`DECISIONS.md`).
- **Campos que admiten null** (`invoice_number`, `issue_date`, `supplier.tax_id`):
  - null frente a null cuenta como acierto;
  - inventar un valor donde la etiqueta tiene null cuenta como fallo;
  - devolver null donde la etiqueta tiene valor también es fallo.
- **`no_factura`.**
  - En doc_exact cuenta como acierto si el tipo coincide, aunque el resto de campos no se compare.
  - En aritmética, un `no_factura` es consistente si no trae total, líneas ni desglose.
- **`arith_consistent`.** Usa la fórmula nueva: `total = Σ(base + cuota + recargo) − retención + suplidos + other_charges`.
- **Routing.** El bloque `routing` de `metrics.json` da:
  - la precisión y el recall de `no_factura` sobre documentos;
  - `n_false_no_factura` y `false_no_factura_rate`, que cuentan las facturas reales mandadas a `no_factura`, sobre el total de facturas etiquetadas. Se reportan aparte porque esas facturas salen de la contabilidad.
- **Desgloses.**
  - Siempre por `document_type`.
  - Por `currency` solo cuando alguna etiqueta tiene una moneda distinta de EUR.

## Documentos ilegibles (decisión del usuario, 2026-12-11)

Una etiqueta con `metadata.illegible == true` se puntúa, pero queda fuera de todas las métricas: la cifra principal, los desgloses, el routing y la comparación pareada. `metrics.json` la reporta aparte en `illegible` (n y doc_exact en ese subconjunto). Es un filtro de subconjunto: la métrica no cambia, y un set sin esa marca da los mismos números que antes. Vale para los dos contratos.

## Prefijo ES de los NIF españoles (aprobado por el usuario, 2026-12-12)

`tax_ids_match` quita el prefijo `ES` de un NIF/NIE/CIF español antes de comparar, en la predicción y en el gold, con la misma regla que ya usaba el diagnóstico del dígito de control. Un VAT extranjero conserva su prefijo. El gold del test real ya llevaba el prefijo quitado; antes, una predicción con `ES` delante contaba como error. `eval_version` sigue siendo 2. Todas las predicciones del test real de desarrollo y de s201 se han vuelto a puntuar con esta regla. En s201 solo cambia un documento, en un run; en el test real sube +3,2 a Ember y a Spark, entre +1,7 y +2,3 a Mistral, al 27B y al 35B, y entre 0 y +0,5 a los SFT del 9B. Ningún documento baja. Vale para los dos contratos.

## Tests

Los tests están en `invoice_vlm/tests/test_eval_contract_v2.py`. Se aplicaron 8 mutaciones, una por regla, y cada una hace fallar un test:

1. el doc_exact de `no_factura`;
2. null frente a un valor inventado;
3. las mayúsculas de la moneda;
4. `other_charges` en el total;
5. `currency` como campo crítico;
6. el denominador de `false_no_factura`;
7. la aritmética de `no_factura`;
8. las versiones mezcladas.

## Sets fijos

s201–s203: 300 documentos cada uno de familias reservadas, generados con gen v3 (semillas 201–203). Están limpios frente a train v3; el manifiesto está en `~/halo-data/eval-sets/v3/sets.json`. La comprobación de contaminación compara las etiquetas `no_factura` solo por la imagen, porque todas son el mismo objeto con los campos a null.
