import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  ChevronDown,
  Cloud,
  Cpu,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Server,
  Settings2,
  Trash2,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Slider } from "@/components/ui/slider";
import { ConfirmDialog } from "@/components/confirm_dialog";
import {
  createLlmProvider,
  deleteLlmProvider,
  llmAction,
  refreshLlmProviderModels,
  setLlmActiveModel,
  setLlmCtx,
  setLlmModelVisible,
  updateLlmProvider,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  Health,
  LlmModelsResponse,
  LlmProviderKind,
  LlmProviderRow,
  LlmProvidersResponse,
  LlmStatus,
} from "@/types/api";

function kindLabel(kind: LlmProviderKind): string {
  if (kind === "local") return "Local";
  if (kind === "ollama") return "Ollama";
  return "OpenAI compatible";
}

function ProviderIcon({ kind }: { kind: LlmProviderKind }) {
  const Icon = kind === "local" ? Cpu : kind === "ollama" ? Server : Cloud;
  return <Icon className="size-4" />;
}

function activeFromProviders(providers?: LlmProvidersResponse) {
  if (!providers?.active_model_id) return undefined;
  for (const provider of providers.providers) {
    const model = provider.models.find((item) => item.id === providers.active_model_id);
    if (model) return { provider, model };
  }
  return undefined;
}

