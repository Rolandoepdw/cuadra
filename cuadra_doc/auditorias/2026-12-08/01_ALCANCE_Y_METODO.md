# 01 — Alcance, método y criterio de severidad

## 1. Objetivo

Evaluar si el estado actual de Cuadra —no solo el código nuevo de `v2`— es
coherente con lo que el proyecto promete: un agente de ventas local que no
inventa precios, stock ni zonas, que protege la cuenta de Telegram y que deja
al operador controlar el dinero y las excepciones.

La revisión responde tres preguntas:

1. ¿Qué puede romperse hoy y con qué impacto?
2. ¿Qué parte de `v2` está realmente lista para producción y qué parte es un
   mínimo funcional?
3. ¿Qué documentación u operación induce a error después de los últimos
   cambios?

## 2. Objeto auditado

| Elemento | Valor |
|---|---|
| Repositorio | `C:\Rolando\AProjects\cuadra` |
| Rama | `v2` |
| HEAD | `7b49d80504965837e556472b07bdff36f8f070fe` |
| Fecha del HEAD | 2026-12-08 02:53:24 -0500 |
| Árbol de trabajo | Limpio al iniciar y al cerrar |
| Stack | Python 3.13, FastAPI, SQLite/FTS5, React 19, Vite 6, Telethon |
| Documentación canónica previa | `cuadra_doc/` y `cuadra_doc/18_ESCALADO_CUADRA/` |

## 3. Dentro del alcance

- `backend/cuadra/**`: configuración, base de datos, API, dominio, agente v1,
  runtime v2, canales, scheduler y cola.
- `backend/migrations/**`: 29 migraciones aplicadas por el runner.
- `backend/tests/**`: 811 pruebas y sus lagunas de cobertura.
- `backend/scripts/**`: seeds, evaluación, smoke y utilidades operativas.
- `dashboard/src/**`: contrato con la API, autenticación, estados de error y
  build de producción.
- `README.md`, `cuadra_doc/**` y `backend/.env*.example`: afirmaciones
  operativas que pueden contradecir al código.
- Scripts de arranque y parada en PowerShell.

## 4. Fuera del alcance

| Fuera | Motivo |
|---|---|
| Envíos reales a Telegram | Riesgo de tocar la cuenta del operador; se evaluó por código y pruebas |
| Llamadas al modelo real | La calidad del modelo no es el objeto de esta revisión; se evaluó el contrato de fallo |
| Datos de `backend/data/` | Contienen PII y sesión real; no se abrieron |
| Carga, soak y caos multi-proceso | Requieren un entorno y una ventana distintos |
| Pentest externo | No hubo acceso de red ni autorización para pruebas ofensivas |
| Evaluación E2E del navegador | Se usaron `tsc` y build; no Playwright |

## 5. Método

1. **Inventario:** se contaron archivos, líneas, rutas, migraciones, pruebas y
   documentación versionada.
2. **Lectura dirigida:** se siguieron los caminos de mayor impacto: dinero,
   stock, autenticación, entrega, fallo del modelo, estado v2 y cierre de
   conversación.
3. **Verificación dinámica:** suite completa, `tsc`, build de producción,
   `compileall` y un escaneo de patrones de secretos sobre archivos versionados.
4. **Reproducciones focalizadas:** tres scripts aislados para confirmar los
   hallazgos de comisión, stock y rate limit del outbox. No tocan la base real.
5. **Contraste documental:** cada afirmación operativa relevante se comparó con
   el código y con las migraciones aplicadas.
6. **Registro:** cada acción y decisión quedó en `07_BITACORA.md`.

## 6. Criterio de severidad

| Severidad | Criterio |
|---|---|
| **CRÍTICO** | Pérdida o corrupción de dinero, datos o seguridad con impacto directo y probable |
| **ALTO** | Pérdida de respuestas, riesgo de bloqueo de la cuenta, fuga de PII o brecha que impide producción |
| **MEDIO** | Incorrección con workaround, deuda de observabilidad/operación o riesgo de datos con probabilidad moderada |
| **BAJO** | Calidad, documentación, rendimiento o higiene sin impacto inmediato en el cliente |

La severidad mide **impacto × probabilidad en el uso previsto**, no la
dificultad de arreglo. Un hallazgo alto puede ser barato de corregir.

## 7. Reglas de evidencia

- Todo hallazgo cita `archivo:línea` o una salida reproducida.
- Las reproducciones viven en `evidencia/` y usan bases temporales.
- Los hallazgos estáticos se marcan como tales cuando no hubo ejecución.
- Las afirmaciones de documentación se citan con su archivo y línea.
- No se incluyen tokens, teléfonos reales, rutas de sesión ni contenido de la
  base local.

## 8. Limitaciones de la conclusión

La auditoría es amplia, pero no es una garantía de ausencia de defectos. Los
hallazgos de concurrencia, carga y comportamiento real del modelo quedan
explícitamente fuera. Las pruebas existentes son una red de seguridad útil,
pero no cubren las rutas que esta auditoría encontró: comisión con cantidad
base > 1, rate limits del outbox v2, pacing v2, stock inválido, proyección
truncada y cierre con outbox pendiente.
