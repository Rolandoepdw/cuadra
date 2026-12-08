---
tipo: modelo_datos
proyecto: Cuadra
estado: implementado (migraciones 001–030)
actualizado: 2026-12-08
tags: [sqlite, schema, ventas, comisiones]
---

# 02 — Modelo de Datos (SQLite)

> Principio rector: **el producto es una presentación abstracta del TCP**. No existe catálogo canónico; dos TCPs ofreciendo "lo mismo" son dos filas distintas que el agente puede comparar en tiempo de respuesta.
>
> **Idioma:** el esquema (tablas, columnas, valores) está **en inglés** — es el contrato de código. La documentación (este archivo) permanece en español. Fuente ejecutable: `backend/migrations/001_init.sql`.

## 1. Entidades y relaciones (visión)

```
suppliers 1───N products 1───N product_images
categories 1───N products
suppliers 1───N sales N───1 customers
customers 1───N customer_channels
customers 1───N conversations 1───N messages
conversations 1───N escalations
conversations 1───N sales            (la venta nace de una conversación)
broadcast_groups N───N categories    (group_categories)
broadcast_groups 1───N broadcast_posts   (log de lo publicado)
broadcasts 1───N broadcast_posts
broadcasts N───1 products (opcional)
jobs                                   (cola persistente, sin FK)
events                                 (auditoría, sin FK)
```

## 2. Esquema SQL (migración `001_init.sql`)

Verbatim en `backend/migrations/001_init.sql`. Resumen de referencia:

| Tabla | Rol | Estados / valores |
|---|---|---|
| `categories` | Taxonomía operativa (curaduría del operador) | `active` 0/1 |
| `suppliers` | Proveedores (TCP) | `active` 0/1; `telegram_id` es el `@usuario` (mutable) y `telegram_peer_id` el id numérico estable |
| `products` | Presentación de UN proveedor | `status`: `ACTIVE`, `OUT_OF_STOCK`, `PAUSED`, `REMOVED`; `currency`/`commission_currency`: `USD`, `CUP` |
| `product_images` | Galería por producto (ruta relativa bajo `data/fotos/product_{id}/`) | `is_main`, `sort_order` |
| `customers` | Cliente con identidad multi-canal | — |
| `customer_channels` | `(channel, identifier)` único por cliente | `channel`: `telegram`, `whatsapp` |
| `conversations` | Sesión de atención | `status`: `ACTIVE`, `WAITING_TCP`, `CLOSED`; `identity`: `bot`/`userbot` (cuenta por la que entró y se responde) |
| `messages` | Historial completo (contexto del LLM y auditoría) | `direction`: `INBOUND`/`OUTBOUND`; `author`: `customer`/`bot`/`tcp`/`operator`; `type`: `text`/`audio`/`image`/`document` |
| `escalations` | Bucle crítico de consulta al TCP | `status`: `PENDING`, `ANSWERED`, `RESOLVED`, `CANCELLED`, `TIMEOUT` |
| `sales` | Ventas y comisiones | `status`: `DRAFT`, `PENDING_APPROVAL`, `PENDING_DISPATCH`, `DISPATCHED`, `CONFIRMED`, `DELIVERED`, `SETTLED`, `CANCELLED`, `NEEDS_OPERATOR` (**no `PAID`**: se migró a `SETTLED`); `source`: `bot`/`operator`; `commission_type`: `FIXED`/`PERCENT`; `commission` es el total ganado y `commission_rate` la tarifa congelada (importe unitario o porcentaje) |
| `broadcast_groups` | Grupos de difusión (canal-agnósticos) | `status`: `ACTIVE`, `PAUSED` (desactivado), `BLOCKED` (lista negra); `sender`: `bot`/`userbot` (default `userbot`); topes `max_posts_per_day`, `min/max_interval_s` (segundos); `peer_id` cachea el id de Telethon ya resuelto |
| `group_categories` | Categorías permitidas por grupo (M:N) | — |
| `zones` | Catálogo de zonas de mensajería | `name` único, `active` |
| `group_zones` | Zonas asignadas por grupo (M:N) | — |
| `supplier_delivery_zones` | Zonas de entrega asignadas a cada TCP (M:N) | — |
| `broadcasts` | Campañas (plantilla con spintax) | `status`: `SCHEDULED`, `FAILED` (recurrentes: `SCHEDULED` se reprograma cada ciclo); `SENDING` existe en el CHECK pero **no se escribe**; `COMPLETED` quedó obsoleto; `enabled` es el toggle reversible de publicación por campaña |
| `broadcast_group_links` | Selección manual opcional de grupos | — |
| `broadcast_posts` | Log auditable de cada publicación (una fila por intento) | `status`: `QUEUED`/`SENT`/`FAILED`; `image_path`, `attempts`, `error`, `window_start` |
| `jobs` | Cola persistente (sobrevive apagones) | `status`: `PENDING`, `IN_PROGRESS`, `COMPLETED`, `FAILED`; `next_retry_at` es el próximo turno (espera local o backoff); `rate_limit_hits` cuenta **solo** `FloodWait`/`PeerFlood` reales |
| `sender_state` | Gobernador de ritmo por cuenta de envío | `sender` (`userbot`), `blocked_until` (cooldown real de Telegram), `last_action_at` (último envío, base del gap local), `reason` |
| `events` | Auditoría del sistema (fuente de la vista Logs) | `source`: `system`/`bot`/`dashboard`/`scheduler`/`llm`/`stt`; `category`: `publications`/`conversations`/`entities`/`system` |
| `settings` | Configuración mutable por clave | Defaults de difusión en `broadcast.default_*`; recurrencia en `broadcast.repeat_*`; pausa global en `broadcast.publishing` |
| `schema_migrations` | Runner de migraciones (creada por `db.py`) | — |

