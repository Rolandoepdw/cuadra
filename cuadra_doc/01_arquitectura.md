---
tipo: arquitectura
proyecto: Cuadra
estado: diseño + implementación (Hitos 1–7)
actualizado: 2026-10-30
tags: [arquitectura, backend, colas, dashboard, windows]
---

# 01 — Arquitectura Técnica (Fase 1)

> Base de decisiones: `00_decisiones.md`. Este documento describe *cómo* se materializa lo decidido.

## 1. Vista general

```
[Tu laptop — Windows]
│
│  ┌──────────────────────────────────────────────────────────────┐
│  │  cuadra-core  (un solo proceso Python: FastAPI + asyncio)    │
│  │                                                              │
│  │   Telegram userbot (Telethon) ◄──────────┐                   │
│  │   API Dashboard (REST + PIN) ◄───────────┤                   │
│  │   Scheduler broadcasts (APScheduler) ◄───┤   entradas        │
│  │                                          ▼                   │
│  │   ┌──────────── cola persistente (jobs en SQLite) ──────────┐  │
│  │   │  transcribe_audio → generate_reply → send             │  │
│  │   └──────────────────────────┬────────────────────────────┘  │
│  │                              ▼                               │
│  │   domain/  catalog · conversations · escalations · sales     │
│  │            broadcasts · events                               │
│  └──────────────────────────┬───────────────────────────────────┘
│                             │ HTTP local
│        ┌────────────────────┼────────────────────┐
│        ▼                    ▼                    ▼
│   llama.cpp (GPU, :8080)  faster-whisper      SQLite (WAL)
│   server propio de Cuadra (en proceso, CPU)   cuadra.db + fotos/
│   Nemotron 4B ~2.6 GB   4 hilos
│
│   Dashboard React Web  →  build estático servido por FastAPI
│   (acceso desde móvil/laptop en la misma red local, con PIN)
│
[Fase 2] gateway WhatsApp (proceso Node nativo en Windows, sin Docker)
         → webhook hacia cuadra-core en el mismo puerto FastAPI
```

## 2. Estructura del monorepo

