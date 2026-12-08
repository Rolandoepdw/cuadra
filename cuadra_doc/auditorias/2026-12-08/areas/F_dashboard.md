# Área F — Dashboard

**Hallazgos:** `DSH-01`, `DSH-02`, `INF-01` (PIN).
**Código revisado:** `dashboard/src/lib/*`, `components/layout/*`,
`panels/*`, `types/api.ts`, `lib/api.ts`, `vite.config.ts`, build de producción.

## 1. Lo que está bien

- **Login real:** `LoginGate` valida el PIN contra `/api/health`; no es una
  puerta local (`lib/auth.tsx`, `lib/api.ts`).
- **401 cierra la sesión:** evento `cuadra:unauthorized` y limpieza del PIN.
- **Sin HTML silencioso:** `api.ts` detecta una respuesta no JSON y muestra un
  error explícito, evitando el clásico «Unexpected token '<'».
- **Estados de error:** catálogo, finanzas, conversaciones y clientes tienen
  `QueryError`/`ActionError` en los paneles principales.
- **Editor de producto coherente:** el TCP no se puede cambiar en una edición;
  el backend lo congela y la UI lo explica (`products_tab.tsx:244-263`).
- **Engine visible:** toggle global en Salud y override en el detalle de
  conversación.
- **Build reproducible:** 2.329 módulos, `tsc` y Vite pasan.

## 2. Hallazgos

### DSH-01 — Bundle único de ~995 kB

- El build emite un JS de 994.92 kB (286.89 kB gzip) y Vite advierte por el
  límite de 500 kB.
- No hay `manualChunks`, imports dinámicos ni `React.lazy`.
- **Impacto:** primera carga lenta en móvil/LAN; crecerá con el panel de
  operación v2.
- **Recomendación:** separar vendors y cargar paneles por ruta; fijar un
  presupuesto de bundle en CI.

### DSH-02 — Reintentos de query indiscriminados

- `lib/query.ts` reintenta dos veces cualquier error que no sea 401.
- Incluye 400, 404, 409 y 422, que no se arreglan reintentando.
- **Impacto:** errores de validación tardan en mostrarse y generan carga
  innecesaria.
- **Recomendación:** reintentar solo red, 5xx, 408/429.

## 3. Contrato con la API

| Aspecto | Observación |
|---|---|
| Autenticación | Header `X-PIN` en cada request |
| Persistencia del PIN | `localStorage` (ver `INF-01`) |
| Tipos | `types/api.ts` cubre catálogo, finanzas, conversaciones, clientes, LLM |
| Errores | `ApiError` con `status` y detalle del backend |
| Paginación | La mayoría de listados usa `limit/offset` |
| Outbox v2 | Sin API ni panel (ver `AG2-07`) |
| Alertas v2 | Sin API ni panel |
| Coste/uso | Sin API ni panel |

## 4. Paneles revisados

| Panel | Estado | Observación |
|---|---|---|
| General | Funcional | Consume `/api/summary` |
| Conversaciones | Funcional | Detalle, mensajes, engine override, cierre |
| Clientes | Funcional | KPIs, señales, merge, bloqueo, PII con reveal |
| Catálogo | Funcional | Categorías, zonas, TCP, productos, imágenes |
| Finanzas | Funcional | Ventas, ledger, followups, acciones |
| Difusiones | Funcional | Grupos, campañas, estrategia, publicación |
| Logs | Funcional | Categorías, ventanas y detalle humanizado |
| Métricas | Funcional | Resumen y timeline |
| Trazas | Funcional | Lista y detalle |
| Salud | Funcional | LLM, proveedores, engine, pacing |
| Operación v2 | **No existe** | Outbox, alertas y coste no están expuestos |

## 5. Verificación

- `npx tsc --noEmit`: exit 0.
- `npm run build`: exit 0, advertencia de chunk.
- No se ejecutaron pruebas E2E de navegador.
- No se probó en móvil real.

## 6. Recomendaciones de cierre

1. Añadir code splitting (`DSH-01`).
2. Corregir la política de reintentos (`DSH-02`).
3. Mover el PIN a `sessionStorage`/cookie y añadir throttling (`INF-01`).
4. Crear el panel de Operación v2 antes de confiar en el motor nuevo
   (`AG2-07`).
5. Añadir una prueba E2E mínima de login, conversaciones y finanzas.
