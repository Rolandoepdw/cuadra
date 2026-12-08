# 05 — Riesgos, prioridades y decisión de cutover

## 1. Lectura ejecutiva

El riesgo de Cuadra ya no está en el núcleo determinista de v1 —la auditoría
anterior y esta confirman que los P0 de dinero/seguridad de v1 siguen
corregidos—. El riesgo está en la **capa nueva de v2** y en dos validaciones del
dominio que afectan a ambos motores.

La regla de cutover propuesta es simple:

> **No activar `v2` de forma global hasta cerrar los P0 y P1 de esta tabla.**
> Mantener `CUADRA_AGENT_ENGINE=v1` como default y usar v2 solo en
> conversaciones de prueba mientras se corrigen.

## 2. Matriz de riesgo

Probabilidad/impacto en el uso previsto (un solo equipo, Telegram, operador
humano, catálogo local).

| ID | Probabilidad | Impacto | Riesgo | Prioridad |
|---|---|---|---|---|
| `DOM-01` | Alta (corrección de cantidad) | Alto (dinero) | **Crítico** | P0 |
| `AG2-01` | Media (caída de modelo/guardrail) | Alto (cliente sin respuesta) | Alto | P0 |
| `AG2-02` | Media (FloodWait) | Alto (mensaje perdido) | Alto | P0 |
| `CHN-01` | Media (ráfaga v2) | Alto (bloqueo de cuenta) | Alto | P0 |
| `AG2-03` | Media (uso continuo) | Alto (PII) | Alto | P0 |
| `INF-01` | Baja/Media (LAN) | Alto (control/PII) | Alto en LAN | P1 |
| `DOM-02` | Media (edición manual) | Medio (stock/entrega) | Medio | P1 |
| `AG2-04` | Media (conversación larga) | Medio (estado) | Medio | P1 |
| `AG2-05` | Media (abuso/saludo) | Medio (seguridad/persona) | Medio | P1 |
| `AG2-06` | Alta (cada escalación v2) | Medio (panel/ledger) | Medio | P1 |
| `AG2-07` | Alta (falta de panel) | Medio (operación) | Medio | P1 |
| `AG2-08` | Baja/Media (cierre) | Medio (respuesta fuera de contexto) | Medio | P1 |
| `DOM-03` | Media (venta abandonada) | Medio (stock) | Medio | P1 |
| `INF-02` | Baja (fallo de migración) | Alto (base parcial) | Medio | P1 |
| `INF-03` | Baja (corrupción) | Alto (datos) | Medio | P1 |
| `INF-04` | Baja (copia de DB) | Alto (claves) | Medio | P2 |
| `DOC-01` | Alta (ya ocurre) | Medio (operación) | Medio | P1 |
| `TST-01` | Alta (ya ocurre) | Medio (regresiones) | Medio | P1 |
| `TST-02` | Alta (ya ocurre) | Medio (regresiones) | Medio | P1 |
| `AG1-01` | Media | Bajo | Bajo | P2 |
| `AG2-09` | Alta (tras vender) | Bajo | Bajo | P2 |
| `AG2-10` | Baja (crash) | Bajo/Medio | Bajo | P2 |
| `CHN-02` | Baja | Bajo | Bajo | P2 |
| `DSH-01` | Alta (siempre) | Bajo | Bajo | P2 |
| `DSH-02` | Media | Bajo | Bajo | P2 |
| `DOC-02` | Alta (ya ocurre) | Bajo | Bajo | P2 |
| `DOC-03` | Alta (ya ocurre) | Bajo | Bajo | P2 |
| `INF-05` | Baja | Alto (pérdida) | Bajo/Medio | P2 |
| `INF-06` | Alta (ya ocurre) | Bajo | Bajo | P3 |
| `INF-07` | Baja | Bajo | Bajo | P3 |

**P0** = antes de cualquier cutover; **P1** = antes de operación normal con v2;
**P2** = siguiente iteración; **P3** = higiene.

## 3. Escenarios de fallo concretos

### 3.1 El operador corrige la cantidad de una venta

1. El cliente pide 2 unidades y luego 3.
2. `sales_flow` llama a `update_sale_quantity`.
3. El importe se recalcula bien, pero la comisión se recalcula sobre el total
   anterior como si fuera una tarifa.
4. El operador ve una comisión inflada; el `supplier_payout` queda mal.

**Mitigación inmediata:** no editar cantidades de ventas con cantidad base > 1
hasta corregir `DOM-01`; si se hace, revisar el ledger a mano.

### 3.2 El modelo se cae a mitad de un turno v2