```
cuadra/
├── cuadra_doc/                # esta documentación
├── backend/
│   ├── cuadra/
│   │   ├── main.py           # app FastAPI + lifespan (arranca todo)
│   │   ├── config.py         # settings (rutas, PIN, LLM) + carga de .env
│   │   ├── db.py             # conexión SQLite, WAL, migraciones
│   │   ├── instance.py       # guard de instancia única (evita pollings duplicados)
│   │   ├── domain/
│   │   │   ├── catalog.py        # suppliers (TCP), products, images, categories
│   │   │   ├── conversations.py  # customers, sesiones, mensajes, contexto
│   │   │   ├── events.py         # auditoría (tabla events)
│   │   │   ├── errors.py         # errores de dominio
│   │   │   ├── escalations.py    # escalado al TCP + flujo inverso (Hito 5)
│   │   │   ├── broadcasts.py     # grupos, campañas, render y estrategia (Hito 7)
│   │   │   ├── settings.py       # settings mutables + defaults de difusión
│   │   │   └── sales.py          # ventas, ledger, comisiones (Hito 8)
│   │   ├── channels/
│   │   │   ├── __init__.py       # registry de adaptadores (get_adapter)
│   │   │   ├── base.py           # interfaz Channel (Protocol)
│   │   │   ├── telegram_user.py  # Telethon: entrada 1:1 + salida/difusiones
│   │   │   └── rate_limit.py     # token bucket y cooldown por cuenta
│   │   ├── ai/
│   │   │   ├── queue.py          # worker persistente + prioridades (PermanentJobError)
│   │   │   ├── handlers.py       # generate_reply, transcribe_audio, send_message,
│   │   │   │                     #   send_escalation, tcp_reply
│   │   │   ├── ingest.py         # entrada: rutea cliente vs. respuesta del TCP
│   │   │   ├── orchestrator.py   # ciclo del turno L3 (assemble→…→persist) + watchdog
│   │   │   ├── turn/             # política, frame, referencias, render, ventas, prompts
│   │   │   ├── tools/            # ToolSpec/registry y tools de lectura (catálogo, ventas, memoria, escalaciones)
│   │   │   ├── pipeline.py       # fachada legacy; delega en orchestrator
│   │   │   ├── context.py        # ContextBuilder + presupuesto de tokens
│   │   │   ├── memory.py         # hechos, perfil, resumen incremental
│   │   │   ├── grounding.py      # validación de afirmaciones contra evidencia
│   │   │   ├── tracing.py        # trazas (SQLite + log), PII
│   │   │   ├── llm.py            # cliente LLM (OpenAI-compatible | Ollama)
│   │   │   ├── llm_server.py     # supervisor de llama.cpp propio
│   │   │   ├── prompts.py        # persona, tareas y plantillas
│   │   │   └── stt.py            # faster-whisper (thread executor)
│   │   ├── api/
│   │   │   ├── auth.py           # PIN (header X-PIN)
│   │   │   ├── models.py         # esquemas de entrada (Pydantic)
│   │   │   ├── routes_dashboard.py  # salud, resumen, trazas y métricas
│   │   │   ├── routes_catalog.py    # CRUD catálogo, mutaciones e imágenes
│   │   │   ├── routes_conversations.py
│   │   │   ├── routes_customers.py
│   │   │   ├── routes_finance.py
│   │   │   ├── routes_llm.py        # start/stop/restart del LLM
│   │   │   ├── routes_broadcasts.py # grupos, campañas, send-now, log
│   │   │   ├── routes_settings.py   # estrategia de difusión
│   │   │   ├── routes_logs.py
│   │   │   └── routes_debug.py      # endpoints de desarrollo
│   │   └── scheduler/
│   │       ├── broadcasts.py    # APScheduler + topes/intervalos (Hito 7)
│   │       └── maintenance.py   # timeouts de escalado (Hito 5)
│   ├── migrations/             # SQL numerados (001_init.sql, …)
│   ├── models/                 # GGUF (gitignored)
│   ├── tools/                  # llama.cpp (gitignored)
│   ├── scripts/                # install_llm.ps1, start_llm.ps1, lab/
│   ├── data/                   # cuadra.db, fotos/, logs/ (gitignored)
│   └── requirements.txt
└── dashboard/                  # React + Vite + TS (fuente versionada)
    └── src/
        ├── main.tsx
        ├── App.tsx / router    # login PIN + rutas
        ├── lib/                # cliente HTTP (X-PIN) + hooks
        ├── componentes/        # shell, tablas, diálogos
        └── paneles/            # los 7 paneles
```

**Regla de dependencia:** `channels/` y `api/` dependen de `domain/`; `domain/` no conoce a `channels/` ni a FastAPI. `ai/` es consumido por el worker de cola. Esto es lo que permite añadir el canal WhatsApp (Fase 2) sin tocar dominio.

## 3. Adaptador de canal (interfaz)

