import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, Cpu, Check, Info } from "lucide-react";
import {
  getEngineSettings,
  getHealth,
  getLlmModels,
  getLlmProviders,
  getLlmStatus,
  setEngineSettings,
} from "@/lib/api";
import { formatBytes, formatDateTime, formatUptime } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import type { Engine, PacingState } from "@/types/api";
import { ModelCatalogCard } from "./model_catalog_card";

export function HealthPanel() {
  const qc = useQueryClient();
  const { data, isLoading, error, dataUpdatedAt } = useQuery({
    queryKey: ["health"],
    queryFn: getHealth,
    refetchInterval: 10_000,
  });
  const { data: llm } = useQuery({
    queryKey: ["llm"],
    queryFn: async () => ({ status: await getLlmStatus(), models: await getLlmModels() }),
    refetchInterval: 15_000,
  });
  const { data: providers } = useQuery({
    queryKey: ["llm-providers"],
    queryFn: getLlmProviders,
    refetchInterval: 15_000,
  });
  const { data: engineSettings } = useQuery({
    queryKey: ["engine-settings"],
    queryFn: getEngineSettings,
  });
  const engineMutation = useMutation({
    mutationFn: setEngineSettings,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["engine-settings"] });
      qc.invalidateQueries({ queryKey: ["conversations"] });
    },
  });

  if (error) return <p className="text-destructive">Error: {(error as Error).message}</p>;
  if (isLoading || !data) return <p className="text-muted-foreground">Cargando…</p>;

  const dbOk = data.database.integrity === "ok";
  const migrations = data.database.migrations;
  const lastMigration = migrations.length ? migrations[migrations.length - 1] : "—";
  const gpu = llm?.status.gpu ?? data.llm.gpu ?? null;
  const activeId = providers?.active_model_id ?? null;
  const activeProvider = activeId
    ? providers?.providers.find((provider) =>
        provider.models.some((model) => model.id === activeId),
      )
    : undefined;
  const activeModel =
    activeProvider?.models.find((model) => model.id === activeId)?.model_id ??
    llm?.status.model ??
    data.llm.model ??
    null;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Salud</h1>
          <p className="text-sm text-muted-foreground">
            Actualizado {new Date(dataUpdatedAt).toLocaleTimeString("es-CU")}
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => qc.invalidateQueries({ queryKey: ["health"] })}>
          <RefreshCw />
          Refrescar
        </Button>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">Servicio</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            <span className="text-lg font-semibold">{data.service}</span>
            <div className="flex flex-wrap gap-2 text-sm">
              <Badge variant="secondary">v{data.version}</Badge>
              <Badge variant="outline">uptime {formatUptime(data.uptime_s)}</Badge>
              <Badge
                variant={data.telegram_user?.connected ? "success" : "secondary"}
                title={data.telegram_user?.error ?? data.telegram_user?.session_file ?? ""}
              >
                Userbot:{" "}
                {data.telegram_user?.connected
                  ? `@${data.telegram_user.username ?? "?"}`
                  : data.telegram_user?.configured
                    ? "sin sesión"
                    : "deshabilitado"}
              </Badge>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">Base de datos</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col items-start gap-2">
            <Badge variant={dbOk ? "success" : "destructive"}>{dbOk ? "íntegra" : "FALLO"}</Badge>
            <span className="text-sm text-muted-foreground">
              {formatBytes(data.database.size_bytes)} · {migrations.length} migraciones
            </span>
            <div className="group relative w-full">
              <button
                type="button"
                className="flex items-center gap-1.5 text-left text-xs text-muted-foreground"
                aria-label="Ver todas las migraciones"
              >
                <span>
                  Última: <span className="font-mono">{lastMigration}</span>
                </span>
                <Info className="size-3.5 shrink-0" aria-hidden="true" />
              </button>
              <div className="absolute left-0 top-full z-20 mt-2 hidden max-h-64 w-72 overflow-auto rounded-lg border bg-card p-3 shadow-lg group-hover:block group-focus-within:block">
                <p className="mb-2 text-xs font-medium">
                  Migraciones aplicadas ({migrations.length})
                </p>
                <ul className="space-y-1">
                  {migrations.map((migration) => (
                    <li
                      key={migration}
                      className="font-mono text-[11px] leading-5 text-muted-foreground"
                    >
                      {migration}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">Cola</CardTitle>
          </CardHeader>
          <CardContent>
            <span className="text-2xl font-semibold tabular-nums">{data.job_queue}</span>
            <span className="ml-2 text-sm text-muted-foreground">trabajos pendientes</span>
          </CardContent>
        </Card>

        <PacingCard pacing={data.pacing} />
      </div>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium text-muted-foreground">
            Engine de conversación
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Badge variant={engineSettings?.engine === "v2" ? "success" : "secondary"}>
                {engineSettings?.engine === "v2" ? "v2" : "v1"}
              </Badge>
              <span className="text-sm text-muted-foreground">
                {engineSettings?.source === "setting"
                  ? "configurado en la base"
                  : "valor del proceso"}
              </span>
            </div>
            <p className="text-xs text-muted-foreground">
              Una conversación puede sobrescribirlo desde su detalle. Cambiar aquí afecta
              las conversaciones sin override.
            </p>
          </div>
          <Select
            value={engineSettings?.engine ?? "v1"}
            disabled={engineMutation.isPending || !engineSettings}
            onChange={(event) =>
              engineMutation.mutate(event.target.value as Engine)
            }
            aria-label="Engine de conversación"
          >
            <option value="v1">v1 — estable</option>
            <option value="v2">v2 — nuevo runtime</option>
          </Select>
          {engineMutation.isError && (
            <p className="w-full text-sm text-destructive">
              No se pudo cambiar: {(engineMutation.error as Error).message}
            </p>
          )}
        </CardContent>
      </Card>

      <ModelCatalogCard health={data} llm={llm} providers={providers} />

      {activeProvider?.kind === "local" && gpu && (
        <GpuCard
          gpu={gpu}
          models={llm?.models.models ?? []}
          current={activeModel}
          running={data.llm.running}
          memory={llm?.status.memory ?? data.llm.memory ?? null}
          processRamMib={llm?.status.process_ram_mib ?? data.llm.process_ram_mib ?? null}
        />
      )}
    </div>
  );
}

const PACING_LABELS: Record<PacingState["reason"], string> = {
  ready: "listo",
  gap: "ritmo local",
  cooldown: "cooldown",
};

function PacingCard({ pacing }: { pacing: PacingState }) {
  const waiting = pacing.wait_s > 0;
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium text-muted-foreground">Ritmo de envío</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        <div className="flex flex-wrap gap-2">
          <Badge variant={pacing.reason === "ready" ? "success" : pacing.reason === "cooldown" ? "destructive" : "warning"}>
            {PACING_LABELS[pacing.reason]}
          </Badge>
          <Badge variant="outline" title="Separación mínima entre envíos del userbot">
            gap {pacing.min_gap_s}s
          </Badge>
        </div>
        <span className="text-sm text-muted-foreground">
          {waiting
            ? `Próximo turno ${formatDateTime(pacing.next_action_at)} (${Math.ceil(pacing.wait_s)} s)`
            : "Próximo turno: disponible ahora"}
        </span>
      </CardContent>
    </Card>
  );
}

