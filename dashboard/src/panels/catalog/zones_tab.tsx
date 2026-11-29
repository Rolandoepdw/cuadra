import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Plus, Pencil, Power } from "lucide-react";
import { createZone, deactivateZone, listZones, updateZone } from "@/lib/api";
import type { Zone } from "@/types/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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

export function ZonesTab() {
  const qc = useQueryClient();
  const {
    data = [],
    isLoading,
    error: listError,
    isError: listFailed,
  } = useQuery({ queryKey: ["zones"], queryFn: listZones });
  const [editing, setEditing] = useState<Zone | null>(null);
  const [creating, setCreating] = useState(false);
  const [toDeactivate, setToDeactivate] = useState<Zone | null>(null);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["zones"] });
    qc.invalidateQueries({ queryKey: ["broadcast-groups"] });
    setEditing(null);
    setCreating(false);
    setToDeactivate(null);
  };

  const save = useMutation({
    mutationFn: (v: { name: string; active: boolean }) =>
      editing ? updateZone(editing.id, v) : createZone(v),
    onSuccess: invalidate,
  });
  const deactivate = useMutation({
    mutationFn: (id: number) => deactivateZone(id),
    onSuccess: invalidate,
  });

  const columns: ColumnDef<Zone, unknown>[] = [
    { accessorKey: "id", header: "ID", cell: (c) => <span className="tabular-nums text-muted-foreground">{c.row.original.id}</span> },
    { accessorKey: "name", header: "Nombre" },
    {
      accessorKey: "active",
      header: "Estado",
      cell: (c) => (
        <Badge variant={c.row.original.active ? "success" : "secondary"}>
          {c.row.original.active ? "activa" : "inactiva"}
        </Badge>
      ),
    },
    {
      id: "actions",
      header: "",
      cell: (c) => (
        <div className="flex justify-end gap-1">
          <Button variant="ghost" size="icon" onClick={() => setEditing(c.row.original)}>
            <Pencil />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            title="Desactivar zona"
            disabled={!c.row.original.active}
            onClick={() => setToDeactivate(c.row.original)}
          >
            <Power className="text-destructive" />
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
          Nueva zona
        </Button>
      </div>
      {listFailed ? (
        <QueryError error={listError} prefix="No se pudieron cargar las zonas" />
      ) : isLoading ? (
        <p className="text-muted-foreground">Cargando…</p>
      ) : (
        <DataTable columns={columns} data={data} />
      )}
      {deactivate.isError && <ActionError error={deactivate.error} />}

      <ZoneForm
        open={creating || editing !== null}
        zone={editing}
        loading={save.isPending}
        error={save.error}
        onClose={() => {
          setCreating(false);
          setEditing(null);
        }}
        onSave={(v) => save.mutate(v)}
      />

      <ConfirmDialog
        open={toDeactivate !== null}
        onOpenChange={(o) => !o && setToDeactivate(null)}
        title="Desactivar zona"
        description={`¿Desactivar "${toDeactivate?.name}"? Dejará de ofrecerse a los clientes; el historial y los grupos se conservan.`}
        confirmLabel="Desactivar"
        destructive
        loading={deactivate.isPending}
        onConfirm={() => toDeactivate && deactivate.mutate(toDeactivate.id)}
      />
    </div>
  );
}

function ZoneForm({
  open,
  zone,
  loading,
  error,
  onClose,
  onSave,
}: {
  open: boolean;
  zone: Zone | null;
  loading: boolean;
  error: unknown;
  onClose: () => void;
  onSave: (v: { name: string; active: boolean }) => void;
}) {
  const [name, setName] = useState("");
  const [active, setActive] = useState(true);
  const [initializedFor, setInitializedFor] = useState<number | "new" | null>(null);

  const key = zone?.id ?? "new";
  if (open && initializedFor !== key) {
    setName(zone?.name ?? "");
    setActive(zone?.active ?? true);
    setInitializedFor(key);
  }
  if (!open && initializedFor !== null) setInitializedFor(null);

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{zone ? "Editar zona" : "Nueva zona"}</DialogTitle>
        </DialogHeader>
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-2">
            <Label htmlFor="zone-name">Nombre</Label>
            <Input id="zone-name" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
            Activa
          </label>
        </div>
        <ActionError error={error} />
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={loading}>
            Cancelar
          </Button>
          <Button onClick={() => onSave({ name: name.trim(), active })} disabled={!name.trim() || loading}>
            {loading ? "..." : "Guardar"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
