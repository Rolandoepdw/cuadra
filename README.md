<p align="center">
  <img src="docs/cover.jpg" alt="Cuadra — Agente de ventas con IA local" width="100%">
</p>

<h1 align="center">Cuadra</h1>

<p align="center">
  <strong>El agente que atiende, cotiza y despacha por Telegram.</strong><br>
  Solo, offline y con datos reales del catálogo.
</p>

<p align="center">
  <img alt="L3.7" src="https://img.shields.io/badge/L3.7-endurecimiento-10E0A0?style=for-the-badge&labelColor=101828">
  <img alt="735 tests" src="https://img.shields.io/badge/tests-811-10E0A0?style=for-the-badge&labelColor=101828">
  <img alt="offline" src="https://img.shields.io/badge/offline-100%25-10E0A0?style=for-the-badge&labelColor=101828">
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.13-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black">
  <img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white">
  <img alt="Vite" src="https://img.shields.io/badge/Vite-646CFF?style=flat-square&logo=vite&logoColor=white">
</p>

> [!NOTE]
> **Cuadra** es un agente de ventas para Telegram pensado para operar en un solo
> equipo Windows, sin nube y sin costo por token. El agente conversa, consulta el
> catálogo, cotiza, reserva y despacha el pedido al proveedor (TCP). El operador
> cierra el pago y cobra la comisión.

---

## ¿Qué es Cuadra?

Un puente entre un cliente que pregunta por WhatsApp/Telegram y un proveedor que
tiene el producto. El agente hace el trabajo repetitivo —responder, buscar,
cotizar, tomar datos y coordinar— y deja al humano la decisión comercial.

| Hace | No hace |
|---|---|
| Atiende y responde en segundos, 24/7 | No inventa precio, stock, zona ni fecha |
| Lista hasta 10 coincidencias reales del catálogo | No rellena una tabla con productos de otra categoría |
| Resuelve «esos», «el segundo» y «el de antes» | No adivina una referencia ambigua: pregunta |
| Cotiza, reserva y toma los datos de entrega | No cobra ni cierra el pago |
| Despacha la orden al TCP y correlaciona su respuesta | No escribe en el catálogo sin pasar por la máquina de estados |
| Redacta con un LLM local | No deja que el LLM decida precios ni stock |

## Arquitectura

```mermaid
flowchart LR
    C([Cliente<br/>Telegram])
    T([TCP / proveedor])

    subgraph Nucleo["cuadra-core - Python"]
        USER[Userbot<br/>Telethon]
        ORQ[Orquestador<br/>del turno]
        POL[Politica<br/>determinista]
        GRD[Grounding]
        COL[(Cola de<br/>trabajos)]
    end

    subgraph Datos["Datos locales"]
        DB[(SQLite<br/>catalogo y ventas)]
        IDX[(FTS5 +<br/>embeddings)]
    end

    LLM[LLM local<br/>llama.cpp]
    PANEL[Dashboard<br/>React]

    C <--> USER
    T <--> USER
    USER --> ORQ
    ORQ --> POL
    ORQ --> GRD
    POL <--> DB
    ORQ <--> IDX
    ORQ <--> COL
    POL <--> LLM
    DB <--> PANEL
```

La regla de oro: **el LLM interpreta y redacta; el código decide y ejecuta**. Los
invariantes viven en la máquina de estados y en funciones deterministas. Si una
respuesta afirma un precio, un stock o una zona, esa afirmación tiene una lectura
del turno que la respalda.

## El turno, paso a paso

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant O as Orquestador
    participant P as Politica
    participant D as Catalogo (SQL)
    participant L as LLM local

    C->>O: «¿Qué accesorios tienes?»
    O->>P: intención + contexto
    P->>D: search_catalog(query)
    D-->>P: productos reales + stock
    alt hay coincidencias
        P-->>C: tabla real (máx. 10, sin relleno)
    else no hay
        P->>L: redactar con evidencia vacía
        L-->>C: «No encontré X en el catálogo»
    end
    Note over P,D: El LLM nunca decide precio, stock ni zona.
