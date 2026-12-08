# Evidencia — comandos y resultados

Todo se ejecutó el 2026-12-08 contra bases temporales. No se abrió
`backend/data/cuadra.db`, no se envió nada a Telegram y no se llamó al modelo
real.

## 1. Suite del backend

```powershell
cd backend
.venv\Scripts\python.exe -m unittest discover -s tests
```

```text
Ran 811 tests in 180.379s
OK
```

Segunda corrida:

```text
Ran 811 tests in 74.274s
OK
```

## 2. Tipos del dashboard

```powershell
cd dashboard
npx tsc --noEmit
```

```text
TSC_EXIT=0
```

## 3. Build del dashboard

```powershell
cd dashboard
npm run build
```

Salida resumida:

```text
vite v6.4.4 building for production...
✓ 2329 modules transformed.
../backend/cuadra/web_dashboard/index.html                 0.51 kB
../backend/cuadra/web_dashboard/assets/index-*.css        31.24 kB │ gzip:  6.38 kB
../backend/cuadra/web_dashboard/assets/index-*.js        994.92 kB │ gzip: 286.89 kB
(!) Some chunks are larger than 500 kB after minification.
✓ built in 4.85s
BUILD_EXIT=0
```

## 4. Compilación de Python

```powershell
cd backend
.venv\Scripts\python.exe -m compileall -q cuadra
```

```text
COMPILE_EXIT=0
```

## 5. Escaneo de secretos

Se recorrieron los 346 archivos de `git ls-files` buscando:

- `\d{8,10}:[A-Za-z0-9_-]{30,}` (token de Telegram);
- `sk-[A-Za-z0-9]{20,}` (OpenAI);
- `AIza[0-9A-Za-z_-]{30,}` (Google);
- bloques PEM de clave privada;
- `API_HASH` hexadecimal.

Resultado:

```text
NO_SECRET_PATTERNS
tracked files 346
```

Solo hay placeholders de ejemplo en `backend/.env.example` y en
`cuadra_doc/08_telegram_userbot.md`. El `.env` real no está versionado.

## 6. Reproducciones

- [`repro_dom_01.txt`](repro_dom_01.txt) — comisión al editar cantidad.
- [`repro_dom_02.txt`](repro_dom_02.txt) — stock negativo/bajo reserva.
- [`repro_ag2_02.txt`](repro_ag2_02.txt) — `RateLimited` en outbox v2.

Los scripts de reproducción se ejecutaron desde `backend/` con el intérprete del
venv y se eliminaron después; las salidas se conservan aquí. No contienen datos
reales ni credenciales.

## 7. Comandos de inventario

```powershell
git rev-parse HEAD
git status --porcelain
git branch --show-current
git ls-files
```

Resultado relevante:

```text
7b49d80504965837e556472b07bdff36f8f070fe
v2
(working tree limpio)
346 archivos versionados
```

## 8. Lo que no se ejecutó

- Envío real a Telegram.
- Llamada al modelo real.
- Prueba de carga/soak.
- Pentest de red.
- Playwright/E2E de navegador.
- Restore de backup (no existe backup automatizado).