export function ModelCatalogCard({
  health,
  llm,
  providers,
}: {
  health: Health;
  llm?: { status: LlmStatus; models: LlmModelsResponse };
  providers?: LlmProvidersResponse;
}) {
  const qc = useQueryClient();
  const [selectorOpen, setSelectorOpen] = useState(false);
  const [managerOpen, setManagerOpen] = useState(false);
  const [confirmAction, setConfirmAction] = useState<null | "stop" | "restart" | "context">(null);
  const [restartTick, setRestartTick] = useState(0);

  const selected = activeFromProviders(providers);
  const activeProvider = selected?.provider;
  const localMode = activeProvider?.kind === "local";
  const currentModel =
    selected?.model.model_id ?? health.llm.model ?? llm?.status.model ?? null;
  const ctxDefault = health.llm.ctx_default ?? llm?.status.ctx_default ?? 8192;
  const localModel = llm?.models.models.find((model) => model.name === currentModel);
  const ctxMax = localModel?.context_max ?? health.llm.ctx_max ?? 32768;
  const ctx = health.llm.ctx ?? llm?.status.ctx ?? ctxDefault;
  const [ctxValue, setCtxValue] = useState<number>(ctx);

  useEffect(() => {
    setCtxValue(ctx);
  }, [ctx]);

  useEffect(() => {
    setCtxValue((value) => Math.min(value, ctxMax));
  }, [ctxMax]);

  useEffect(() => {
    if (restartTick === 0) return;
    setCtxValue(ctxDefault);
  }, [restartTick, ctxDefault]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["health"] });
    qc.invalidateQueries({ queryKey: ["llm"] });
    qc.invalidateQueries({ queryKey: ["llm-providers"] });
  };

  const selectModel = useMutation({
    mutationFn: (modelDbId: number) => setLlmActiveModel(modelDbId),
    onSuccess: () => {
      setSelectorOpen(false);
      invalidate();
    },
  });

  const action = useMutation({
    mutationFn: async (next: "start" | "stop" | "restart") => {
      if (next === "restart") {
        if (health.llm.running) return setLlmCtx(ctxDefault);
        await setLlmCtx(ctxDefault);
        return llmAction("start");
      }
      return llmAction(next);
    },
    onSuccess: (_result, next) => {
      setConfirmAction(null);
      if (next === "restart") setRestartTick((tick) => tick + 1);
      invalidate();
    },
  });

  const setCtx = useMutation({
    mutationFn: (value: number) => setLlmCtx(value),
    onSuccess: () => {
      setConfirmAction(null);
      invalidate();
    },
  });

  const ok = health.llm.status === "ok";
  const starting = health.llm.starting ?? false;
  const running = health.llm.running;
  const activeOk = localMode ? running && ok : Boolean(activeProvider) && ok;
  const localStatus = starting
    ? "iniciando"
    : running
      ? ok
        ? "corriendo"
        : "comprobando"
      : "detenido";
  const badgeLabel = localMode
    ? localStatus
    : activeProvider
      ? ok
        ? "remoto"
        : health.llm.status
      : "sin modelo";
  const badgeVariant = activeOk
    ? "success"
    : localMode && (starting || (running && !ok))
      ? "warning"
      : "destructive";
  const currentUrl = activeProvider?.base_url || health.llm.url;
  const providerName = activeProvider?.name ?? "Sin proveedor";

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-4">
        <div className="min-w-0">
          <CardTitle>Motor LLM</CardTitle>
          <p className="truncate text-sm text-muted-foreground">
            {providerName} · {currentModel ?? "sin modelo"} · {currentUrl}
          </p>
        </div>
        <Badge variant={badgeVariant}>{badgeLabel}</Badge>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-col gap-2 sm:flex-row">
          <Button
            variant="outline"
            className="h-auto min-w-0 flex-1 justify-between py-3 text-left"
            disabled={!providers}
            onClick={() => setSelectorOpen(true)}
          >
            <span className="flex min-w-0 flex-col items-start gap-0.5">
              <span className="text-xs font-normal text-muted-foreground">Modelo activo</span>
              <span className="max-w-full truncate font-medium">
                {currentModel ?? (providers ? "Selecciona un modelo" : "Cargando proveedores…")}
              </span>
              <span className="max-w-full truncate text-xs font-normal text-muted-foreground">
                {activeProvider?.name ?? "Sin proveedor"}
              </span>
            </span>
            <ChevronDown className="size-4 shrink-0" />
          </Button>
          <Button variant="outline" onClick={() => setManagerOpen(true)}>
            <Settings2 />
            Proveedores
          </Button>
        </div>

        {!selected && (
          <p className="rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm">
            No hay un modelo activo. Abre el selector y elige uno para que el bot pueda
            responder.
          </p>
        )}

        {localMode && activeProvider && (
          <>
            <div className="flex flex-col gap-2 rounded-lg border bg-muted/20 p-3">
              <div className="flex items-center justify-between text-sm">
                <span className="font-medium">Contexto (tokens)</span>
                <span className="tabular-nums text-muted-foreground">
                  {ctxValue.toLocaleString("es-CU")} / {ctxMax.toLocaleString("es-CU")}
                </span>
              </div>
              <Slider
                min={512}
                max={ctxMax}
                step={512}
                value={ctxValue}
                onChange={(e) => setCtxValue(Number(e.target.value))}
                disabled={starting || setCtx.isPending}
              />
              <div className="flex items-center justify-between text-xs text-muted-foreground">
                <span>512</span>
                <span>Por defecto: {ctxDefault.toLocaleString("es-CU")}</span>
              </div>
              <Button
                size="sm"
                variant={ctxValue !== ctx ? "default" : "outline"}
                disabled={ctxValue === ctx || starting || setCtx.isPending}
                onClick={() => {
                  if (running) setConfirmAction("context");
                  else setCtx.mutate(ctxValue);
                }}
              >
                {setCtx.isPending ? "Aplicando…" : "Aplicar contexto"}
              </Button>
            </div>

            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" disabled={starting} onClick={() => action.mutate("start")}>
                Iniciar
              </Button>
              <Button size="sm" variant="outline" disabled={starting} onClick={() => setConfirmAction("restart")}>
                <RefreshCw />
                Reiniciar
              </Button>
              <Button size="sm" variant="outline" disabled={starting} onClick={() => setConfirmAction("stop")}>
                Detener
              </Button>
            </div>
          </>
        )}

        {activeProvider && activeProvider.kind !== "local" && (
          <div className="rounded-lg border bg-muted/20 p-3 text-sm">
            <div className="grid gap-1 sm:grid-cols-2">
              <p>
                <span className="text-muted-foreground">Proveedor:</span>{" "}
                {activeProvider.name}
              </p>
              <p className="truncate">
                <span className="text-muted-foreground">Modelo:</span> {currentModel}
              </p>
              <p className="break-all sm:col-span-2">
                <span className="text-muted-foreground">URL:</span> {activeProvider.base_url}
              </p>
              <p>
                <span className="text-muted-foreground">API key:</span>{" "}
                {activeProvider.api_key_set ? "configurada" : "sin configurar"}
              </p>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              El motor local no consume VRAM en este perfil.
            </p>
          </div>
        )}
      </CardContent>

      <ModelSelectorDialog
        open={selectorOpen}
        onOpenChange={setSelectorOpen}
        providers={providers}
        activeModelId={providers?.active_model_id ?? null}
        pending={selectModel.isPending}
        error={selectModel.error}
        onManage={() => {
          setSelectorOpen(false);
          setManagerOpen(true);
        }}
        onSelect={(id) => selectModel.mutate(id)}
      />

      <ProviderManagerDialog
        open={managerOpen}
        onOpenChange={setManagerOpen}
        providers={providers}
        activeModelId={providers?.active_model_id ?? null}
      />

      <ConfirmDialog
        open={confirmAction !== null}
        onOpenChange={(open) => !open && setConfirmAction(null)}
        title={
          confirmAction === "stop"
            ? "Detener el LLM"
            : confirmAction === "context"
              ? "Aplicar contexto"
              : "Reiniciar el LLM"
        }
        description={
          confirmAction === "context"
            ? `Se reiniciará el motor con contexto ${ctxValue.toLocaleString("es-CU")}. El bot no responderá durante el reinicio.`
            : "El bot no podrá responder mientras el motor esté detenido o reiniciando."
        }
        confirmLabel={
          confirmAction === "stop" ? "Detener" : confirmAction === "context" ? "Aplicar" : "Reiniciar"
        }
        destructive={confirmAction === "stop"}
        loading={action.isPending || setCtx.isPending}
        onConfirm={() => {
          if (confirmAction === "context") setCtx.mutate(ctxValue);
          else if (confirmAction) action.mutate(confirmAction);
        }}
      />
    </Card>
  );
}