> **El esquema ejecutable manda:** la fuente de verdad son las migraciones de `backend/migrations/` aplicadas en orden (30 ficheros: `001` base, `002` settings, `003` sender/imágenes, `004` userbot/zona/estrategia, `005` identidad de conversación, `006` ciclos de difusión, `007` zonas, `008` zonas por TCP, `009` rate limits de Telegram, `010` categorías de eventos, `011` controles de publicación, `012` observabilidad/turnos, `013` memoria/retrieval, `014` ventas/finanzas, `015` mutaciones de catálogo, `016` peer TCP, `017` follow-up, `018` pases por defecto, `019` trazas, `020` outcomes, `021` panel de clientes, `022` retención, `023` zonas por producto, `024` multi-categoría, `025` userbot único, `026` proveedores LLM, `027` estado v2, `028` enlaces de deals v2, `029` prioridad de modelos v2, `030` correcciones de auditoría 2026-12-08). Este documento es el resumen de referencia; si divergen, se corrige el documento.

### 2.1 Tablas del runtime v2 (migraciones 027–030)

| Tabla | Rol |
|---|---|
| `conversation_events` | Ledger append-only por conversación; única fuente de verdad del estado v2. |
| `conversation_state` | Proyección reconstruible; `last_event_id` detecta una proyección obsoleta. |
| `deals` | Foco comercial por cliente/producto; sobrevive a la conversación. |
| `outbox` | Entrega idempotente al canal; `rate_limit_hits` separa pacing local de castigos reales. |
| `llm_attempts` | Intentos del gateway por modelo (ok/error/latencia/coste). |
| `turn_decisions`, `llm_usage`, `alerts`, `channel_threads`, `feature_flags`, `customer_ci`, `customer_merge_candidates` | Soporte de decisiones, coste, alertas, hilos de canal, flags e identidad. |

Las tablas financieras (`sales`, `commission_ledger`, `escalations`) siguen siendo la autoridad del dinero y de la operación; el ledger v2 solo proyecta estado conversacional.

## 3. Notas de implementación

- **WAL + un solo escritor:** todo `INSERT/UPDATE` sale de cuadra-core. El dashboard escribe únicamente vía la API REST del core (nunca abre la BD directamente).
- **`products.specifications_json`:** extensiones JSON1 de SQLite disponibles por defecto. Ejemplo:
  `{"car_cable": "Sí, incluido", "warranty": "6 meses", "beach_delivery": "24h"}` — se enriquece con cada respuesta del TCP y se inyecta en el contexto del LLM para no volver a preguntar.