```python
class Channel(Protocol):
    async def send_text(self, target: str, text: str) -> None: ...
    async def send_image(self, target: str, path: str, caption: str | None) -> None: ...
    async def send_audio(self, target: str, path: str) -> None: ...
    async def typing(self, target: str) -> None:  # "typing…" si el canal lo soporta

Los mensajes entrantes se normalizan a un evento interno (`channel`, `identifier`,
`type`, `body_or_path`, `sender`) — del cual cuelga todo el pipeline de negocio.
**Fase 2 = implementar `channels/whatsapp.py` y registrarla; nada más.**

- `channels/telegram_user.py` (Telethon) es el **único** adaptador de Telegram: entrada de 1:1 (clientes y TCP) y salida de difusiones. `get_sender('userbot')` devuelve ese adaptador; ya no existe `bot`. La sesión se crea una vez con `backend/scripts/telegram_login.py` y se guarda en `data/` (gitignored). Solo grupos/canales son destinos; las comunidades no se modelan.
- `api/routes_broadcasts.py` expone grupos, campañas, `send-now`, `reevaluate` y el log de envíos. `reevaluate` re-evalúa las campañas activas ignorando su `next_send_at`: si hay cupo en algún grupo dentro del ciclo actual publica ya (limpia la fecha futura); si no, la vuelve a estacionar. Es manual (botón **Reevaluar** en Difusiones); no hay auto-despertar al arrancar.

## 4. Pipeline de un mensaje entrante (cliente)

```
entrada (polling/webhook) → se guarda en `messages` y se encola
  │
  ├─ si es audio → JOB{transcribe_audio}  (faster-whisper, CPU)
  │       └─ transcripción → JOB{generate_reply}
  │
  ├─ si es imagen → se guarda en disco + sigue el mismo camino que el texto
  │
  └─ JOB{generate_reply}
        ├─ historial de la conversación (últimos N mensajes de SQLite)
        ├─ contexto: producto en discusión, stock, precio, TCP (supplier)
        ├─ LLM (llama.cpp) → intención + parámetros (JSON)
        ├─ el pipeline decide: plantilla para los casos comunes, generación
        │  libre (con JSON real del catálogo) solo para comparar/queja/otro
        ├─ respuesta guardada como mensaje OUTBOUND → JOB{send_message}
        └─ si falta un dato → crea escalación + JOB{send_escalation} al TCP
              └─ el TCP responde por Telegram → JOB{tcp_reply}
                    ├─ correlaciona por referencia `[E-…]` o, si hay un único PENDING, por ese candidato;
                    │  con varias escalaciones abiertas pide la referencia (no adivina)
                    ├─ guarda la respuesta bajo el tópico canónico (`spec_topic`) + RESOLVED
                    └─ guarda OUTBOUND al cliente → JOB{send_message}

JOB{send_message} → typing + delay humano → adaptador de canal
  (`channels.get_adapter`) → send_text / send_image / send_audio