```

## Cómo decide una respuesta

```mermaid
flowchart TD
    M([Mensaje]) --> S{¿Saludo o charla?}
    S -->|sí| R1[Respuesta breve]
    S -->|no| REF{¿Referencia?<br/>«esos», «el segundo»}
    REF -->|sí| R2[Resolver contra last_listing]
    REF -->|no| CAT{¿Pide catálogo?}
    CAT -->|sí| R3[Tabla real - máx. 10 - sin relleno]
    CAT -->|no| VEN{¿Venta en curso?}
    VEN -->|sí| R4[Máquina de estados de venta]
    VEN -->|no| LLM[Compositor + grounding]
```

## Paleta de marca

Los colores salen del logo: verde menta sobre azul noche.

| Color | Hex | Uso |
|---|---|---|
| <img src="https://img.shields.io/badge/-10E0A0-10E0A0?style=flat-square" height="16" alt="#10E0A0"> | `#10E0A0` | Verde Cuadra: acentos, estado y llamadas a la acción |
| <img src="https://img.shields.io/badge/-101828-101828?style=flat-square" height="16" alt="#101828"> | `#101828` | Azul noche: fondos y contraste |
| <img src="https://img.shields.io/badge/-081020-081020?style=flat-square" height="16" alt="#081020"> | `#081020` | Fondo profundo |
| <img src="https://img.shields.io/badge/-F8F8F8-F8F8F8?style=flat-square" height="16" alt="#F8F8F8"> | `#F8F8F8` | Texto y superficies claras |

## Stack

| Capa | Tecnología |
|---|---|
| Canal | `Telethon` (userbot) + operador humano |
| Núcleo | Python 3.13, FastAPI, APScheduler |
| Datos | SQLite, FTS5 y embeddings opcionales con FastEmbed |
| Agente | Orquestador propio, política determinista y LLM local (llama.cpp / GGUF) |
| Panel | React 19, TypeScript, Vite 6 y Tailwind 4 |
| Pruebas | `unittest` (830) y `tsc` |

## Estructura del repositorio

```text
cuadra/
├── backend/
│   ├── cuadra/
│   │   ├── ai/            # orquestador, política, tools, grounding
│   │   ├── domain/        # catálogo, ventas, clientes, finanzas
│   │   ├── api/           # FastAPI + panel
│   │   └── channels/      # userbot Telethon + operador
│   ├── migrations/        # SQL aditivo (030 = correcciones de auditoría)
│   ├── tests/             # 830 tests
│   └── scripts/           # seeds, replay y laboratorio
├── dashboard/             # React + Vite
├── cuadra_doc/            # visión, planes, runbook y bitácoras
├── start_cuadra.ps1
├── stop_cuadra.ps1
└── check_all.ps1
```

## Puesta en marcha

**Requisitos:** Windows 10/11, Python 3.13, Node.js 20+ y, opcionalmente,
`llama.cpp` con un modelo GGUF. Sin modelo, el agente sigue respondiendo por la ruta
determinista y FTS5.

```powershell
# 1. Backend
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env        # edita token, PIN y LLM

# 2. Arranque
cd ..
.\start_cuadra.ps1            # primer plano (Ctrl+C para parar)
.\start_cuadra.ps1 -Background
```

El núcleo sirve el panel en `http://127.0.0.1:8321` y por defecto escucha **solo
en loopback**. Para abrirlo desde el móvil en la misma red usa
`.\start_cuadra.ps1 -Lan`; el script rechaza exponerlo si `CUADRA_PIN` sigue en
`0000`, así que cámbialo en `backend/.env` primero. También puedes fijar el bind
explícitamente con `-BindHost`. Para parar: `.\stop_cuadra.ps1`.

Datos de demostración:

```powershell
cd backend
.venv\Scripts\python.exe scripts\seed_demo_data.py
```

