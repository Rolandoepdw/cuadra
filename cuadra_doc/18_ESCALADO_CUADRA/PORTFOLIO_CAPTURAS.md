---
tipo: guia_operacion
proyecto: Cuadra
modulo: portafolio
estado: listo para usar
revisado: 2026-11-30
tags: [portafolio, capturas, seed, perfil-local, demo]
---

# Portafolio y capturas

> Perfil aislado para demo y capturas. No usa la base real y no debe quedarse
> atendiendo clientes reales. El seed es sintético; la sesión de Telegram sí es
> la del operador.

## 1. Qué crea

`backend/scripts/seed_portfolio.py` crea `backend/data/portfolio.db` con datos
para todas las vistas:

- 3 proveedores, 7 categorías, 8 zonas y 27 productos con imágenes.
- 24 clientes sintéticos, con canales, etiquetas, señales, CI y un caso de
  fusión.
- 24 conversaciones, 113 mensajes, turnos y contexto; incluye abiertas,
  esperando TCP y cerradas.
- 11 ventas en todos los estados de Finanzas y su libro de comisiones.
- 8 escalaciones en todos los estados.
- 5 grupos de Telegram y 5 campañas con publicaciones y errores.
- Eventos, trazas, llamadas LLM, jobs y settings para Logs, Trazas, Métricas y
  Estrategia.

El seed no escribe `cuadra.db` salvo que se pase `--force` y el destino se llame
exactamente `cuadra.db`. Por defecto escribe `portfolio.db`.

## 2. Regenerar la base

Desde `backend/`:

```powershell
.\.venv\Scripts\python.exe scripts\seed_portfolio.py --reset
```

Si el core está corriendo, se puede parar solo el core y dejar el motor local:

```powershell
.\stop_cuadra.ps1 -CoreOnly
```

Luego se vuelve a arrancar con el perfil de portafolio.

## 3. Arrancar con perfil local

Desde la raíz:

```powershell
.\start_cuadra.ps1 -Background -Portfolio -LocalLlm
```

Qué hace:

- `-Portfolio` define `CUADRA_DB_PATH` a `backend/data/portfolio.db`.
- `-LocalLlm` fuerza el perfil local solo para ese proceso:
  - `CUADRA_LLM_MODE=local`
  - `CUADRA_LLM_MANAGE=1`
  - `CUADRA_LLM_AUTOSTART=1`
  - `CUADRA_LLM_LOCAL_MODEL=NVIDIA-Nemotron-3-Nano-4B-Q4_K_M.gguf`
- Ya **no** sobreescribe `CUADRA_LLM_BASE_URL`, `CUADRA_LLM_MODEL` ni la API
  key remota: esos valores quedan disponibles para el botón **Remoto**.
- No cambia el `.env` ni la base real.
- Las variables de este arranque se restauran al terminar: un
  `start_cuadra.ps1` posterior en la misma consola no hereda `-Portfolio` ni
  `-LocalLlm`.

Abrir `http://127.0.0.1:8321` con el PIN del `.env`.

## 4. Capturas

Las capturas las toma el operador. No se versionan imágenes de demo en el
repositorio; esta guía deja el entorno listo para hacerlas.

Para las capturas, revisa especialmente:

- **General**: resumen con datos del seed.
- **Conversaciones**: abiertas, esperando TCP y cerradas.
- **Clientes**: etiquetas, CI, ventas y señales.
- **Catálogo**: productos, stock y fichas.
- **Finanzas**: estados de venta y comisiones.
- **Auditoría**: mutaciones aplicadas, pendientes y revertidas.
- **Salud**: modelo activo, proveedor, motor local o remoto, modelos y VRAM.

Si publicas una captura de Salud, redacta el `@usuario` real del userbot.

## 5. Proveedores y modelo activo

El panel usa el patrón estándar de proveedores/modelos:

- **Salud → Motor LLM → Modelo activo**: un selector agrupado por proveedor, con
  buscador y divisores. Solo aparecen los modelos visibles y disponibles.
- **Salud → Motor LLM → Proveedores**: alta/edición/borrado de proveedores,
  `Cargar modelos` y toggles de visibilidad por modelo.
- Cada proveedor tiene alias, tipo (`OpenAI compatible` u `Ollama`), base URL,
  API key, estado habilitado y catálogo.
- `llama.cpp` aparece como un proveedor más (`Local (llama.cpp)`); sus modelos son
  los GGUF de `backend/models/` y se sincronizan con `Sincronizar GGUF`.
- Solo hay **un modelo activo global** en v1. La elección se guarda en
  `settings.llm.active_model_id` y sobrevive reinicios.

Reglas:

- Elegir un modelo local arranca `llama.cpp` en segundo plano.
- Elegir un modelo remoto prueba el endpoint, detiene el motor local para liberar
  VRAM y activa el proveedor. Si la prueba falla, **no cambia** el modelo activo.
- El modelo activo no se puede ocultar ni borrar; primero elige otro.
- Un proveedor con el modelo activo no se puede deshabilitar ni eliminar.
- La API key se guarda en SQLite local y **nunca se devuelve** al navegador; la
  API solo informa `api_key_set`.
- Endpoints:
  - `GET/POST /api/llm/providers`
  - `PUT/DELETE /api/llm/providers/{id}`
  - `POST /api/llm/providers/{id}/models`
  - `PATCH /api/llm/models/{id}`
  - `GET/PUT /api/llm/active`
- `POST /api/llm/mode` y `/api/llm/remote` siguen existiendo por compatibilidad,
  pero la vista usa el catálogo de proveedores/modelos.

`-LocalLlm` sigue forzando el modo local para una corrida y selecciona el modelo
local actual. Si el proveedor remoto devuelve `401`, el panel mantiene el modelo
local y muestra el error; puedes editar la API key o el proveedor en el mismo
panel, sin tocar `.env`.

## 6. Verificación rápida

```powershell
$pin = @{ "X-PIN" = "0000" }
(Invoke-WebRequest "http://127.0.0.1:8321/api/health" -Headers $pin).Content |
  ConvertFrom-Json |
  Select-Object @{n="llm";e={$_.llm.status}}, @{n="model";e={$_.llm.model}}, @{n="db";e={$_.database.integrity}}
```

Esperado con el perfil local: `llm=ok`, el GGUF de Nemotron y `db=ok`.

## 7. Seguridad

- El seed es sintético: no hay teléfonos, CI ni direcciones reales.
- No ejecutes el perfil de portafolio contra clientes reales. La sesión de
  Telethon es la misma cuenta; si un cliente real escribe mientras el perfil está
  activo, el bot responderá con la base de demo.
- Para una demo pública, usa una sesión de Telegram dedicada o detén el userbot.
- No publiques el `.env`, la sesión de Telethon ni capturas con el `@usuario`
  real sin redactar.
