# Área B — Dominio: dinero, stock y operación

**Hallazgos:** `DOM-01`, `DOM-02`, `DOM-03`.
**Código revisado:** `domain/sales.py`, `domain/catalog.py`,
`domain/conversations.py`, `domain/customers.py`, `domain/customer_panel.py`,
`ai/turn/sales_flow.py`, migraciones `014`/`021`/`023`/`024` y pruebas de
finanzas.

## 1. Lo que está bien

- **Reserva atómica:** `create_sale` inserta venta, ledger y reserva dentro de
  `with conn`; si la reserva no alcanza, la venta se deshace
  (`sales.py:325-391`).
- **Snapshot de precio:** el importe se congela en `sales.amount`; un cambio
  posterior del catálogo no reescribe la venta (`sales.py:313-315`).
- **Comisión sin mezclar monedas:** si la comisión está en otra moneda,
  `supplier_payout` queda `NULL` en vez de restar USD de CUP
  (`sales.py:187-194`).
- **Acuses TCP deterministas:** un `ENTREGADO`/`RECIBIDO` con varios candidatos
  pide referencia; nunca adivina (`sales.py:852-871`).
- **Entrega con stock físico:** `deliver` descuenta stock y reserva en una sola
  sentencia condicionada (`sales.py:672-695`).
- **Cancelación idempotente:** solo antes de `DELIVERED`; libera reserva con
  `MAX(0, ...)` (`sales.py:741-775`).
- **Búsqueda de catálogo sin relleno:** `search_catalog` no mezcla categorías
  (`catalog.py:1650-1774`).
- **Producto con categorías múltiples y zonas:** migraciones `023`/`024`
  soportan la realidad del catálogo v2.

## 2. Hallazgos

### DOM-01 — Comisión corrupta al editar cantidad

- `sales.commission` guarda el total, no la tarifa (`sales.py:313-343`).
- `update_sale_quantity` lo usa como tarifa (`sales.py:478-487`).
- Reproducción: FIXED 2→3 da 60 en vez de 30; PERCENT 1→2 da 80 en vez de 40.
- Los tests solo prueban base 1 (`test_sales_finance.py:201-235`).
- **Impacto:** dinero y payout del ledger; afecta el flujo v1 de corrección de
  cantidad.
- **Recomendación:** persistir `commission_rate` y probar cantidades base > 1.
- **Evidencia:** `evidencia/repro_dom_01.txt`.

### DOM-02 — Stock inválido y reservas superadas

- `stock` no tiene `ge=0` en Pydantic (`api/models.py:67,85`) ni validación de
  rango en el dominio (`catalog.py:1021-1022`).
- `update_product` no exige `stock >= stock_reserved`
  (`catalog.py:1084-1098`).
- Reproducción: stock 0 con 2 reservadas se guarda; `sales.deliver` falla.
- **Impacto:** sobreventa lógica, entregas fallidas y panel que oculta el
  problema (`available_units` recorta a 0).
- **Recomendación:** validar en API y dominio; mostrar reservado vs disponible.
- **Evidencia:** `evidencia/repro_dom_02.txt`.

### DOM-03 — Reservas huérfanas

- `close_idle` cierra conversaciones y turnos, no ventas
  (`conversations.py:143-178`).
- No hay job de expiración de `PENDING_APPROVAL`/`PENDING_DISPATCH`.
- `followup_candidates` solo mira `CONFIRMED`/`NEEDS_OPERATOR`
  (`sales.py:1056-1082`).
- **Impacto:** stock retenido indefinidamente; el operador debe buscar la venta.
- **Recomendación:** decidir política (cancelar, marcar o alertar) y probarla.

## 3. Flujo de venta revisado

```text
Cliente pide producto
  -> open_offer (deal + oferta)
  -> captura de nombre/zona/dirección/teléfono
  -> CONFIRM_SALE
  -> create_sale (venta + ledger + reserva)
  -> PENDING_APPROVAL o PENDING_DISPATCH según modo
  -> approve / dispatch
  -> DISPATCHED -> CONFIRMED -> DELIVERED -> SETTLED
```

Puntos correctos:

- La venta nueva no se crea hasta tener los cuatro datos.
- `active_sale_for_conversation` evita duplicar la misma venta.
- El modo `autonomous` puede pasar directo a `PENDING_DISPATCH`; el operador
  sigue viendo la venta.

Puntos frágiles:

- La cantidad se puede editar después; el cálculo de comisión no está cubierto.
- El stock físico se puede editar por debajo de las reservas.
- Las ventas abandonadas no expiran.
- El cierre de conversación no libera reservas.

## 4. Pruebas existentes y lagunas

| Área | Prueba | Cobertura |
|---|---|---|
| Reserva/ledger | `test_sale_reserves_stock_and_writes_the_ledger` | Buena |
| Ledger al editar cantidad | `test_quantity_update_writes_the_real_ledger_columns` | Solo 1→2 |
| Snapshot tras mutación | `test_quantity_update_uses_the_sale_snapshot` | Solo 1→2 |
| Stock insuficiente | `test_sale_is_all_or_nothing_when_stock_is_exhausted` | Buena |
| Stock negativo/bajo reserva | — | **Falta** |
| Comisión PERCENT con qty >1 | — | **Falta** |
| Venta abandonada | — | **Falta** |

## 5. Recomendaciones de cierre

1. `DOM-01` es el primer ticket de todo el backlog.
2. `DOM-02` debe resolverse en el mismo corte de validación de catálogo.
3. `DOM-03` requiere una decisión de producto; si se decide no expirar,
   documentarlo y exponer la antigüedad.
4. Añadir una prueba de integración «crear → editar cantidad → entregar» que
   verifique venta, ledger y stock.
