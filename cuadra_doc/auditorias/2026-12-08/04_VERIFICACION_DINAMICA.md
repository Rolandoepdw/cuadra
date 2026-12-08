# 04 — Verificación dinámica

**Fecha:** 2026-12-08
**Entorno:** Windows, `backend/.venv` con Python 3.13, Node.js con Vite 6.4.4
**Base usada:** bases temporales creadas por las pruebas y por los scripts de
reproducción. No se abrió `backend/data/cuadra.db` ni se envió nada a Telegram.

## 1. Suite completa del backend

```powershell
cd backend
.venv\Scripts\python.exe -m unittest discover -s tests
```

Resultado:

```text
Ran 811 tests in 180.379s
OK
```

Segunda corrida, con caché de importación en caliente:

```text
Ran 811 tests in 74.274s
OK
```

Conclusión: la suite existente pasa. No cubre los caminos de `DOM-01`,
`AG2-02`, `CHN-01`, `AG2-04`, `AG2-08` ni `DOM-02`; ver `TST-02`.

## 2. Tipos y build del dashboard

```powershell
cd dashboard
npx tsc --noEmit
```

Resultado: exit 0, sin errores.

```powershell
cd dashboard
npm run build
```

Resultado:

```text
vite v6.4.4 building for production...
✓ 2329 modules transformed.
../backend/cuadra/web_dashboard/index.html                 0.51 kB
../backend/cuadra/web_dashboard/assets/index-*.css        31.24 kB │ gzip: 6.38 kB
../backend/cuadra/web_dashboard/assets/index-*.js        994.92 kB │ gzip: 286.89 kB
✓ built in 4.85s
```

Vite advierte que el chunk JS supera 500 kB. El build termina con exit 0.
Ver `DSH-01`.

## 3. Compilación de Python

```powershell
cd backend
.venv\Scripts\python.exe -m compileall -q cuadra
```

Resultado: exit 0. No se encontraron errores de sintaxis.

## 4. Escaneo de secretos en archivos versionados

Se recorrieron los 346 archivos de `git ls-files` con patrones de:

- token de Telegram (`123456789:AA...`);
- claves OpenAI (`sk-...`);
- claves Google (`AIza...`);
- claves privadas PEM;
- `API_HASH` hexadecimal.

Resultado: **sin secretos reales**. Solo aparecen placeholders de ejemplo en
`backend/.env.example` y `cuadra_doc/08_telegram_userbot.md`. El `.env` real no
está versionado.

## 5. Reproducción de `DOM-01` (comisión)

Se creó una venta con cantidad 2 en un producto `FIXED` de 10 USD/unidad y se
cambió a 3. Luego se repitió con un producto `PERCENT` al 10 % y cantidad 1→2.

```text
product 1: qty 2->3; amount 200.0->300.0 (expected 300.0); commission_total 20.0->60.0
  ledger total=300.0 earned=60.0 payout=240.0
product 3: qty 1->2; amount 200.0->400.0 (expected 400.0); commission_total 20.0->80.0
  ledger total=400.0 earned=80.0 payout=320.0
```

La comisión correcta era 30.0 y 40.0. El defecto está confirmado. Evidencia
completa en `evidencia/repro_dom_01.txt`.

## 6. Reproducción de `DOM-02` (stock)

Primero se intentó guardar stock negativo y stock 0 en un producto sin
reservas. Después se creó una venta de 2 unidades (reserva 2), se puso el stock
físico a 0 y se intentó entregar.

```text
stock set to -1 -> -1 available 0
stock set to 0 -> 0 available 0

before stock 5 reserved 2
after stock 0 reserved 2 available 0
deliver rejected: Invalid physical stock is below the reserved quantity
```

El dominio acepta ambos valores; la entrega falla después. Evidencia en
`evidencia/repro_dom_02.txt`.

## 7. Reproducción de `AG2-02` (RateLimited en outbox v2)

Se encoló un mensaje y se envió un `RateLimited(3600)` (FloodWait de una hora)
en tres intentos con fechas futuras.

```text
1 PENDING 1 2026-12-08 08:23:40 RateLimited: FloodWait 3600s
2 PENDING 2 2026-12-08 08:23:45 RateLimited: FloodWait 3600s
3 FAILED 3 2026-12-08 08:23:55 RateLimited: FloodWait 3600s
final FAILED
```

El mensaje pasa a `FAILED` a los 35 s aunque Telegram pidió una hora. Evidencia
en `evidencia/repro_ag2_02.txt`.

## 8. Comprobaciones de lectura que no requirieron ejecución

| Hallazgo | Cómo se confirmó |
|---|---|
| `CHN-01` | `rg` muestra que `_pace_send` solo se llama desde handlers v1; el worker v2 llama `adapter.send_text` directo |
| `AG2-03` | `rg` no encuentra purga de `conversation_events`; `purge_old_messages` solo borra `messages` |
| `AG2-04` | `events.list_events` limita a 1000; `conversation_state` no tiene `last_event_id` |
| `AG2-05` | `_INTENT_MAP` no incluye `SMALL_TALK`; `abusive` nunca se asigna |
| `AG2-06` | `actions.escalate_question` no llama `set_status`; `handoff_resolved` no se escribe |
| `AG2-07` | No hay ruta/panel de outbox; `alerts`, `turn_decisions` y `llm_usage` no se insertan |
| `AG2-08` | `conversation_panel.close` solo borra `process_turn`; `send_message` no comprueba `CLOSED` |
| `INF-01` | `require_pin` no tiene rate limit; `pin.ts` usa `localStorage` |
| `INF-02` | `executescript` + inserción posterior; sin transacción global |
| `INF-03` | `log.critical` sin `raise` ni modo solo lectura |
| `INF-04` | La columna `api_key` se escribe en claro |
| `DOM-03` | `close_idle` no toca ventas; no hay job de expiración |
| `TST-01` | No existe `.github`, `pyproject.toml`, `ruff`, `mypy`, `coverage` |
| `TST-02` | Las pruebas citadas no cubren los casos reproducidos |

## 9. Lo que no se ejecutó

| Prueba | Motivo |
|---|---|
| Envío real a Telegram | Evitar tocar la cuenta y generar FloodWait |
| Llamada al modelo real | La calidad del modelo no es el objetivo; se probó el contrato de fallo por lectura |
| Carga/soak | Requiere una ventana y un entorno dedicados |
| Pentest de red | Sin autorización ni entorno aislado |
| E2E de navegador | Se usó `tsc` + build; no Playwright |
| Restore de backup | No hay backup automatizado que probar (ver `INF-05`) |

## 10. Conclusión de la verificación

La red de seguridad actual detecta regresiones de v1 y de la mayoría de v2,
pero **no** las cuatro rutas que más riesgo tienen: comisión con cantidad base
> 1, rate limit del outbox v2, pacing v2 y stock inválido. Los tres primeros se
reprodujeron de forma aislada; el cuarto se confirmó con una venta y una
entrega fallida.