1. El gateway agota los modelos o el compositor viola guardrails dos veces.
2. El runtime lanza; el turno se libera; la cola reintenta tres veces.
3. El job termina `FAILED`; el cliente no recibe nada; el turno queda `OPEN`.

**Mitigación inmediata:** mantener v2 solo en conversaciones de prueba y
monitorizar `jobs`/turnos. Arreglar `AG2-01` antes de operar.

### 3.3 Telegram responde FloodWait

1. El adapter lanza `RateLimited`.
2. El worker v2 lo trata como error genérico y aplica backoff de 5/10/20 s.
3. El mensaje pasa a `FAILED` mucho antes de que termine el FloodWait.

**Mitigación inmediata:** no operar v2 con ráfagas; arreglar `AG2-02` y
`CHN-01` antes de un cutover.

### 3.4 Un operador pone stock 0 con reservas

1. El panel permite guardar stock 0 aunque haya 2 reservadas.
2. La venta reservada falla al entregar.
3. El stock queda inconsistente y el operador no ve la causa.

**Mitigación inmediata:** validar el campo en el panel y en el dominio; mostrar
la diferencia `stock - reservado`.

### 3.5 Se cierra una conversación con un outbox pendiente

1. El operador cierra para tomar el control.
2. El worker v2 (o el job `send_message`) envía la respuesta pendiente.
3. El cliente recibe un mensaje que el operador creía cancelado.

**Mitigación inmediata:** revisar el outbox antes de cerrar; arreglar `AG2-08`.

## 4. Fortalezas que reducen el riesgo

- **Default v1:** `CUADRA_AGENT_ENGINE` cae a `v1` si no se configura; el
  rollback es inmediato por settings.
- **Reserva atómica:** `create_sale` inserta venta, ledger y reserva en una
  transacción; si la reserva falla, no queda venta.
- **Sin invento de precios:** la ruta determinista y los guardrails impiden que
  el LLM fije precio/stock en la respuesta.
- **Acuses TCP sin adivinación:** con varios candidatos se pide referencia.
- **PIN en todos los routers:** no hay endpoints de datos sin autenticación.
- **Media acotada:** solo `data/fotos` es público.
- **Debug cerrado:** `CUADRA_DEBUG=0` por defecto y 404 si no está activo.
- **Redacción de trazas:** `traces` y `llm_calls` aplican `redact` y retención
  de 30 días.
- **Suite amplia:** 811 pruebas y un `check_all.ps1` que ya detecta la mayoría
  de regresiones de v1.

## 5. Decisión de cutover propuesta

| Etapa | Criterio |
|---|---|
| **Ahora** | v1 default; v2 solo en conversaciones de prueba; no editar cantidades > 1 sin revisar ledger |
| **Antes de v2 global** | Cerrar `DOM-01`, `AG2-01`, `AG2-02`, `CHN-01`, `AG2-03` y `INF-01`; añadir regresiones de `TST-02` |
| **Antes de operación normal** | Cerrar `DOM-02`, `AG2-04`–`AG2-08`, `DOM-03`, `INF-02`/`INF-03`, actualizar `DOC-01` |
| **Siguiente iteración** | `INF-04`–`INF-07`, `DOC-02`, `DOC-03`, `DSH-01`/`DSH-02`, `AG1-01`, `AG2-09`/`AG2-10` |

## 6. Qué vigilar en producción mientras tanto

- `jobs` con `status='FAILED'` y `last_error` de tipo `RateLimited`.
- `outbox` con `status='FAILED'` o `SENDING` viejo.
- `sales` `PENDING_DISPATCH`/`PENDING_APPROVAL` con stock reservado y edad > 24 h.
- `conversation_state` con `mode='HANDOFF'` y una escalación ya respondida.
- `conversations` con `status='ACTIVE'` y escalación abierta.
- `llm_calls` con error y `llm_attempts` fallidos por modelo.
- `PRAGMA quick_check` en el arranque; no ignorar el `log.critical`.

## 7. Riesgo residual aceptado

Aun cerrando los P0/P1, quedan riesgos que esta auditoría no puede eliminar:

- el modelo local puede alucinar dentro de los límites que los guardrails no
  cubren;
- Telegram puede limitar la cuenta por razones ajenas al pacing;
- una sola máquina y una sola base SQLite siguen siendo un punto único de fallo;
- la calidad del catálogo (specs, fotos, zonas) no se evalúa aquí.

Estos riesgos deben quedar escritos en el runbook y revisarse en la próxima
auditoría, no ocultarse por una suite verde.
