import { Clock, type LucideIcon } from "lucide-react";
import { Badge, STATUS_META, STATUS_ORDER, type Tone } from "@/components/ui/Badge";
import type { ReconStatus } from "./reconModel";

// Mapa local: estende o STATUS_META compartilhado com as situações novas do motor sem alterar
// `components/ui/Badge.tsx`. Quando o mapa compartilhado receber "late_settlement", este arquivo
// pode voltar a usar apenas STATUS_META.
export const RECON_STATUS_META: Record<ReconStatus, { label: string; tone: Tone; icon: LucideIcon }> = {
  ...STATUS_META,
  late_settlement: { label: "Liquidação atrasada", tone: "warning", icon: Clock },
};

const order: ReconStatus[] = [...STATUS_ORDER];
order.splice(Math.max(0, order.indexOf("date_mismatch") + 1), 0, "late_settlement");
export const RECON_STATUS_ORDER: ReconStatus[] = order;

const FALLBACK = { label: "Situação desconhecida", tone: "neutral" as Tone, icon: Clock };

export function reconStatusMeta(status: string): { label: string; tone: Tone; icon: LucideIcon } {
  return RECON_STATUS_META[status as ReconStatus] ?? { ...FALLBACK, label: status };
}

export function ReconStatusBadge({ status, className }: { status: string; className?: string }) {
  const meta = reconStatusMeta(status);
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} icon={<Icon className="size-3.5 shrink-0" aria-hidden />} className={className}>
      {meta.label}
    </Badge>
  );
}