- **Fotografía histórica en `sales.context_json`:** al crear la venta se congela precio, moneda, comisión y zona del TCP del momento — una auditoría no puede depender de datos editables del catálogo. **B-02 resuelto (2026-12-08):** `sales.commission_rate` conserva la tarifa original y el cambio de cantidad recalcula desde ella, nunca desde el total.
- **Moneda explícita en todo:** ni precios ni comisiones sin `currency`/`commission_currency`. **`commission_currency` es intencional:** lo habitual es cobrar la comisión en USD aunque el precio esté en CUP. Conversiones (si algún día se necesitan) se hacen al registrar la venta, no al consultar.
- **Identidad de cliente:** la llave natural es `(channel, identifier)`. El mismo cliente en Telegram y WhatsApp futuro son dos filas de `customer_channels` apuntando al mismo `customers.id` (el merge es manual/operativo). En Telegram, `identifier` es siempre el **id numérico**, nunca el `@usuario` (que puede cambiar de dueño).
- **Rutas de imágenes:** relativas bajo `data/` (p. ej. `fotos/product_12/img_001.jpg`), nunca rutas absolutas — la BD es portable entre máquinas. Las imágenes se comprimen al subir (máx. 1280 px, ~500 KB) y se sirven solo bajo `/media/fotos/...`.
- **Borrado lógico preferido:** `suppliers.active = 0` y `products.status = 'REMOVED'` en lugar de `DELETE` físico (las ventas y el historial referencian estas filas). `DELETE` físico reservado para datos sin referencias (imágenes sueltas, categorías sin usar).
- **Regla de seguridad de categorías (anti-baneo):** el scheduler solo publica un producto en grupos `ACTIVE` cuyas categorías (`group_categories`) incluyan su `category_id`. **Producto con `category_id = NULL` solo va a grupos sin categorías asignadas** (grupos libres). La selección manual (`broadcast_group_links`) tiene prioridad sobre el auto-match, pero la regla de NULL se aplica igual. **Pendiente B-03:** el atajo manual aún no aplica esa regla; el auto-match sí.
- **Userbot (Telethon):** es el **único canal de Telegram**. `sender = 'userbot'` (default) publica en grupos y atiende los 1:1 que entran por esa cuenta; la respuesta sale por la misma cuenta. El Bot API se retiró (ver `00_decisiones.md` §17); no hay identidad `bot`. Si el userbot cae o no puede responder, el operador interviene y sus mensajes se registran como `author='operator'`.
- **Solo grupos/canales:** las comunidades no son destinos publicables ni se modelan. `kind` no se implementó; `channel` sigue siendo el transporte (`telegram`/`whatsapp`).
- **Zonas:** `zones` es un catálogo (como `categories`) con CRUD desde el dashboard (Catálogo → Zonas) y relación M:N con los grupos (`group_zones`). El producto hereda `suppliers.delivery_zone` (texto libre del TCP) al renderizar el token `{zona}`; el cruce de cobertura fino y el scoring multi-zona quedan para Fase 2.
- **ID de producto:** las difusiones agregan `ID: <products.id>` si la plantilla no contiene `{id}`. El pipeline resuelve IDs explícitos antes de nombre/imagen/NLU.
- **Estrategia configurable:** `settings` guarda `broadcast.default_max_posts_per_day`, `broadcast.default_min_interval_s`, `broadcast.default_max_interval_s`, `broadcast.repeat_passes`, `broadcast.repeat_window_days` y `broadcast.publishing`. El panel Estrategia edita los topes y la recurrencia, y puede aplicar los topes por grupo a todos los grupos; `broadcast.publishing` es el play/pause global de publicaciones. `repeat_passes` = veces que cada campaña se publica en cada grupo dentro del ciclo; `repeat_window_days` = duración del ciclo (al cerrarse, se reinicia el conteo).
- **Rate limits sin bloquear la cola:** `FloodWait`/`PeerFlood` y `SlowModeWait` (Telethon) se convierten en fallo transitorio para que el worker aplique backoff; nunca se duerme dentro del handler (la cola es única y atendería tarde a los clientes). Los chequeos previos de cooldown se aparcan sin consumir `rate_limit_hits`.
- **Gap local vs. castigo real:** la separación humana entre envíos (`USERBOT_MIN_SEND_GAP_S`) también aparca el job con `next_retry_at`, pero **no** incrementa `rate_limit_hits`, `attempts` ni emite `job_rate_limited`: es ritmo propio, no una sanción. `sender_state.last_action_at` es la fuente de verdad y `GET /api/health.pacing` la expone. El scheduler no crea un post si el emisor está ocupado o ya hay un broadcast en vuelo (MVP: uno a la vez).
- **Vista segura al LLM:** el JSON de producto que se inyecta en el contexto (`catalog.llm_product_json`) **excluye campos internos** (`commission`, `commission_currency`): lo que entra al prompt puede repetirse al cliente. Ver `01_arquitectura.md` §6.1.
- **Vista Logs (`events.category`):** `events.log()` calcula la categoría en un solo lugar y la persiste (migración `010` con backfill). Las cuatro ventanas son `publications` (programación/envío de campañas), `conversations` (bot, LLM, STT y flujo TCP), `entities` (cambios CRUD de catálogo, grupos, campañas y estrategia; etiqueta «Cambios») y `system` (cola, rate limits, arranque y gestión del LLM). `GET /api/logs` filtra por categoría, búsqueda y ventana (`1h`/`24h`/`7d`/`all`), y devuelve `label`, `summary`, `severity` y `details` ya humanizados en español para que el dashboard solo renderice.
- **Límites y recurrencia:** el scheduler consulta `broadcast_posts` por grupo; respeta `max_posts_per_day` (tope de seguridad del día, America/Havana) y el jitter `[min_interval_s, max_interval_s]` en segundos. Cada campaña se republica `repeat_passes` veces por grupo dentro de un ciclo de `repeat_window_days` días (ventana anclada a America/Havana); al completar el ciclo la campaña queda `SCHEDULED` hasta el inicio del siguiente. `status = 'BLOCKED'` es la lista negra explícita.
- **Los grupos no se eliminan:** igual que los TCP (`suppliers.active`), el botón de basura y el check «Activo» del formulario alternan entre `ACTIVE` y `PAUSED`; nunca borran enlaces, posts ni historial. `BLOCKED` se conserva como lista negra y solo se abandona al marcar «Activo».
- **Controles de publicación:** la pausa global (`settings['broadcast.publishing']`) detiene el scheduler y retira los posts `QUEUED`; al reanudar cada campaña sigue desde su propio `next_send_at`. El toggle `broadcasts.enabled` decide si una campaña participa, sin borrar historial. Ambos son reversibles. «Enviar ahora» ignora la pausa global (acción consciente) pero respeta el toggle; «Reevaluar» reanuda y reevalúa. Eliminar borra campaña, enlaces y posts; no existe estado terminal `CANCELLED`.

## 4. Caminos de evolución (documentados, NO implementados — ordenados por fase)

| Fase | Necesidad futura | Cambio |
|---|---|---|
| 2 | Multi-instancia de canal (varios números WA) | Columna `channel_instance` en `conversations` |
| 3+ | Liquidación de comisiones por período | Tabla `commission_settlements(supplier_id, period, total_amount, paid)` |
| 3+ | Operadores del dashboard | Tabla `users` + login real (hoy: PIN compartido) |
| 3+ | Preferencias avanzadas de cliente | Ampliar `customers.preferences_json` (criterios de ranking: precio, zona, disponibilidad) |
| 3+ | Historial de precios del producto | Tabla `price_history(product_id, price, currency, created_at)` |
| 3+ | Reglas avanzadas de publicación por grupo | Columnas en `broadcast_groups`: `max_price`, `window_start/end`, `allowed_days` |
| 3+ | Difusión multi-producto (catálogo semanal) | Tabla `broadcast_products(broadcast_id, product_id)` |
| Si se necesita | Deduplicar "el mismo producto" en TCPs | Agregar `base_products` + `offers(base_product_id, supplier_id, …)`; los productos existentes pasan a ser ofertas |
