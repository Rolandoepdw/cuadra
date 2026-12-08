# Área C — Agente v1/L3: orquestación, prompts y mantenibilidad

**Hallazgos:** `AG1-01`.
**Código revisado:** `ai/orchestrator.py`, `ai/pipeline.py`, `ai/turn/*`,
`ai/grounding.py`, `ai/guardrails.py`, `ai/llm.py`, `ai/prompts.py`,
`ai/memory.py`, `ai/tracing.py`, `ai/queue.py`.

## 1. Lo que está bien

- **Separación de autoridad:** el LLM clasifica/redacta; la política, el
  catálogo y las ventas deciden. El pipeline determinista sigue siendo la ruta
  principal de v1.
- **Grounding real desde L3.8a:** `orchestrator.py:1068-1152` valida
  afirmaciones; en modo `on` reintenta y bloquea, no solo registra.
- **Guardrails de composición:** precios, stock, zona, fecha, estado y promesas
  al proveedor se validan antes de encolar (`ai/guardrails.py`).
- **Trazas redactadas:** `traces` y `llm_calls` aplican `redact.text`/
  `redact.completion`; retención de 30 días (`ai/tracing.py:55-67,357-381,439-470`).
- **Cola robusta:** distingue transitorio, permanente y `RateLimited`; no consume
  intentos por pacing local (`ai/queue.py:291-360`).
- **Fallback v1:** cuando el compositor no está disponible, el pipeline usa una
  respuesta determinista; los tests lo cubren.
- **Presupuesto de contexto:** `ContextBuilder` recorta por tokens y conserva
  hechos/producto (`ai/context.py`).

## 2. Hallazgo

### AG1-01 — `send_message` duplicado y funciones gigantes

- `ai/handlers.py` define `send_message` dos veces: línea 90 y línea 635. La
  primera queda sombreada; la segunda añade tracing.
- `run_turn` (669 líneas) y `_decide` (508 líneas) concentran demasiadas
  responsabilidades.
- El archivo `handlers.py` tiene 73 KB y mezcla cola, turnos, envío, TCP,
  difusiones y mantenimiento.
- **Riesgo:** un cambio en la copia muerta no tiene efecto; las funciones
  grandes son difíciles de probar y de revisar.
- **Recomendación:** eliminar la primera definición y extraer `run_turn` por
  etapas sin cambiar comportamiento. Medir cobertura/CRAP después.

## 3. Estado de los hallazgos históricos de v1

La auditoría de 2026-11-29 dejó 170 hallazgos. Esta revisión no los repite, pero
verificó los frentes que podían seguir vivos:

| Tema histórico | Estado observado |
|---|---|
| `/media` sirve todo `DATA_DIR` | Corregido: solo `fotos` |
| `commission_ledger` con columnas inexistentes | Corregido (B-01), pero aparece `DOM-01` en la lógica |
| Fallback Markdown sobre FloodWait | Corregido: no reintenta flood |
| Identidad de conversación por último inbound | Corregido al quedar un solo userbot |
| PIN `0000` + debug | Defaults cerrados; queda `INF-01` |
| PII sin redactar en trazas | Corregido con `redact` |
| `grounding on` no-op | Corregido: reintenta/bloquea |
| `send_message` duplicado | **Sigue presente** (`AG1-01`) |
| Migraciones no transaccionales | **Sigue presente** (`INF-02`) |
| Scripts con PIN fijo | Corregido en arranque |

## 4. Riesgos específicos de v1

- **Contexto largo:** la ventana de 50 mensajes y el presupuesto de 12.000
  tokens pueden recortar hechos si la conversación crece; el resumen cada 10
  mensajes mitiga, pero no se midió en esta revisión.
- **Grounding:** el modo por defecto es `shadow`; un despliegue que no lo cambie
  no bloquea afirmaciones no sustentadas. Es una decisión de operación, no un
  defecto oculto.
- **Tool calling:** `CUADRA_AGENT_TOOLS_MODE=off` por defecto; el planner no es
  la ruta principal. La evaluación de 6 casos no es una garantía de producción.
- **Prompts:** el system prompt y el NLU ligero son distintos; la documentación
  de prompts debe reflejar cuál se usa en cada ruta.

## 5. Recomendaciones

1. Eliminar el `send_message` muerto y añadir una prueba de importación.
2. Extraer `run_turn` y `_decide` en unidades verificables.
3. Medir el contexto real en conversaciones largas (tokens, recortes, hechos).
4. Documentar que `grounding=shadow` no bloquea y que `on` es el modo seguro.
5. No tocar la lógica de v1 mientras se corrige v2; aislar los cambios de dinero
   en `DOM-01`.
