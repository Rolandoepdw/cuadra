# Área G — Documentación

**Hallazgos:** `DOC-01`, `DOC-02`, `DOC-03`.
**Documentos revisados:** `README.md`, `cuadra_doc/01_arquitectura.md`,
`cuadra_doc/02_modelo_datos.md`, `cuadra_doc/03_persona_prompts.md`,
`cuadra_doc/agent_feature_doc/*`, `cuadra_doc/18_ESCALADO_CUADRA/*`,
`cuadra_doc/audit/*` (histórico) y `.env*.example`.

## 1. Inventario documental

| Bloque | Archivos | Líneas |
|---|---:|---:|
| `cuadra_doc/` (versionado) | 58 `.md` | ~18.800 |
| `docs/` | 1 imagen (`cover.jpg`) | — |
| `cuadra_doc/audit/` | evidencia histórica | **ignorada por Git** |
| `cuadra_doc/auditorias/` | esta revisión | versionada |

La documentación es amplia y útil: visión, arquitectura, modelo de datos,
runbook, bitácoras de pruebas reales, planes L3 y diseño v2. El problema no es
la cantidad, sino la **coherencia del estado**.

## 2. Hallazgos

### DOC-01 — Arquitectura y modelo de datos no cubren el estado actual

| Documento | Línea | Afirmación | Realidad |
|---|---:|---|---|
| `02_modelo_datos.md` | 4 | «implementado (migraciones 001–024)» | Hay 29 migraciones |
| `02_modelo_datos.md` | 63 | Enumera 24 migraciones, termina en `024` | Faltan `025`–`029` y las tablas v2 |
| `01_arquitectura.md` | — | Describe el núcleo v1/L3 | No hay runtime v2, ledger, outbox ni engine switch |
| `README.md` | 161 | «024 = multi-categoría» | `029` es la última |
| `README.md` | 271-286 | Estado hasta L3.7.1/P0 | No menciona v2, outbox ni cutover |

**Impacto:** un operador nuevo no puede reconstruir el estado real; el diseño
v2 y el código v2 se confunden; el runbook se apoya en un modelo de datos
incompleto.

**Recomendación:** actualizar `02_modelo_datos` a `001–029` y añadir las tablas
v2; añadir una sección v2 a `01_arquitectura`; poner el estado de v2 en el
README con un enlace a esta auditoría.

### DOC-02 — Afirmaciones puntuales obsoletas

| Documento | Línea | Dice | Realidad |
|---|---:|---|---|
| `README.md` | 14 | `alt="735 tests"` | 811 pruebas |
| `README.md` | 248 | `grounding on` «no bloquea» | Reintenta y bloquea (`orchestrator.py:1095-1152`) |
| `V2_AGENTE_VENTAS.md` | 780 | flag `AGENT_V2` | `CUADRA_AGENT_ENGINE` |
| `V2_AGENTE_VENTAS.md` | 821 | `tcp_process` v2 | No consulta el engine |
| `V2_AGENTE_VENTAS.md` | 428 | deadline 15–20 s | Default 60 s |
| `backend/.env.remote.example` | 5 | «no envía x-opencode-session» | `llm.py:141` sí lo envía |

**Impacto:** decisiones de operación basadas en una premisa falsa; el badge es
cosmético, pero las variables y el grounding no.

### DOC-03 — Auditoría histórica no versionada

- `.gitignore` contiene `cuadra_doc/audit/`.
- La auditoría 2026-11-29 y su evidencia A–H no están en un clon limpio; solo
  el triage `17_TRIAGE_AUDITORIA.md`.
- **Impacto:** no se pueden verificar los IDs históricos ni comparar revisiones.
- **Recomendación:** mantener `auditorias/AAAA-MM-DD/` versionada y enlazada;
  si se conserva evidencia cruda, que sea acotada y sin PII.

## 3. Documentos que sí están alineados

- `00_decisiones.md` y `agent_feature_doc/14` describen la visión y las
  decisiones del agente con suficiente detalle.
- `agent_feature_doc/11_RUNBOOK_OPERACION.md` cubre arranque, backups,
  escalaciones y operación; es la mejor base para actualizar el estado v2.
- `18_ESCALADO_CUADRA/V2_AGENTE_VENTAS.md` es honesto en varias tablas
  («Pendiente», «falta pacing/flood»), pero mezcla estado y plan.
- `agent_feature_doc/17_TRIAGE_AUDITORIA.md` sigue siendo el mejor resumen de
  la deuda histórica y de lo que se decidió diferir.

## 4. Deriva de estado: qué falta documentar

| Tema | Dónde debería estar | Estado |
|---|---|---|
| `AGENT_ENGINE` y override por conversación | README, arquitectura | Ausente |
| `conversation_events`/`conversation_state` | modelo de datos | Ausente |
| `outbox` y worker v2 | arquitectura, runbook | Ausente |
| `deals` y enlace con ventas | modelo de datos | Ausente |
| Retención del ledger v2 | privacidad/runbook | Ausente |
| Cutover y rollback v2 | runbook | Parcial en diseño |
| Variables `CUADRA_AGENT_V2_*` | README | Ausente |
| Alertas/coste/operación | diseño v2 | Prometido, no implementado |

## 5. Recomendaciones

1. Un documento «estado actual» de una página, actualizado con cada release.
2. Actualizar `02_modelo_datos` y `01_arquitectura` en el mismo commit que la
   migración `030` (si existe) o con la realidad actual.
3. Corregir las afirmaciones puntuales de `DOC-02`.
4. Enlazar esta auditoría desde `README.md` y `17_TRIAGE_AUDITORIA.md`.
5. Añadir una comprobación de enlaces/flags al gate local.
