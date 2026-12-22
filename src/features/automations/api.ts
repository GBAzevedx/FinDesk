/** Tipos da central de automações — espelham engine/findesk/automations. */

export type TriggerKind = "manual" | "schedule" | "folder" | "after";

export interface FlowTrigger {
  kind: TriggerKind;
  every_minutes?: number;
  daily_at?: string;
  extensions?: string[];
  stable_seconds?: number;
  recursive?: boolean;
  after_flow_id?: number | null;
}

export interface FlowStep {
  method: string;
  label?: string;
  for_each_file?: boolean;
  params: Record<string, unknown>;
}

export interface Flow {
  id: number;
  name: string;
  description: string;
  template_id: string | null;
  trigger: FlowTrigger;
  steps: FlowStep[];
  folder: string | null;
  folder_available: boolean;
  out_dir: string | null;
  out_dir_available: boolean;
  enabled: boolean;
  created_at: string;
  updated_at: string;
  last_run_at: string | null;
  last_status?: RunStatus | null;
}

export interface FlowTemplate {
  id: string;
  name: string;
  description: string;
  trigger: FlowTrigger;
  steps: FlowStep[];
  needs: ("folder" | "out_dir" | "base_run")[];
  available: boolean;
}

export interface Catalog {
  methods: { method: string; label: string }[];
  templates: FlowTemplate[];
}

export type RunStatus =
  "running" | "completed" | "failed" | "cancelled" | "interrupted";

export interface FlowRun {
  id: number;
  flow_id: number;
  flow_name: string;
  trigger: string;
  status: RunStatus;
  steps_total: number;
  steps_done: number;
  files_count: number;
  detail: {
    steps?: {
      step: number;
      label: string;
      seconds: number;
      result: Record<string, unknown>;
    }[];
  };
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export const TRIGGER_LABEL: Record<TriggerKind, string> = {
  manual: "Manual",
  schedule: "Agendado",
  folder: "Arquivo novo na pasta",
  after: "Após outro fluxo",
};

export const RUN_LABEL: Record<
  RunStatus,
  { label: string; tone: "success" | "danger" | "warning" | "info" | "neutral" }
> = {
  running: { label: "Em execução", tone: "info" },
  completed: { label: "Concluído", tone: "success" },
  failed: { label: "Falhou", tone: "danger" },
  cancelled: { label: "Cancelado", tone: "neutral" },
  interrupted: { label: "Interrompido", tone: "warning" },
};

export function describeTrigger(t: FlowTrigger, flows: Flow[] = []): string {
  switch (t.kind) {
    case "schedule":
      return t.daily_at
        ? `Todo dia às ${t.daily_at}`
        : `A cada ${formatMinutes(t.every_minutes ?? 0)}`;
    case "folder":
      return `Arquivo novo (${(t.extensions ?? []).join(", ")})`;
    case "after": {
      const prev = flows.find((f) => f.id === t.after_flow_id);
      return prev ? `Após “${prev.name}”` : "Após outro fluxo";
    }
    default:
      return "Manual";
  }
}

export function formatMinutes(m: number): string {
  if (m % 1440 === 0) return m === 1440 ? "1 dia" : `${m / 1440} dias`;
  if (m % 60 === 0) return m === 60 ? "1 hora" : `${m / 60} horas`;
  return `${m} min`;
}
