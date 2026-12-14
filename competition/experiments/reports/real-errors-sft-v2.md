# Errores del SFT v2 en el test real de desarrollo (solo agregados)

Test real de desarrollo: 141 documentos legibles. El SFT v2 a 3,2 MP falla `doc_exact` en 40, cada uno clasificado por su causa raíz tras mirar el documento. No hay ningún dato de cliente: solo patrones abstractos. El detalle por documento queda en `~/private-docs`.

| Categoría | n | Lo aciertan Ember / Spark / 35B-A3B (3,2 MP) | Techo ponderado |
|---|---|---|---|
| Ruteo a `no_factura` | 7 | 3 / 2 / 0 | 3,5 pp |
| Estructura de `tax_breakdown` | 12 | 11 / 12 / 5 | 11,0 pp |
| Semántica del total | 4 | 2 / 3 / 1 | 2,8 pp |
| Emisor frente a cliente | 4 | 4 / 4 / 2 | 2,8 pp |
| Número de factura | 2 | 1 / 1 / 1 | 1,9 pp |
| Fecha de emisión | 1 | 1 / 0 / 0 | 1,0 pp |
| Lectura de caracteres | 4 | 3 / 2 / 2 | 1,8 pp |
| Maquetación que el generador no produce | 4 | 4 / 4 / 2 | 2,8 pp |
| Convención o scorer | 2 | 0 / 0 / 1 | 1,4 pp |

Las categorías que pesan son datos, no imágenes difíciles: Ember o Spark resuelven todos los fallos de `tax_breakdown` y de emisor frente a cliente.

**Patrones (abstractos):**
- **`tax_breakdown`:** 7 de los 12 son facturas extranjeras o de exportación sin IVA impreso. El SFT v2 deja el desglose vacío y `vat_rate` a null, cuando la convención pide una fila al 0 %. gen-v4 ya lo cubre, pero el SFT v2 se entrenó con gen-v3. Los demás: recargo de equivalencia con varios tipos, una fila exenta junto a una gravada, tablas rellenas con filas de base cero.
- **Ruteo:** resúmenes de trayecto sin el título "factura", albaranes valorados con IVA, abonos titulados solo "ABONO", tickets con comprobante de tarjeta y propina, billetes de transporte con una sola línea de número de factura simplificada, fotos giradas 180°.
- **Emisor frente a cliente:** emisor solo como logo, rejilla de ERP con el NIF del cliente, facturas de marketplace (plataforma frente a vendedor), capturas de software contable.
- **Total:** negativos con el signo detrás, "importe a pagar" bajo el total, recargas o fidelización después del total, facturas que solo llevan suplidos.
- **NIF del emisor:** solo dentro de la frase del registro mercantil, o sin etiqueta bajo el membrete.

**Auditoría del gold:** en 12 documentos, Ember y Spark coinciden entre sí y contradicen la etiqueta. Son 29 campos candidatos, y ninguno resulta ser un error de la etiqueta según las convenciones escritas. Una página con dos facturas debería excluirse como `multi_doc`. Cinco discrepancias vienen de que el scorer no quita el prefijo ES de los NIF españoles, cuando las etiquetas sí lo quitan.

**Arreglos ordenados por ganancia esperada:**
1. Una fila al 0 % cuando no hay IVA impreso (+6 pp).
2. Ruteo: precios más IVA pesan más que el título (+2 a +3,5 pp).
3. Normalizar el prefijo ES en el scorer (+0,5 pp directo; desbloquea 3 ruteos).
4. Emisor frente a cliente (+2,8 pp).
5. Ubicación del NIF del emisor (+2,4 pp).
6. Recargo y desgloses con varios tipos (+2,5 pp).
7. Semántica del total (+2 pp).
8. Tablas rellenas o apiladas (+1 pp).
9. Pistas del número de factura (+1 pp).
10. Higiene de etiquetado (+0,5 pp).
11. Lecturas de caracteres (+1 pp).
12. Documentos con solo fecha de operación (+1 pp).

Las ganancias se solapan y no se pueden sumar.