El seed demo **no funciona en un clon limpio**: necesita
`backend/data/seed_real.json` con los `telegram_id` de los TCP y los `target`
de los grupos. `backend/data/` está ignorado por git. El esquema y un ejemplo
están en [`cuadra_doc/09_seed_demo_data.md`](cuadra_doc/09_seed_demo_data.md).
Para una base de evaluación reproducible y sin datos reales, usa
`scripts\seed_l3_eval.py` (ver `cuadra_doc/agent_feature_doc/16_GUIA_EVALUACION_L3.md`).


Para el mundo v2 realista (TCP `@rolandopl`, 8 municipios, 5 categorías y 25
productos detallados):

```powershell
cd backend
.venv\Scripts\python.exe scripts\seed_v2.py --dry-run
.venv\Scripts\python.exe scripts\seed_v2.py --reset
.venv\Scripts\python.exe scripts\seed_v2.py --reset-conversations
```

El catálogo vive en `backend/seeds/v2_catalog.json` (versionado). Los
identificadores de Telegram van en `backend/data/seed_v2.json` (ignorado por
git); el ejemplo está en `backend/seeds/seed_v2.secrets.example.json`.
`--reset` conserva `llm_providers`, `llm_models`, `settings` y
`schema_migrations`, y crea un backup en `backend/data/archive/` antes de
limpiar. `--reset-conversations` limpia la operación diaria y vuelve a sembrar
el catálogo si falta; es el reset recomendado entre sesiones de prueba.

## Variables de entorno

| Variable | Default | Para qué |
|---|---|---|
| `CUADRA_PIN` | `0000` | PIN del panel; `-Lan` exige un valor distinto de `0000` |
| `CUADRA_TELETHON_API_ID` | — | Userbot (opcional) |
| `CUADRA_TELETHON_API_HASH` | — | Userbot (opcional) |
| `CUADRA_LLM_MODE` | `local` en `.env.example` | Perfil inicial `local` o `remote`; el panel guarda el último elegido |
| `CUADRA_LLM_BASE_URL` | `http://127.0.0.1:8080/v1` | Endpoint del perfil **remoto** (no el local) |
| `CUADRA_LLM_MODEL` | — | Modelo del perfil **remoto** |
| `CUADRA_LLM_LOCAL_BASE_URL` | `http://127.0.0.1:8080/v1` | Endpoint del perfil local |
| `CUADRA_LLM_LOCAL_MODEL` | — | GGUF del perfil local; si falta, se usa el primero de `backend/models/` |
| `CUADRA_LLM_MANAGE` | `1` | Permite iniciar/parar el llama.cpp local desde el panel |
| `CUADRA_LLM_AUTOSTART` | `1` | Arranca el local al inicio si el perfil activo es `local` |
| `CUADRA_LLM_CTX` | `16384` | Ventana dura del modelo local (consume VRAM) |
| `CUADRA_LLM_MAX_PROMPT_TOKENS` | `12000` | Presupuesto blando del prompt dentro de la ventana |
| `CUADRA_HISTORY_WINDOW` | `50` | Mensajes de historial que entran como máximo |
| `CUADRA_PORT` | `8321` | Puerto del core y del panel |
| `CUADRA_AGENT_TURN_WATCHDOG_S` | `180` | Watchdog de cuelgue (`0` lo apaga) |
| `CUADRA_AGENT_GROUNDING_MODE` | `shadow` | `off`, `shadow` u `on` (hoy `on` no bloquea; ver plan L3) |
| `CUADRA_AGENT_TOOLS_MODE` | `off` | Planner de tools (`off`/`shadow`/`on`; el dominio también debe estar activo) |

El modelo activo se elige en **Salud → Motor LLM**. El selector agrupa los
modelos por proveedor y solo muestra los visibles. La elección se guarda en
`settings.llm.active_model_id` y sobrevive reinicios.

En **Salud → Proveedores** se administran los proveedores: alias, tipo
(OpenAI-compatible u Ollama), URL, API key, `Cargar modelos` y visibilidad por
modelo. `llama.cpp` aparece como un proveedor local más. Al elegir un modelo
remoto el core prueba el endpoint y detiene el motor local; si falla, mantiene el
modelo actual. Las keys se guardan en SQLite local y no se devuelven al
navegador.

