# Auditoría de Cuadra — 2026-12-08

**Repositorio:** `C:\Rolando\AProjects\cuadra`
**Rama:** `v2`
**Commit auditado:** `7b49d80` (`fix(v2): treat generic discovery as a catalog list`)
**Fecha de la revisión:** 2026-12-08
**Tipo:** auditoría técnica integral, estática y dinámica
**Alcance:** código de producción, migraciones, pruebas, scripts y documentación.
No se auditaron la calidad del modelo ni los datos reales de la base local.

> **Actualización 2026-12-08:** el bloque funcional de esta auditoría fue
> corregido. El veredicto y las cifras de este README describen el commit
> auditado `7b49d80`. El estado posterior, con lo resuelto y lo diferido, está
> en [`08_ESTADO_CORRECCION.md`](08_ESTADO_CORRECCION.md).

## Veredicto

Cuadra tiene una base funcional sólida: **811 pruebas pasan**, `tsc` compila,
el dashboard construye y la separación entre el dominio determinista y el LLM
está bien reflejada en el código. La auditoría no encontró secretos reales en
archivos versionados.

La rama `v2` todavía **no está lista para un cutover global**. Las brechas más
graves están en cuatro frentes:

1. **Dinero:** editar la cantidad de una venta corrompe la comisión cuando la
   venta original tenía más de una unidad.
2. **Entrega:** el outbox de v2 no entiende `RateLimited` y puede marcar como
   `FAILED` un mensaje que solo esperaba un FloodWait.
3. **Anti-ban:** el outbox de v2 se salta el token bucket y el piso por chat;
   puede enviar ráfagas sin la protección que sí usa v1.
4. **Fallo del modelo:** si el compositor de v2 falla dos veces, el cliente
   queda sin respuesta y el turno no se escala ni se cierra de forma visible.

## Cifras

| Severidad | Cantidad |
|---|---:|
| Crítico | 1 |
| Alto | 6 |
| Medio | 12 |
| Bajo | 11 |
| **Total** | **30** |

## Lectura recomendada

1. [`03_HALLAZGOS.md`](03_HALLAZGOS.md) — lista canónica y detalle de los 30 hallazgos.
2. [`04_VERIFICACION_DINAMICA.md`](04_VERIFICACION_DINAMICA.md) — comandos, resultados y reproducciones.
3. [`05_RIESGOS_Y_PRIORIDADES.md`](05_RIESGOS_Y_PRIORIDADES.md) — matriz y orden de ataque.
4. [`06_BACKLOG_Y_CRITERIOS.md`](06_BACKLOG_Y_CRITERIOS.md) — tickets propuestos y criterios de aceptación.
5. [`areas/`](areas/) — evidencia por área (A–H).
6. [`07_BITACORA.md`](07_BITACORA.md) — qué se leyó, qué se ejecutó y qué no se tocó.
7. [`08_ESTADO_CORRECCION.md`](08_ESTADO_CORRECCION.md) — estado posterior: corregido y diferido.

## Lo que está bien y conviene preservar

- La regla «el LLM interpreta y redacta; el código decide» está implementada de
  forma consistente en v1 y en el runtime v2.
- La reserva de stock y el asiento del ledger de una venta nueva son atómicos
  (`sales.create_sale`).
- La correlación de acuses del TCP exige código o un único candidato; no adivina.
- Todos los routers `/api` están detrás de `require_pin`.
- `/media` solo publica `data/fotos`; el resto de `DATA_DIR` devuelve 404.
- `/api/debug/*` falla cerrado si `CUADRA_DEBUG` no vale `1`.
- Los mensajes de error de la cola distinguen fallos transitorios, permanentes y
  rate limits de Telegram.
- La suite es rápida para su tamaño: 811 pruebas en 74–180 s según caché.

## Límites de esta revisión

- No se hicieron envíos reales a Telegram ni se llamó al modelo real.
- No se probó carga, soak ni concurrencia multi-proceso.
- No se auditaron los datos de la base local (`backend/data/`).
- No se hizo pentest externo; la seguridad se evaluó por lectura y por las
  protecciones del arranque.
- El dashboard se verificó con `tsc` y build, no con pruebas E2E de navegador.

## Estado del árbol

La auditoría no modificó código. El árbol quedó limpio (`git status` sin
cambios) y los artefactos de build siguen en rutas ignoradas por Git.