function GpuCard({
  gpu,
  models,
  current,
  running,
  memory,
  processRamMib,
}: {
  gpu: { name: string; total_mib: number; used_mib: number; free_mib: number };
  models: { name: string; size_bytes: number }[];
  current: string | null;
  running: boolean;
  memory?: {
    model_vram_mib: number;
    model_ram_mib: number;
    model_total_mib: number;
    kv_vram_mib: number;
    kv_ram_mib: number;
    compute_vram_mib: number;
    compute_ram_mib: number;
    vram_total_mib: number;
    ram_total_mib: number;
    offload_pct: number | null;
    layers: { offloaded: number; total: number } | null;
  } | null;
  processRamMib?: number | null;
}) {
  const pct = gpu.total_mib ? Math.round((gpu.used_mib / gpu.total_mib) * 100) : 0;
  const currentSize = models.find((m) => m.name === current)?.size_bytes;
  const currentMib = currentSize ? Math.round(currentSize / (1024 * 1024)) : null;
  const wontFit =
    !running && currentMib !== null && currentMib > gpu.free_mib + 64;

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
          <Cpu className="size-4" />
          {gpu.name}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex items-baseline justify-between">
          <span className="text-2xl font-semibold tabular-nums">
            {gpu.used_mib} <span className="text-base font-normal text-muted-foreground">MB usados</span>
          </span>
          <span className="text-sm text-muted-foreground">
            {gpu.free_mib} MB libres / {gpu.total_mib} MB
          </span>
        </div>
        <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
          <div
            className="h-full rounded-full bg-primary transition-all"
            style={{ width: `${pct}%` }}
          />
        </div>
        {running && memory && (
          <div className="flex flex-col gap-1 text-sm text-muted-foreground">
            <div className="flex items-center justify-between">
              <span>
                Modelo: {memory.model_vram_mib} MB VRAM + {memory.model_ram_mib} MB RAM · {memory.offload_pct ?? "?"}% en GPU
                {memory.layers ? ` · ${memory.layers.offloaded}/${memory.layers.total} capas` : ""}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span>
                KV: {memory.kv_vram_mib} MB VRAM{memory.kv_ram_mib ? ` + ${memory.kv_ram_mib} MB RAM` : ""}
                {" · "}Compute: {memory.compute_vram_mib} MB VRAM{memory.compute_ram_mib ? ` + ${memory.compute_ram_mib} MB RAM` : ""}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span>
                Total aprox: {memory.vram_total_mib} MB VRAM + {memory.ram_total_mib} MB RAM (mapeado al proceso)
                {processRamMib ? ` · proceso llama-server: ${processRamMib} MB` : ""}
              </span>
            </div>
          </div>
        )}
        {wontFit && (
          <p className="text-sm text-destructive">
            El modelo elegido (~{currentMib} MB) probablemente no cabe en {gpu.free_mib} MB libres.
          </p>
        )}
        {running && (
          <p className="flex items-center gap-1 text-sm text-muted-foreground">
            <Check className="size-4 text-primary" />
            La VRAM incluye el modelo cargado; detén el motor para liberarla.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
