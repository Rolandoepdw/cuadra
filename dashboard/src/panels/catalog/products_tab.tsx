import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Plus, Pencil, Trash2, ImageIcon } from "lucide-react";
import {
  createProduct,
  deleteProduct,
  listCategories,
  listProducts,
  listSuppliers,
  listZones,
  updateProduct,
} from "@/lib/api";
import type { CommissionType, Currency, Product, ProductIn, ProductStatus, Zone } from "@/types/api";
import { formatMoney, STATUS_LABELS, STATUS_VARIANTS } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { DataTable } from "@/components/data_table";
import { ConfirmDialog } from "@/components/confirm_dialog";
import { ActionError, QueryError } from "@/components/query_error";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ProductImages } from "./product_images";

const STATUSES: ProductStatus[] = ["ACTIVE", "OUT_OF_STOCK", "PAUSED", "REMOVED"];

export function ProductsTab() {
  const qc = useQueryClient();
  const {
    data = [],
    isLoading,
    error: productsError,
    isError: productsFailed,
  } = useQuery({ queryKey: ["products"], queryFn: () => listProducts() });
  const { data: suppliers = [] } = useQuery({ queryKey: ["suppliers"], queryFn: listSuppliers });
  const { data: categories = [] } = useQuery({
    queryKey: ["categories"],
    queryFn: () => listCategories({ active: true }),
  });
  const { data: zones = [] } = useQuery({ queryKey: ["zones"], queryFn: listZones });

  const [editing, setEditing] = useState<Product | null>(null);
  const [creating, setCreating] = useState(false);
  const [imagesFor, setImagesFor] = useState<Product | null>(null);
  const [toDelete, setToDelete] = useState<Product | null>(null);

  const supplierName = (id: number) => suppliers.find((s) => s.id === id)?.name ?? `#${id}`;
  const categoryName = (id: number | null) => (id ? categories.find((c) => c.id === id)?.name ?? `#${id}` : "—");

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["products"] });
    setEditing(null);
    setCreating(false);
    setToDelete(null);
  };

  const save = useMutation({
    mutationFn: (v: ProductIn) => (editing ? updateProduct(editing.id, v) : createProduct(v)),
    onSuccess: invalidate,
  });
  const remove = useMutation({ mutationFn: (id: number) => deleteProduct(id), onSuccess: invalidate });

  const columns: ColumnDef<Product, unknown>[] = [
    { accessorKey: "name", header: "Producto" },
    { id: "supplier", header: "TCP", cell: (c) => supplierName(c.row.original.supplier_id) },
    { id: "category", header: "Categoría", cell: (c) => categoryName(c.row.original.category_id) },
    {
      accessorKey: "price",
      header: "Precio",
      cell: (c) => <span className="tabular-nums">{formatMoney(c.row.original.price, c.row.original.currency)}</span>,
    },
    {
      id: "stock",
      header: "Stock",
      cell: (c) => <span className="tabular-nums">{c.row.original.stock ?? "—"}</span>,
    },
    {
      accessorKey: "status",
      header: "Estado",
      cell: (c) => {
        const s = c.row.original.status;
        return <Badge variant={STATUS_VARIANTS[s]}>{STATUS_LABELS[s]}</Badge>;
      },
    },
    {
      id: "actions",
      header: "",
      cell: (c) => (
        <div className="flex justify-end gap-1">
          <Button variant="ghost" size="icon" title="Imágenes" onClick={() => setImagesFor(c.row.original)}>
            <ImageIcon />
          </Button>
          <Button variant="ghost" size="icon" onClick={() => setEditing(c.row.original)}>
            <Pencil />
          </Button>
          <Button variant="ghost" size="icon" onClick={() => setToDelete(c.row.original)}>
            <Trash2 className="text-destructive" />
          </Button>
        </div>
      ),
    },
  ];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex justify-end">
        <Button onClick={() => setCreating(true)}>
          <Plus />
          Nuevo producto
        </Button>
      </div>
      {productsFailed ? (
        <QueryError error={productsError} prefix="No se pudo cargar el catálogo" />
      ) : isLoading ? (
        <p className="text-muted-foreground">Cargando…</p>
      ) : (
        <DataTable columns={columns} data={data} />
      )}
      {remove.isError && <ActionError error={remove.error} />}

      <ProductForm
        open={creating || editing !== null}
        product={editing}
        suppliers={suppliers}
        categories={categories}
        zones={zones}
        loading={save.isPending}
        error={save.error}
        onClose={() => {
          setCreating(false);
          setEditing(null);
        }}
        onSave={(v) => save.mutate(v)}
      />

      {imagesFor && (
        <ProductImages
          product={imagesFor}
          open={imagesFor !== null}
          onClose={() => setImagesFor(null)}
        />
      )}

      <ConfirmDialog
        open={toDelete !== null}
        onOpenChange={(o) => !o && setToDelete(null)}
        title="Eliminar producto"
        description={`¿Eliminar "${toDelete?.name}"? Se marca como REMOVED (las ventas lo referencian).`}
        confirmLabel="Eliminar"
        destructive
        loading={remove.isPending}
        onConfirm={() => toDelete && remove.mutate(toDelete.id)}
      />
    </div>
  );
}