function ModelSelectorDialog({
  open,
  onOpenChange,
  providers,
  activeModelId,
  pending,
  error,
  onManage,
  onSelect,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  providers?: LlmProvidersResponse;
  activeModelId: number | null;
  pending: boolean;
  error: Error | null;
  onManage: () => void;
  onSelect: (modelDbId: number) => void;
}) {
  const [search, setSearch] = useState("");

  useEffect(() => {
    if (open) setSearch("");
  }, [open]);

  const query = search.trim().toLowerCase();
  const groups = (providers?.providers ?? [])
    .filter((provider) => provider.enabled)
    .map((provider) => ({
      ...provider,
      models: provider.models.filter(
        (model) =>
          model.visible &&
          model.available &&
          (!query || model.model_id.toLowerCase().includes(query)),
      ),
    }))
    .filter((provider) => provider.models.length > 0);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl gap-0 overflow-hidden p-0">
        <DialogTitle className="sr-only">Modelos</DialogTitle>
        <div className="flex items-center gap-2 border-b px-4 py-3">
          <Search className="size-4 shrink-0 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Buscar modelos"
            className="h-8 border-0 bg-transparent px-0 shadow-none focus-visible:ring-0"
            autoFocus
          />
          <Button
            size="icon"
            variant="ghost"
            title="Gestionar proveedores"
            onClick={onManage}
          >
            <Settings2 />
          </Button>
        </div>

        <div className="max-h-[60vh] overflow-y-auto p-2">
          {groups.length === 0 ? (
            <div className="flex flex-col items-center gap-3 px-6 py-12 text-center">
              <p className="text-sm text-muted-foreground">
                {providers
                  ? "No hay modelos visibles. Gestiona proveedores para mostrar algunos."
                  : "Cargando proveedores…"}
              </p>
              <Button size="sm" variant="outline" onClick={onManage}>
                <Settings2 />
                Gestionar proveedores
              </Button>
            </div>
          ) : (
            groups.map((provider, index) => (
              <div key={provider.id} className={cn(index > 0 && "mt-2")}>
                <div className="flex items-center gap-2 px-3 pb-1 pt-2">
                  <span className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                    {provider.name}
                  </span>
                  <span className="text-[11px] text-muted-foreground/70">
                    {kindLabel(provider.kind)}
                  </span>
                </div>
                <div className="border-t border-border/60">
                  {provider.models.map((model) => {
                    const active = model.id === activeModelId;
                    return (
                      <button
                        key={model.id}
                        type="button"
                        disabled={pending}
                        onClick={() => onSelect(model.id)}
                        className={cn(
                          "flex w-full items-center gap-3 px-3 py-2 text-left text-sm transition-colors",
                          "hover:bg-muted/60 disabled:cursor-wait disabled:opacity-60",
                          active && "bg-muted/40 font-medium",
                        )}
                      >
                        <span className="min-w-0 flex-1 truncate">{model.model_id}</span>
                        {active && <Check className="size-4 shrink-0 text-primary" />}
                        {pending && active && <Loader2 className="size-3.5 animate-spin" />}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))
          )}
          {error && (
            <p className="px-3 py-2 text-sm text-destructive">{error.message}</p>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

type ProviderFormState = {
  mode: "create" | "edit";
  provider: LlmProviderRow | null;
  name: string;
  kind: "openai" | "ollama" | "local";
  baseUrl: string;
  apiKey: string;
  clearKey: boolean;
  enabled: boolean;
};

function ProviderManagerDialog({
  open,
  onOpenChange,
  providers,
  activeModelId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  providers?: LlmProvidersResponse;
  activeModelId: number | null;
}) {
  const qc = useQueryClient();
  const [form, setForm] = useState<ProviderFormState | null>(null);
  const [expanded, setExpanded] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<LlmProviderRow | null>(null);

  useEffect(() => {
    if (!open) {
      setForm(null);
      setExpanded(null);
      setSearch("");
      setDeleteTarget(null);
    }
  }, [open]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["llm-providers"] });
    qc.invalidateQueries({ queryKey: ["health"] });
    qc.invalidateQueries({ queryKey: ["llm"] });
  };

  const save = useMutation({
    mutationFn: async () => {
      if (!form) throw new Error("no provider form");
      if (form.mode === "create") {
        return createLlmProvider({
          name: form.name.trim(),
          kind: form.kind as "openai" | "ollama",
          base_url: form.baseUrl.trim(),
          api_key: form.apiKey.trim() || undefined,
          enabled: form.enabled,
        });
      }
      const provider = form.provider;
      if (!provider) throw new Error("no provider");
      return updateLlmProvider(provider.id, {
        name: form.name.trim(),
        ...(provider.kind !== "local"
          ? {
              base_url: form.baseUrl.trim(),
              api_key: form.apiKey.trim() || undefined,
              clear_api_key: form.clearKey,
            }
          : {}),
        enabled: form.enabled,
      });
    },
    onSuccess: (provider) => {
      setForm(null);
      setExpanded(provider.id);
      invalidate();
    },
  });

  const refresh = useMutation({
    mutationFn: (providerId: number) => refreshLlmProviderModels(providerId),
    onSuccess: invalidate,
  });

  const toggleModel = useMutation({
    mutationFn: ({ id, visible }: { id: number; visible: boolean }) =>
      setLlmModelVisible(id, visible),
    onSuccess: invalidate,
  });

  const remove = useMutation({
    mutationFn: (providerId: number) => deleteLlmProvider(providerId),
    onSuccess: () => {
      setDeleteTarget(null);
      setExpanded(null);
      invalidate();
    },
  });

  const startCreate = () => {
    setForm({
      mode: "create",
      provider: null,
      name: "",
      kind: "openai",
      baseUrl: "",
      apiKey: "",
      clearKey: false,
      enabled: true,
    });
  };

  const startEdit = (provider: LlmProviderRow) => {
    setForm({
      mode: "edit",
      provider,
      name: provider.name,
      kind: provider.kind,
      baseUrl: provider.base_url,
      apiKey: "",
      clearKey: false,
      enabled: provider.enabled,
    });
  };

  const modelQuery = search.trim().toLowerCase();
  const localForm = form?.kind === "local";
  const invalidForm =
    !form ||
    !form.name.trim() ||
    (form.kind !== "local" && !form.baseUrl.trim()) ||
    save.isPending;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto">
        <DialogHeader>
          <div className="flex items-start justify-between gap-4">
            <div>
              <DialogTitle>Proveedores</DialogTitle>
              <DialogDescription>
                Conecta y administra proveedores de modelos. Elige qué modelos aparecen en
                el selector.
              </DialogDescription>
            </div>
            <Button size="sm" onClick={startCreate} disabled={Boolean(form)}>
              <Plus />
              Añadir proveedor
            </Button>
          </div>
        </DialogHeader>

        {form && (
          <div className="mb-4 rounded-lg border bg-muted/20 p-3">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-medium">
                {form.mode === "create" ? "Nuevo proveedor" : `Editar ${form.provider?.name}`}
              </h3>
              <Badge variant="secondary">{kindLabel(form.kind)}</Badge>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1.5">
                <span className="text-sm font-medium">Alias</span>
                <Input
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  placeholder="OpenRouter, OpenAI, Mi proveedor…"
                />
              </label>
              <label className="flex flex-col gap-1.5">
                <span className="text-sm font-medium">Tipo</span>
                {form.mode === "edit" ? (
                  <Input value={kindLabel(form.kind)} disabled />
                ) : (
                  <Select
                    value={form.kind}
                    onChange={(e) =>
                      setForm({ ...form, kind: e.target.value as "openai" | "ollama" })
                    }
                  >
                    <option value="openai">OpenAI compatible</option>
                    <option value="ollama">Ollama</option>
                  </Select>
                )}
              </label>
              <label className="flex flex-col gap-1.5">
                <span className="text-sm font-medium">Base URL</span>
                <Input
                  value={form.baseUrl}
                  onChange={(e) => setForm({ ...form, baseUrl: e.target.value })}
                  placeholder={
                    form.kind === "ollama"
                      ? "http://127.0.0.1:11434"
                      : "https://api.example.com/v1"
                  }
                  disabled={localForm}
                  spellCheck={false}
                />
                <span className="text-xs text-muted-foreground">
                  {localForm
                    ? "Gestionado por Cuadra."
                    : form.kind === "ollama"
                      ? "Raíz del servidor, sin /v1."
                      : "Incluye /v1 si el proveedor lo usa."}
                </span>
              </label>
              <label className="flex flex-col gap-1.5">
                <span className="text-sm font-medium">API key</span>
                <Input
                  type="password"
                  value={form.apiKey}
                  onChange={(e) => setForm({ ...form, apiKey: e.target.value })}
                  placeholder={
                    form.provider?.api_key_set && !form.clearKey
                      ? "•••••••• (configurada)"
                      : "Pega la API key"
                  }
                  autoComplete="new-password"
                  disabled={localForm || form.clearKey}
                />
                {!localForm && form.provider?.api_key_set && (
                  <label className="flex items-center gap-2 text-xs text-muted-foreground">
                    <input
                      type="checkbox"
                      checked={form.clearKey}
                      onChange={(e) => setForm({ ...form, clearKey: e.target.checked })}
                    />
                    Borrar la key guardada al guardar
                  </label>
                )}
              </label>
            </div>
            <label className="mt-3 flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.enabled}
                onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
              />
              Habilitado
            </label>
            <p className="mt-2 text-xs text-muted-foreground">
              La API key se guarda en SQLite y no se devuelve al navegador.
            </p>
            {save.error && (
              <p className="mt-2 text-sm text-destructive">{save.error.message}</p>
            )}
            <div className="mt-3 flex gap-2">
              <Button size="sm" disabled={invalidForm} onClick={() => save.mutate()}>
                {save.isPending ? "Guardando…" : "Guardar"}
              </Button>
              <Button size="sm" variant="outline" onClick={() => setForm(null)} disabled={save.isPending}>
                Cancelar
              </Button>
            </div>
          </div>
        )}

        <div className="flex flex-col gap-2">
          {(providers?.providers ?? []).map((provider) => {
            const hasActive = provider.models.some((model) => model.id === activeModelId);
            const visibleCount = provider.models.filter((model) => model.visible && model.available).length;
            const showModels = expanded === provider.id;
            const rows = provider.models.filter(
              (model) => !modelQuery || model.model_id.toLowerCase().includes(modelQuery),
            );
            return (
              <div key={provider.id} className="rounded-lg border">
                <div className="flex flex-wrap items-center gap-3 p-3">
                  <div className="flex size-9 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
                    <ProviderIcon kind={provider.kind} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{provider.name}</span>
                      <Badge variant="secondary">{kindLabel(provider.kind)}</Badge>
                      {!provider.enabled && <Badge variant="outline">deshabilitado</Badge>}
                      {hasActive && <Badge variant="success">activo</Badge>}
                    </div>
                    <p className="truncate text-xs text-muted-foreground">
                      {provider.base_url || "Gestionado por Cuadra"} · {visibleCount}/
                      {provider.models.length} modelos visibles ·{" "}
                      {provider.api_key_set ? "API key configurada" : "sin API key"}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-1">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={refresh.isPending}
                      onClick={() => refresh.mutate(provider.id)}
                    >
                      {refresh.isPending && refresh.variables === provider.id ? (
                        <Loader2 className="animate-spin" />
                      ) : (
                        <RefreshCw />
                      )}
                      {provider.kind === "local" ? "Sincronizar GGUF" : "Cargar modelos"}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setExpanded(showModels ? null : provider.id);
                        setSearch("");
                      }}
                    >
                      Modelos
                    </Button>
                    <Button
                      size="icon"
                      variant="ghost"
                      title="Editar proveedor"
                      onClick={() => startEdit(provider)}
                    >
                      <Pencil />
                    </Button>
                    {provider.kind !== "local" && (
                      <Button
                        size="icon"
                        variant="ghost"
                        title={hasActive ? "Selecciona otro modelo antes de eliminar" : "Eliminar proveedor"}
                        disabled={hasActive}
                        onClick={() => setDeleteTarget(provider)}
                      >
                        <Trash2 />
                      </Button>
                    )}
                  </div>
                </div>

                {showModels && (
                  <div className="border-t p-3">
                    <div className="flex items-center gap-2">
                      <Search className="size-4 shrink-0 text-muted-foreground" />
                      <Input
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                        placeholder="Buscar modelos"
                        className="h-8"
                      />
                    </div>
                    <div className="mt-2 max-h-56 overflow-y-auto">
                      {rows.length === 0 ? (
                        <p className="px-2 py-4 text-sm text-muted-foreground">
                          {provider.models.length === 0
                            ? "Sin modelos. Usa Cargar modelos."
                            : "Ningún modelo coincide con la búsqueda."}
                        </p>
                      ) : (
                        rows.map((model) => {
                          const isActive = model.id === activeModelId;
                          return (
                            <label
                              key={model.id}
                              className={cn(
                                "flex items-center gap-3 rounded-md px-2 py-1.5 text-sm",
                                !model.available && "text-muted-foreground",
                              )}
                            >
                              <input
                                type="checkbox"
                                checked={model.visible}
                                disabled={isActive || !model.available || toggleModel.isPending}
                                onChange={() =>
                                  toggleModel.mutate({
                                    id: model.id,
                                    visible: !model.visible,
                                  })
                                }
                              />
                              <span className={cn("min-w-0 flex-1 truncate", !model.available && "line-through")}>
                                {model.model_id}
                              </span>
                              {isActive && <Badge variant="success">activo</Badge>}
                              {!model.available && <Badge variant="outline">no disponible</Badge>}
                            </label>
                          );
                        })
                      )}
                    </div>
                    <p className="mt-2 text-xs text-muted-foreground">
                      Los modelos ocultos no aparecen en el selector. El modelo activo no se
                      puede ocultar.
                    </p>
                    {refresh.error && refresh.variables === provider.id && (
                      <p className="mt-2 text-sm text-destructive">{refresh.error.message}</p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
          {providers && providers.providers.length === 0 && (
            <p className="py-6 text-center text-sm text-muted-foreground">
              No hay proveedores todavía.
            </p>
          )}
          {toggleModel.error && (
            <p className="text-sm text-destructive">{toggleModel.error.message}</p>
          )}
          {remove.error && <p className="text-sm text-destructive">{remove.error.message}</p>}
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cerrar
          </Button>
        </DialogFooter>
      </DialogContent>

      <ConfirmDialog
        open={deleteTarget !== null}
        onOpenChange={(next) => !next && setDeleteTarget(null)}
        title="Eliminar proveedor"
        description={
          deleteTarget
            ? `Se eliminarán ${deleteTarget.name} y sus modelos. Esta acción no se puede deshacer.`
            : undefined
        }
        confirmLabel="Eliminar"
        destructive
        loading={remove.isPending}
        onConfirm={() => deleteTarget && remove.mutate(deleteTarget.id)}
      />
    </Dialog>
  );
}
