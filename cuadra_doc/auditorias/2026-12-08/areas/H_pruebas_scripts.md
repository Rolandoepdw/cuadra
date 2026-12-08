# Área H — Pruebas, scripts y calidad

**Hallazgos:** `TST-01`, `TST-02`.
**Revisado:** `backend/tests/**`, `backend/scripts/**`, `check_all.ps1`,
`build_dashboard.ps1`, `requirements.txt`, golden sets y runners de evaluación.

## 1. Lo que está bien

- **811 pruebas** en 47 archivos, ejecutadas en 74–180 s.
- **Cobertura amplia de v1:** catálogo, ventas, ledger, finanzas, clientes,
  memoria, grounding, referencias, cola, hardening, identidad, panel de
  conversaciones y clientes.
- **Cobertura funcional de v2:** ledger, deals, runtime, outbox, worker, policy,
  adapters, gateway, identidad, schema y rehearsal.
- **Pruebas aisladas:** bases temporales, sin Telegram ni modelo real.
- **Gate local:** `check_all.ps1` ejecuta tests, `tsc` y build; falla por exit
  code.
- **Evaluación:** `eval_agent`, `eval_conversations`, `eval_tools`,
  `eval_retrieval`, golden sets y `latency_report`.
- **Seeds:** `seed_v2` idempotente, con `--dry-run`, `--reset` y
  `--reset-conversations`.
- **Smoke:** `smoke_v2_selfchat.py` existe para una prueba real controlada.

## 2. Hallazgos

### TST-01 — Sin CI, lint, tipos de Python, cobertura ni lock

- No hay `.github/`, workflow ni pipeline.
- `check_all.ps1` es manual; nada impide un merge sin ejecutarlo.
- No hay `pyproject.toml`, `ruff`, `mypy`, `pyright`, `pytest` ni `coverage`.
- `requirements.txt` no fija versiones (excepto `av<19`).
- **Impacto:** regresiones como las de esta auditoría pueden entrar sin señal;
  instalaciones nuevas pueden traer dependencias incompatibles.
- **Recomendación:** CI local/remoto, lock de dependencias, lint, tipos y
  cobertura mínima.

### TST-02 — Faltan regresiones para las rutas críticas

| Ruta | Prueba existente | Falta |
|---|---|---|
| Comisión al editar cantidad | 1→2 | 2→3 FIXED y 1→2 PERCENT |
| Outbox v2 con `RateLimited` | Fallo genérico | FloodWait largo, `retry_at` |
| Pacing v2 | — | Ráfaga, piso por chat, topes/min |
| Stock inválido | — | Negativo y `< stock_reserved` |
| Proyección v2 | Fold básico | >1.000 eventos y proyección obsoleta |
| Cierre con outbox | — | No enviar tras `CLOSED` |
| Escalación v2 | Creación | `WAITING_TCP` y `handoff_resolved` |
| Abuso/small talk | `Understanding` a mano | `map_intent` real |

**Impacto:** los defectos encontrados no están protegidos; un arreglo puede
volver a romperse.

## 3. Inventario de pruebas

| Bloque | Archivos | Foco |
|---|---:|---|
| v1/core | ~25 | Catálogo, ventas, finanzas, memoria, grounding, cola, hardening |
| v2 | ~14 | Ledger, deals, runtime, outbox, worker, gateway, identidad, schema |
| Evaluación | ~4 | Golden sets, eval runner, tools, retrieval |
| Paneles | ~4 | Conversaciones, clientes, customer identity, maintenance |
| Otros | ~4 | Turns, pacing, telegram identity, seed v2 |

## 4. Scripts operativos

| Script | Estado | Observación |
|---|---|---|
| `check_all.ps1` | Útil | Tests + tipos + build |
| `build_dashboard.ps1` | Útil | Instala dependencias si faltan; build |
| `seed_v2.py` | Útil | Backup en reset, dry-run |
| `seed_l3_eval.py` | Útil | Base reproducible de evaluación |
| `smoke_v2_selfchat.py` | Útil | Requiere sesión real; no ejecutado |
| `eval_agent.py` | Útil | NLU/redacción; no cubre toda la operación |
| `eval_conversations.py` | Útil | Escenarios v2; checks no observables como `unsupported` |
| `latency_report.py` | Útil | Reporte de latencias; depende de datos reales |
| `replay_turns.py` | Útil | Replay de turnos; no v2 completo |
| `resolve_supplier_peers.py` | Útil | Resuelve peer numérico |
| `backfill_*` | Útil | Migraciones de datos |
| `install_llm.ps1` | Útil | Instalación local de llama.cpp |

## 5. Cifras de la corrida

| Comando | Resultado |
|---|---|
| `unittest discover -s tests` | 811 OK, 180.379 s |
| Segunda corrida | 811 OK, 74.274 s |
| `tsc --noEmit` | 0 |
| `npm run build` | 0, 4,85 s, 2.329 módulos |
| `compileall -q cuadra` | 0 |
| Escaneo de secretos | Sin hallazgos reales |

## 6. Recomendaciones de cierre

1. Añadir una prueba por hallazgo P0/P1 antes de corregirlo.
2. Incorporar un gate de CI y un umbral de cobertura.
3. Fijar dependencias y documentar la versión de Python/Node.
4. Medir el tiempo de las pruebas por archivo; 180 s es aceptable, pero puede
   crecer con v2.
5. Añadir una prueba E2E mínima del dashboard (login, conversaciones, finanzas).