function ProductForm({
  open,
  product,
  suppliers,
  categories,
  zones,
  loading,
  error,
  onClose,
  onSave,
}: {
  open: boolean;
  product: Product | null;
  suppliers: { id: number; name: string }[];
  categories: { id: number; name: string }[];
  zones: Zone[];
  loading: boolean;
  error: unknown;
  onClose: () => void;
  onSave: (v: ProductIn) => void;
}) {
  const empty: ProductIn = {
    supplier_id: suppliers[0]?.id ?? 0,
    category_id: null,
    name: "",
    description: "",
    price: 0,
    currency: "USD",
    commission: 0,
    commission_currency: "USD",
    commission_type: "FIXED",
    stock: 1,
    status: "ACTIVE",
    delivery_zone_ids: [],
  };
  const [form, setForm] = useState<ProductIn>(empty);
  const [initializedFor, setInitializedFor] = useState<number | "new" | null>(null);

  const key = product?.id ?? "new";
  if (open && initializedFor !== key) {
    setForm(
      product
        ? {
            supplier_id: product.supplier_id,
            category_id: product.category_id,
            name: product.name,
            description: product.description ?? "",
            price: product.price,
            currency: product.currency,
            commission: product.commission,
            commission_currency: product.commission_currency,
            commission_type: product.commission_type,
            stock: product.stock,
            status: product.status,
            delivery_zone_ids: product.delivery_zone_ids ?? [],
          }
        : empty,
    );
    setInitializedFor(key);
  }
  if (!open && initializedFor !== null) setInitializedFor(null);

  const set = <K extends keyof ProductIn>(k: K, v: ProductIn[K]) => setForm((f) => ({ ...f, [k]: v }));

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{product ? "Editar producto" : "Nuevo producto"}</DialogTitle>
        </DialogHeader>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label="Nombre" className="sm:col-span-2">
            <Input value={form.name} onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label="Descripción" className="sm:col-span-2">
            <Textarea value={form.description ?? ""} onChange={(e) => set("description", e.target.value)} />
          </Field>
          <Field label="TCP">
            {/* E-06: the backend freezes the TCP of an existing listing so the
                sale history keeps its source. Do not offer a save that lies. */}
            <Select
              value={form.supplier_id}
              disabled={product !== null}
              onChange={(e) => set("supplier_id", Number(e.target.value))}
            >
              {suppliers.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
            {product !== null && (
              <p className="text-xs text-muted-foreground">
                El TCP no se puede cambiar en un producto existente. Crea uno nuevo si cambió de
                proveedor.
              </p>
            )}
          </Field>
          <Field label="Categoría">
            <Select
              value={form.category_id ?? ""}
              onChange={(e) => set("category_id", e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">(sin categoría)</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Precio">
            <Input type="number" step="0.01" value={form.price} onChange={(e) => set("price", Number(e.target.value))} />
          </Field>
          <Field label="Moneda">
            <Select value={form.currency} onChange={(e) => set("currency", e.target.value as Currency)}>
              <option value="USD">USD</option>
              <option value="CUP">CUP</option>
            </Select>
          </Field>
          <Field label="Comisión">
            <Input
              type="number"
              step="0.01"
              value={form.commission}
              onChange={(e) => set("commission", Number(e.target.value))}
            />
          </Field>
          <Field label="Tipo de comisión">
            <Select
              value={form.commission_type}
              onChange={(e) => set("commission_type", e.target.value as CommissionType)}
            >
              <option value="FIXED">Monto fijo por unidad</option>
              <option value="PERCENT">Porcentaje de la venta</option>
            </Select>
          </Field>
          <Field label="Moneda comisión">
            <Select
              value={form.commission_currency}
              onChange={(e) => set("commission_currency", e.target.value as Currency)}
            >
              <option value="USD">USD</option>
              <option value="CUP">CUP</option>
            </Select>
          </Field>
          <Field label="Stock">
            <Input
              type="number"
              value={form.stock ?? ""}
              onChange={(e) => set("stock", e.target.value === "" ? null : Number(e.target.value))}
            />
          </Field>
          <Field label="Estado">
            <Select value={form.status} onChange={(e) => set("status", e.target.value as ProductStatus)}>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABELS[s]}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Zonas de entrega del producto" className="sm:col-span-2">
            <div className="max-h-44 overflow-y-auto rounded-md border p-3">
              {zones.length === 0 && <p className="text-sm text-muted-foreground">Sin zonas registradas.</p>}
              {zones.map((zone) => (
                <label key={zone.id} className="flex items-center gap-2 py-0.5 text-sm">
                  <input
                    type="checkbox"
                    checked={(form.delivery_zone_ids ?? []).includes(zone.id)}
                    onChange={(e) =>
                      set(
                        "delivery_zone_ids",
                        e.target.checked
                          ? [...(form.delivery_zone_ids ?? []), zone.id]
                          : (form.delivery_zone_ids ?? []).filter((v) => v !== zone.id),
                      )
                    }
                  />
                  <span>{zone.name}</span>
                </label>
              ))}
              <p className="mt-2 text-xs text-muted-foreground">
                Sin selección = hereda las zonas del TCP. Si eliges, el producto solo se entrega donde
                coincidan el TCP y esta lista.
              </p>
            </div>
          </Field>
        </div>
        <ActionError error={error} />
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={loading}>
            Cancelar
          </Button>
          <Button
            onClick={() => onSave(form)}
            disabled={!form.name.trim() || !form.supplier_id || loading}
          >
            {loading ? "..." : "Guardar"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Field({
  label,
  children,
  className,
}: {
  label: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={`flex flex-col gap-2 ${className ?? ""}`}>
      <Label>{label}</Label>
      {children}
    </div>
  );
}
