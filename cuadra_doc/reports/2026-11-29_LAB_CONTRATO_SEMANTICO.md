# Lab: contrato semántico vs. parches regex (2026-11-29)

## Objetivo

Comprobar si el modelo local de 4B puede interpretar las frases reales del test
de Telegram sin añadir otro regex a `SPEC_TOPICS` ni a la política
determinista. La pregunta de fondo para la v2: ¿el problema es el modelo, el
harness, o ambos?

## Método

- Script: `backend/scripts/lab/semantic_contract.py`.
- Modelo: el configurado en `CUADRA_LLM_*` (local, Nemotron 3 Nano 4B Q4).
- 12 casos tomados del chat real del 2026-11-29:
  - “cuanto pesa el eval mouse”, “necesito saber cuanto pesa”, “su peso”;
  - “no lo quiero”, “no, ya no me interesa”, “ya no quiero V-000007”;
  - dirección + teléfono + zona en una sola frase;
  - typo “Vale, quieroun eval mouse”, “solo quiero uno”;
  - color, garantía y cambio de producto (“no, mejor el otro”).
- Esquema tipado `TurnUnderstanding`: intención, producto, cantidad,
  `requested_specs`, `rejection`, `cancel_order`, `customer_data`, clarificación
  y confianza.
- Historial de 1–2 mensajes por caso, temperatura 0.

## Resultados

| Modelo | Aciertos |
| --- | ---: |
| Local 4B, sin ejemplos | 2/12 |
| Local 4B, con 6 ejemplos | **6/12** |
| Remoto `deepseek-v4.1-flash` (OpenCode Go) | **10/12** |
| Remoto `qwen3.8-flash` (OpenCode Go) | **9/12** |
| Remoto `glm-5.3` (OpenCode Go) | **11/12** |
| Remoto `glm-5.3-flash` (OpenCode Go) | **9/12** |
| Remoto `hy4-flash-free` (OpenCode Go, run 1) | **11/12** |
| Remoto `hy4-flash-free` (OpenCode Go, run 2) | **10/12** |

### Lo que el 4B sí hace bien

- **`requested_specs`:** 3/3 en las variantes de peso (“cuanto pesa”, “su peso”,
  “necesito saber cuanto pesa”). También acertó color y garantía.
- **`customer_data`:** extrajo correctamente zona `Playa`, dirección
  “calle 5, entre 55 y 5555, numero 88” y teléfono `67676767` de una sola frase
  mezclada.
- **Cantidad:** “solo quiero uno” devolvió `quantity: 1`.
- **Typo:** “quieroun eval mouse” se entendió como producto mouse, aunque la
  intención salió mal.

### Lo que el 4B no hace bien

- **Intención:** confundió “cuanto pesa” y “de que color” con
  `consulta_precio` en la primera versión; con ejemplos mejoró, pero todavía
  falla en “tiene garantía” (a veces `comprar`) y en frases cortas.
- **Rechazo:** con el primer prompt dijo `rejection: false` para “no lo quiero”.
  Con ejemplos acertó el rechazo, pero perdió el producto.
- **Cancelación:** acertó `cancel_order: V-000007` con ejemplos.
- **Cambio de producto:** “no, mejor el otro” salió como `rejection: true`;
  debería ser un cambio, no un rechazo.
- **Contaminación:** en “solo quiero uno” y en el typo añadió
  `requested_specs: ["peso"]` por arrastre del historial/ejemplos.

### Comparación remota

- **`deepseek-v4.1-flash` (10/12):** acertó intención, rechazo, cancelación,
  specs y cambio de producto. Falló en la frase de dirección combinada
  (`needs_clarification`, no extrajo zona/dirección/teléfono) y en “solo quiero
  uno” (intención `consulta_dato`, aunque sí devolvió `quantity: 1`).
- **`qwen3.8-flash` (9/12):** extrajo perfectamente la dirección combinada, pero
  falló la intención de esa frase y de “solo quiero uno”; además arrastró
  “Mouse” en el cambio de producto.
- **Local 4B:** el mejor extrayendo la dirección combinada; el peor en
  intención, rechazo y cambio de producto.
- **`glm-5.3` (11/12):** el mejor. Acertó intención, rechazo, cancelación,
  specs, cambio de producto, typo y cantidad. Su único fallo fue la intención
  de la dirección combinada (`otro`), pero extrajo zona, dirección y teléfono
  correctamente; si el flujo decide “capturar datos” por la presencia de
  `customer_data`, ese fallo no bloquea la venta.
- **`glm-5.3-flash` (9/12):** más rápido/barato, pero perdió intención en typo
  y cantidad; no reemplaza al `glm-5.3` completo para el contrato.
- **`hy4-flash-free` (11/12 y 10/12 en dos corridas):** el mejor candidato
  gratuito. Acertó rechazo, cancelación, specs, dirección combinada, typo y
  cambio de producto. Sus fallos fueron solo de **intención** en “solo quiero
  uno” (a veces `consulta_dato`) y, en una corrida, en la frase de dirección
  (`otro`, aunque extrajo zona/dirección/teléfono). Esos dos casos se resuelven
  con estado: si hay `customer_data`, se captura; si hay `quantity` y producto,
  se trata como compra.
- **Conclusión provisional:** un remoto mediano/grande supera al 4B local en el
  contrato completo. Eso no implica dividir tareas entre ambos: el despliegue
  elige **un modelo primario** (local o remoto) y el contrato se prueba contra
  ese modelo. `hy4-flash-free` es el remoto actual; `glm-5.3` queda como
  referencia de máxima calidad, no como segundo modelo en producción.

## Lectura

1. **El 4B sirve para extracción acotada**, no para el contrato completo.
   Especialmente bien en `requested_specs` y `customer_data`.
2. **La intención y el rechazo son seguridad de negocio**: no se pueden dejar
   solo a un 4B. Un falso “no es rechazo” cancela una venta; un falso “es
   compra” crea un pedido.
3. **El harness actual tiene parte de culpa.** El NLU devuelve una sola
   intención y una lista genérica; la política rellena los huecos con regex.
   Cada frase nueva exige otro parche. La v2 debe separar:
   - extracción de entidades/especificaciones (4B o reglas),
   - intención/rechazo/cancelación (modelo más capaz + guardas deterministas),
   - estrategia comercial (modelo más capaz + playbook).
4. **No es la ventana de contexto ni la DB vectorial.** El modelo tenía el
   historial y el producto; falló en interpretar y decidir.

## Implicación para la v2

- Contrato `TurnUnderstanding` dividido por tarea, no un prompt monolítico.
- **Un solo modelo primario por despliegue** (local o remoto), no una mezcla
  para la misma tarea. El contrato y los prompts son agnósticos al proveedor.
- Modelos especializados (embeddings, STT, eventual modelo de decisión) son
  componentes aparte; no son el modelo primario.
- Validación de esquema y trazas por campo.
- Evaluación con estos 12 casos como primer golden set, ampliado con chats
  reales anonimizados.

## Siguiente paso

No seguir comparando modelos. Decidir si se incorpora un modelo de decisión
especializado (por ejemplo, un 2B afinado para intención/rechazo) y con qué
criterios; luego documentar la v2 con un único modelo primario por despliegue.