```

El destino de salida se resuelve desde `customer_channels` (`get_channel_identifier`):
el mensaje guardado no conoce la dirección, el canal la aporta.

**Ruteo de entrada (`ai/ingest.py`):** un mensaje entrante cuyo `identifier` coincide con
el `suppliers.telegram_peer_id` (id numérico) o con el `suppliers.telegram_id` de un
proveedor activo se trata como **respuesta de TCP** (`author='tcp'`, job `tcp_reply`);
cualquier otro identificador es un **cliente** (`author='customer'`, jobs
`transcribe_audio`/`process_turn`). `ingest_incoming` devuelve
`source: customer|supplier`.

**Identidad de Telegram:** clientes y proveedores se identifican por el **id numérico**
(`customer_channels.identifier`, `suppliers.telegram_peer_id`), nunca por `@usuario`.
El username es mutable: se puede renombrar o liberar. Cuando un remitente conocido
escribe con un `@usuario` que coincide con un TCP sin peer guardado, `ingest` aprende
el id numérico y lo persiste (`supplier_peer_resolved`). Si el peer ya existe y el
remitente es otro, **no** se rutea como TCP y se emite `supplier_peer_mismatch` (el
handle pudo cambiar de dueño). El userbot atiende solo chats privados entrantes; los grupos se usan para difusión saliente, no como clientes.

### 4.1 Runtime v2 (engine conmutable)

`CUADRA_AGENT_ENGINE` o el toggle del panel eligen `v1` o `v2` por configuración,
setting global o conversación. En v2:

- **Ledger primero:** `conversation_events` es append-only e idempotente por clave;
  `conversation_state` es una proyección reconstruible con `last_event_id`. Si el
  ledger tiene eventos posteriores, la proyección se considera obsoleta y se
  vuelve a plegar antes del turno.
- **Decisión pura:** `policy`/`behavior` eligen el movimiento (`ASK_DATA`,
  `HANDOFF`, `PROPOSE_OFFER`, `CONFIRM_SALE`, `RESPECT_REJECTION`, etc.) sin
  efectos; `actions` traduce el movimiento a escrituras de dominio.
- **Venta y escalación:** la venta sigue viviendo en `sales` y
  `commission_ledger`; la escalación sigue en `escalations`. El ledger solo
  registra el estado conversacional y enlaza el `deal`.
- **Outbox:** la respuesta se encola en `outbox` y el worker la entrega con el
  mismo token bucket y piso por chat que v1. Un `RateLimited` local no consume
  intentos; un castigo real incrementa `rate_limit_hits`.
- **Degradación:** si el compositor falla, el runtime responde con una plantilla
  determinista, abre handoff visible cuando hay producto y registra
  `composer_failed` + alerta. Nunca deja al cliente sin respuesta por una caída
  del modelo.
- **Límites conocidos:** no hay todavía API/panel de operación para outbox y
  alertas, ni retención específica del ledger v2. Ambos están en el bloque de
  hardening previo a producción (auditoría `2026-12-08`).

## 5. Concurrencia y colas (punto crítico)

- **Una sola cola FIFO persistente** (`jobs` en SQLite): sobrevive a apagones; al arrancar se reanudan pendientes.
- **Instancia única obligatoria:** dos cores abrirían dos sesiones del mismo userbot y Telegram reparte los updates entre conexiones (mensajes perdidos o duplicados). `cuadra/instance.py` toma un lock (`data/cuadra.lock`) al arrancar y aborta el segundo core; los locks obsoletos se reclaman solos.
- **Worker de IA con concurrencia 1 en GPU** (`-np 1` en el server llama.cpp): mientras un prompt corre, los demás esperan en la cola. Con 2–4 usuarios el sentimiento sigue siendo humano.
- **Whisper corre en `run_in_executor`** (4 hilos CPU, no bloquea el event loop). Máximo 1 transcripción a la vez para no pelear por CPU con el LLM.
- **Prioridades:** respuestas a clientes (10) > consultas a TCP (50) > difusiones (100).
- **Timeout de escalado TCP:** `scheduler/maintenance.check_escalation_timeouts` corre cada 2 min; un escalado `PENDING` sin respuesta tras `ESCALATION_TIMEOUT_MIN` (30) se reintenta una vez (`ESCALATION_MAX_RETRIES=1`) y, si sigue sin respuesta, se marca `TIMEOUT` para que el operador lo retome. Nunca dejar la conversación colgada.
- **Recordatorio de venta estancada (`sale_followup`, v2):** `scheduler/maintenance.queue_sale_followups` corre cada 15 min. Solo mira ventas `CONFIRMED` y `NEEDS_OPERATOR` cuyo último movimiento (cambio de estado **o** mensaje entrante del cliente) supera 24 h, con conversación abierta, sin recordatorio previo y sin silencio. Un único mensaje por venta por el *outbox* (`send_message`, `external_id=sale-followup-{id}`), de 09:00 a 20:00 America/Havana. `sales.followup.mode` = `off` (por defecto) / `shadow` (solo evento `sale_followup_due`) / `on`; los estados internos (`PENDING_*`, `DISPATCHED`) siguen solo en el dashboard.
- **Delays humanos** en la salida (job `send_message`): **desactivados por defecto** (`TYPING_DELAY_* = 0`, `OUT_OF_HOURS_DELAY_* = 0`). Si se activan, typing de 1–4 s + jitter y 5–15 s fuera de horario (8–21 h, America/Havana). En difusiones, intervalo configurable por grupo/estrategia (default 5–20 min).
- **Idempotencia tras apagón:** al arrancar, los trabajos en `IN_PROGRESS` se devuelven a `PENDING` con `attempts + 1` (evento `jobs_requeued`). Antes de enviar un mensaje saliente, el worker comprueba si ya existe un evento `message_sent` para ese mensaje; si existe, el trabajo se marca COMPLETED sin reenviar. Queda una ventana residual mínima de doble envío (crash exacto entre el envío y el registro del evento): aceptable para 1:1 y documentada.
- **Logging:** `logging` con RotatingFileHandler en `data/logs/cuadra.log` (5 MB × 5 archivos). Nivel INFO en producción; DEBUG con variable de entorno. Todo trabajo fallido deja `last_error` + fila en `events`.
- **Errores del worker:** transitorios (red, modelo caído, Telegram 429) → reintento con backoff exponencial hasta `max_intentos`, luego FALLIDO. Permanentes (payload inválido, producto dado de baja, y `TelegramBadRequest` como "chat not found"/bot bloqueado, mapeado a `PermanentJobError`) → FALLIDO directo + evento `job_failed`, sin backoff infinito. El worker nunca muere sin marcar el trabajo en curso.
- **Gobernador de ritmo (una sola fuente de verdad):** `channels/rate_limit.py` es la única autoridad sobre *cuándo* puede actuar el userbot. Combina dos cosas distintas:
  - **Espera local:** piso por chat (`PER_CHAT_MIN_GAP_S`, 1 s) y token bucket (capacidad 4, recarga 1.5 s; topes 20/min y 300/h). `USERBOT_MIN_SEND_GAP_S` (1.5 s) es el gap mínimo de cuenta.
  - **Cooldown real:** `blocked_until` tras un `FloodWait`/`PeerFlood`. Sí es una sanción de Telegram y sí consume presupuesto de rate limit.

  El cooldown y el último envío viven en `sender_state` (SQLite) y sobreviven reinicios; el token bucket vive en RAM y arranca lleno al reiniciar. `GET /api/health` expone un snapshot (`pacing`) con `reason` (`ready`/`gap`/`cooldown`), `wait_s` y `next_action_at`.
- **Admisión, no estampida:** el scheduler pregunta al gobernador antes de crear un post: si el userbot está en gap/cooldown o ya hay un `send_broadcast` `PENDING`/`IN_PROGRESS`, no encola. MVP: **un solo broadcast en vuelo**. La cola tampoco reclama `send_broadcast` mientras el emisor esté ocupado; las respuestas a clientes y TCP siguen fluyendo. Así no compiten ~13 jobs por una ranura cada 1.5 s (bucket de 4 tokens).
- **Esperar no es fallar:** una espera local aparca el job (`PENDING`, `next_retry_at`) sin consumir `attempts` ni `rate_limit_hits` y sin emitir `job_rate_limited` ni `broadcast_post_failed`. Solo `FloodWait`/`PeerFlood` reales cuentan para `QUEUE_RATE_LIMIT_MAX_HITS`; los chequeos previos (`_guard_account`) y `SlowModeWait` no consumen ese presupuesto.
- **Rate limits de canal:** `FloodWait`/`PeerFlood` y `SlowModeWait` (Telethon) se convierten en error transitorio y el worker aplica backoff; no se duerme dentro del handler para no bloquear respuestas a clientes. Aplica también a difusiones. Al agotar el presupuesto de hits el job falla y `record_result` marca el post como `FAILED`.

## 6. llama.cpp y Whisper — configuración operativa

| Ajuste | Valor | Por qué |
|---|---|---|
| Gestión del server | Cuadra lo arranca/para solo (`ai/llm_server.py`: autostart + stop al cerrar) | Sin apps externas; libera VRAM al salir |
| Concurrencia | `-np 1` | En la laptop de 4 GB, una inferencia a la vez; dos provocan swap a CPU |
| Modelo | Perfil local: `CUADRA_LLM_LOCAL_MODEL` (si falta, el primer `.gguf` de `backend/models/`). Perfil remoto: `CUADRA_LLM_MODEL`. | En esta laptop: Nemotron 3 Nano 4B Q4 (~2.6 GB). El panel alterna Remoto/Local. |
| GPU / contexto | `-ngl 99`, `-c 16384` | Todo el modelo en GPU; ventana de 16K tokens (KV ~256 MiB) |
| Contexto de prompt | `CUADRA_LLM_MAX_PROMPT_TOKENS=12000` | Presupuesto blando dentro de los 16K; deja 600 de salida y 400 de margen |
| Historial | `CUADRA_HISTORY_WINDOW=50` | ~25 turnos; el recorte por presupuesto sigue actuando si la charla es más larga |
| Whisper | `small` int8, CPU, 4 hilos (validar con audios reales) | VRAM intacta para el LLM. `large` descartado en CPU. Ver §6.2 |

**Estrategia de respuesta:** el LLM **no redacta libre** para todo. Intención + slots en JSON; la respuesta comercial se arma desde **plantillas con ranuras** (precio, zona, stock, moneda) + retoque del LLM solo cuando hace falta. Rápido, consistente con la voz de marca y menos alucinaciones.

### 6.1 Gestión de la ventana de contexto del LLM

El backend **arma el prompt, no lo acumula**. Hay dos límites distintos:

| Límite | Variable | Qué controla | Coste |
|---|---|---|---|
| Ventana dura | `CUADRA_LLM_CTX` (16384) | Tokens que el servidor reserva para prompt + salida | VRAM (KV cache) |
| Presupuesto blando | `CUADRA_LLM_MAX_PROMPT_TOKENS` (12000) | Cuánto de esa ventana llena el agente | Latencia de prefill |
| Salida + margen | `LLM_MAX_OUTPUT_TOKENS` (600) + `LLM_CONTEXT_SAFETY_TOKENS` (400) | No cortar la respuesta ni el JSON | — |

El presupuesto efectivo es `min(MAX_PROMPT_TOKENS, CTX - salida - margen)`. Con 16K y 12000 quedan ~3.4K de aire. **Subir el presupuesto blando no consume VRAM**: el KV cache ya está reservado para 16K. Subir la ventana dura sí consume VRAM (~256 MiB para 16K en este modelo, medido), así que se hace midiendo.

Medición en la laptop (RTX 3050 4 GB, Nemotron 4B Q4): 16K usa ~2.86 GB de VRAM total del servidor y deja ~227 MiB libres; un prompt frío de ~10.8K tokens tarda ~7.7 s de prefill. Las conversaciones normales no llegan a ese tamaño, así que el coste solo aparece en chats largos.

Reparto típico (el total real varía; el presupuesto recorta primero el historial y luego los candidatos):

| Componente | Contenido | ~Tokens |
|---|---|---|
| System prompt + reglas | `03_persona_prompts.md` + reglas de persona | 700–900 |
| Resumen rodante | Último resumen (cada ~10 mensajes) | 100–200 |
| Historial reciente | Hasta 50 mensajes (~25 turnos) | variable |
| Contexto del producto | Precio, moneda, stock, zona TCP, especificaciones, candidatos | 200–500 |
| Evidencia del turno | Reservado para L3.8 (evidencia tipada antes de redactar) | variable |
| Mensaje actual + tarea | Último mensaje + instrucción de NLU/respuesta | 50–150 |

Reglas:
- **El NLU ligero actual** usa los últimos 3 mensajes + el texto; no recibe hechos ni producto en juego. Es una decisión de latencia, no un límite de contexto; enriquecerlo es una mejora pendiente (C-10).
- **El resumen rodante se persiste** en `conversations.context_json.summary` — sobrevive a reinicios.
- Si el historial supera el presupuesto, se recorta por la cola (más viejo afuera, resumen cubre lo esencial).
- **Escalado:** el contexto es un parámetro de despliegue, no una decisión del agente. Un modelo remoto o uno local más grande sube `CUADRA_LLM_CTX` y `CUADRA_LLM_MAX_PROMPT_TOKENS` sin tocar la lógica. No se codifica «4 GB» en prompts, tools ni reglas de negocio; la laptop es el despliegue actual, no el techo del producto.

### 6.2 Calidad de transcripción (whisper)

| Modelo (CPU, int8, 4 hilos) | Velocidad aprox. 30 s audio | Calidad español | Veredicto |
|---|---|---|---|
| base | ~4–8 s | Regular: falla números y marcas | Descartado como default |
| **small** | ~8–15 s | Buena | **Default** |
| medium | ~20–40 s | Muy buena | Upgrade si CPU aguanta |
| large-v3 | minutos | Excelente | Descartado en CPU |

- **`initial_prompt` con nombres del catálogo** (faster-whisper lo soporta): inyectar marcas/productos frecuentes ("EcoFlow, panel solar, CUP, USD…") mejora mucho el reconocimiento de marcas, números y precios — el punto donde small falla.
- **Criterio de aceptación:** probar con 10 notas de voz reales (cubano, ruido de fondo); si números/marcas fallan >2 de 10, subir a `medium` o reforzar el `initial_prompt`.
- Camino futuro (no Fase 1): si en algún momento hay VRAM holgada (carga del LLM baja), `large-v3` int8_float16 en GPU (~1–1.5 GB) vía ctranslate2 — decidir midiendo, no por supuesto.

## 7. Despliegue en Windows (sin Docker, sin WSL2)

- `cuadra-core`: proceso Python venv, arrancado con `pythonw` / tarea programada al inicio de sesión (o NSSM como servicio).
- Motor LLM: **llama.cpp propio** (build upstream, MIT) en `backend/tools/llamacpp/`, con el GGUF en `backend/models/` (única descarga grande, vía hotspot, una sola vez). Instalado por `backend/scripts/install_llm.ps1`. **No se usa Ollama.**
- faster-whisper: corre dentro del proceso Python (weights en disco, sin servidor).
- **Fase 2 (WhatsApp):** evaluar en este orden:
  1. Gateway `whatsapp-web.js` en Node nativo Windows (playwright/chromium headless) — sin Docker.
  2. Evolution API instalada como app Node nativa (posible pero menos soportado fuera de Docker).
  3. *Último recurso:* WSL2 solo para ese componente.
  La decisión se toma al arrancar Fase 2 con una prueba de baneo controlada en la línea secundaria.
- **Red:** sin puertos abiertos al exterior. Telegram por polling. Dashboard en `127.0.0.1` por defecto; `-Lan` lo expone en `0.0.0.0` y exige un PIN distinto de `0000`.

### 7.1 Mantenimiento y backups

- **Backup diario** (tarea programada de Windows):
  1. `sqlite3 cuadra.db ".backup backups\cuadra_YYYYMMDD.db"` — copia consistente compatible con WAL (nunca copiar el archivo a pelo mientras corre).
  2. `robocopy data\fotos backups\fotos /MIR`
  - Retener los últimos 7 días. `backups/` puede vivir en un disco externo.
- **Integridad:** al arrancar, `PRAGMA quick_check`; si falla, el core escribe un `CRITICAL` en el log y **sigue arrancando**. No hay restauración automática ni evento `corrupcion_bd`: el operador debe restaurar el último backup bueno. Está anotado como A-10/F-16 en el triage.
- **Mantenimiento SQLite:** `VACUUM` manual mensual (BD pequeña, <1 min). Monitorear el tamaño de `cuadra.db-wal` en el panel Salud (si crece descontrolado, falta un checkpoint).
- **Límites de tamaño:** imágenes de catálogo comprimidas a máx. 1280 px / ~500 KB al subir. Audios de clientes limitados a 2 min.

## 8. Dashboard React Web

- **Stack:** React 19 + Vite + TypeScript, Tailwind v4 (CSS-first) + shadcn/ui. Fuente versionada en `dashboard/`; el build (`npm run build`, o `build_dashboard.ps1` desde la raíz) emite a `backend/cuadra/web_dashboard/` (ignorado por git).
- Cuadra sirve el build con `StaticFiles` + **fallback SPA** (rutas de cliente como `/catalogo` devuelven `index.html`); `/media/*` sirve las fotos de producto desde `DATA_DIR`.
- **¿Web y no Desktop?** El dashboard es web: acceso desde el móvil en la LAN sin instalar nada, y cero despliegue extra (los estáticos los sirve el FastAPI que ya corre). Se eligió React sobre Flutter por el bundle mínimo (~141 KB gzip) y el ecosistema shadcn/Tailwind.
- API REST bajo `/api/*` con header `X-PIN`.
- **Paneles (Fase 1):**

| Panel | Contenido | Escritura |
|---|---|---|
| General | mensajes hoy, conversaciones activas, clientes activos/conversión/riesgo, latencia media LLM/STT, cola | — |
| Conversaciones | historial en vivo, estados, duración, escalados abiertos, cierre y enlace al cliente | cerrar |
| Clientes | identidad, contactos enmascarados, esfuerzo/resultado, segmentos, señales, etiquetas, notas, bloqueo y merge manual | ✅ |
| Catálogo | CRUD TCPs → productos → imágenes (subida) | ✅ |
| Grupos | CRUD de grupos de difusión (canal, destino, zonas, identidad, topes, intervalos) y catálogos de categorías y zonas; asignar categorías y zonas por grupo, y categoría por producto | ✅ |
| Estrategia | Tope diario e intervalo por defecto; aplicar a grupos nuevos o a todos | ✅ |
| Difusiones | programadas, próximas (jitter visible), enviadas, fallidas, y **log de envíos por grupo** | programar/cancelar |
| Logs | auditoría por ventanas: publicaciones, conversaciones, cambios (CRUD) y sistema (cola, rate limits, LLM); búsqueda, rango y detalle | — |
| Salud | RAM/VRAM, uptime, estado del LLM (llama.cpp: corriendo/modelo), tamaño de BD | — |

- **Curaduría de grupos = 100% operador (nunca el bot):** el panel Grupos registra manualmente nombre, invite/chat id, zonas, identidad (`userbot` default), categorías permitidas, tope diario e intervalos. El scheduler solo publica en grupos activos cuya categoría coincida con la del producto; producto sin categoría → solo grupos sin restricción. No se modelan comunidades; solo grupos/canales. Ver `02_modelo_datos.md` §3 y `00_decisiones.md` §7.1–7.2.
- **Publicación manual hoy, autopublicación después:** el operador elige producto/plantilla/grupos; el scheduler solo decide cuándo. La selección futura producto × grupo × franja será determinista (reglas + scoring), nunca por LLM. El panel Estrategia configura los defaults; ver `00_decisiones.md` §7.2.
- Endpoints mínimos: `GET /api/health`, `GET /api/summary`; CRUD de catálogo `GET/POST/PATCH/DELETE /api/categories`, `/api/suppliers`, `/api/products` (+ `POST /api/products/{id}/images`, `PUT /api/products/{id}/main-image`, `DELETE /api/products/{id}/images/{image_id}`); LLM `GET /api/llm/status`, `GET /api/llm/models`, `POST /api/llm/start|stop|restart`; difusiones `GET/POST/PATCH/DELETE /api/broadcast-groups`, `GET/POST/PATCH /api/broadcasts`, `POST /api/broadcasts/{id}/send-now`, `POST /api/broadcasts/reevaluate`, `GET /api/broadcasts/{id}/posts`, estrategia `GET/PUT /api/settings/broadcast`; logs `GET /api/logs` (categoría, búsqueda y ventana); ventas `GET /api/finance/sales` (no `/api/sales`); conversaciones `GET /api/conversations`; clientes `GET /api/customers`, `GET /api/customers/{id}`, `GET/PUT /api/customers/settings`, `POST /api/customers/scan-signals` y acciones administrativas (etiquetas, notas, señales, bloqueo y merge). Las imágenes de producto se sirven en `GET /media/fotos/<producto>/<imagen>` (sin PIN, solo ese subárbol).

## 9. Riesgos conocidos

| Riesgo | Mitigación |
|---|---|
| Apagón a mitad de conversación | Cola y estados en SQLite; al arrancar se reanudan; el cliente ve silencio (aceptable) |
| Baneo de línea WA (Fase 2) | Política anti-ban (`00_decisiones.md` §5); número secundario rotable |
| VRAM insuficiente (app personal + LLM) | `-np 1`; cerrar apps pesadas (p. ej. LM Studio); fallback a `backend/tools/llamacpp-cpu/` de emergencia |
| El modelo suena robot | Plantillas + few-shots en `03_persona_prompts.md`; auditar en panel Conversaciones |
| SQLite contention (un solo escritor) | WAL + todo escritura desde cuadra-core; dashboard escribe solo vía API del core |
| Consumo de datos del hotspot | Whisper y LLM corren 100% locales (cero datos); los datos solo se consumen al descargar modelos (una vez) y en mensajería WA real (Fase 2); imágenes comprimidas ≤500 KB |