## Pruebas

| Comando | Qué hace |
|---|---|
| `.\check_all.ps1` | Tests + tipos + build del panel |
| `.\check_all.ps1 -SkipBuild` | Tests + tipos (más rápido) |
| `cd backend; .venv\Scripts\python.exe -m unittest discover -s tests` | Solo backend |
| `cd dashboard; npx tsc --noEmit` | Solo tipos del panel |

## Estado del proyecto

| Fase | Estado |
|---|---|
| Fases 0–5: trazas, memoria, ventas, finanzas, TCP, hardening | ✅ |
| L3.0: orquestador, TurnFrame y contrato de tools | ✅ |
| L3.1: catálogo multi-categoría, ranking y referencias | ✅ |
| L3.2: ventas, ofertas, zonas y fechas | ✅ |
| L3.3: memoria y cliente | ✅ |
| L3.4: escalaciones y TCP | ✅ |
| L3.5: conocimiento y políticas | ⏸ diferido |
| L3.6: tool calling del modelo (`shadow` → `on`) | ✅ (medido en 6 casos; default off) |
| L3.7: endurecimiento y runbook | ✅ (código y guía; pendientes carga, replay y revisión) |
| L3.7.1: contexto de posventa, memoria y escalaciones | ✅ (commit `aea8198`) |
| P0 de auditoría: media, ledger, FloodWait, seed y deep links | ✅ (commit `e951158`; 636 tests) |
| v2: ledger, deals, runtime, venta, outbox y engine switch | ✅ experimental; rollback inmediato a v1 |
| Auditoría 2026-12-08: comisión, stock, fallback, FloodWait, pacing, proyección, escalación y cierre | ✅ funcional; PIN, retención y panel de operación quedan para hardening |

## Privacidad y secretos

- `backend/.env` está en `.gitignore` y nunca se versiona.
- No hay tokens, claves API ni credenciales en el repositorio.
- Los datos de demostración del repo usan identificadores ficticios. El seed demo completo necesita `backend/data/seed_real.json` (no versionado) para los `telegram_id` y `target` reales; esos valores no están en git.
- Las migraciones son aditivas; la base real se aplica al arrancar.

> [!IMPORTANT]
> Si publicas el repositorio, revisa también el historial de git: los commits
> antiguos pueden contener datos que ya se limpiaron en el árbol actual.

## Documentación

| Documento | Qué responde |
|---|---|
| [`cuadra_doc/01_arquitectura.md`](cuadra_doc/01_arquitectura.md) | Arquitectura general |
| [`cuadra_doc/02_modelo_datos.md`](cuadra_doc/02_modelo_datos.md) | Esquema de datos |
| [`cuadra_doc/agent_feature_doc/14_VISION_Y_CAPACIDADES_DEL_AGENTE.md`](cuadra_doc/agent_feature_doc/14_VISION_Y_CAPACIDADES_DEL_AGENTE.md) | Visión y decisiones del agente |
| [`cuadra_doc/agent_feature_doc/15_PLAN_FASE_L3.md`](cuadra_doc/agent_feature_doc/15_PLAN_FASE_L3.md) | Plan y estado de la fase L3 |
| [`cuadra_doc/agent_feature_doc/11_RUNBOOK_OPERACION.md`](cuadra_doc/agent_feature_doc/11_RUNBOOK_OPERACION.md) | Operación real |
| [`cuadra_doc/auditorias/2026-12-08/README.md`](cuadra_doc/auditorias/2026-12-08/README.md) | Auditoría vigente: hallazgos, verificación y backlog |
| [`cuadra_doc/auditorias/2026-12-08/08_ESTADO_CORRECCION.md`](cuadra_doc/auditorias/2026-12-08/08_ESTADO_CORRECCION.md) | Qué se corrigió y qué queda para el bloque de seguridad |

## Licencia

Este repositorio no incluye una licencia de código abierto. Todos los derechos
reservados hasta que el dueño añada una licencia.
