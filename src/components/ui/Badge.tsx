import {
  AlertTriangle,
  Ban,
  CalendarX,
  CheckCircle2,
  CircleDashed,
  Clock,
  Copy,
  Eye,
  HelpCircle,
  type LucideIcon,
  SplitSquareHorizontal,
  Undo2,
  XCircle,
} from "lucide-react";
import type { ReactNode } from "react";
import type { StatusCode } from "@/services/engine/types";
import { cx } from "@/utils/cx";

export type Tone = "success" | "warning" | "danger" | "info" | "neutral" | "primary";

const tones: Record<Tone, string> = {
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
  info: "bg-info-soft text-info",
  neutral: "bg-neutral-soft text-muted",
  primary: "bg-primary-soft text-primary",
};

export function Badge({ tone = "neutral", children, icon, className }: { tone?: Tone; children: ReactNode; icon?: ReactNode; className?: string }) {
  return (
    <span
      className={cx(
        "inline-flex h-6 max-w-full items-center gap-1 rounded-md px-2 text-xs font-medium whitespace-nowrap",
        tones[tone],
        className,
      )}
    >
      {icon}
      <span className="truncate">{children}</span>
    </span>
  );
}

export const STATUS_META: Record<StatusCode, { label: string; tone: Tone; icon: LucideIcon }> = {
  reconciled: { label: "Conciliado", tone: "success", icon: CheckCircle2 },
  pending: { label: "Pendente", tone: "warning", icon: CircleDashed },
  amount_mismatch: { label: "Divergência de valor", tone: "danger", icon: AlertTriangle },
  date_mismatch: { label: "Divergência de data", tone: "danger", icon: CalendarX },
  late_settlement: { label: "Liquidação atrasada", tone: "warning", icon: Clock },
  duplicate: { label: "Registro duplicado", tone: "danger", icon: Copy },
  missing: { label: "Registro ausente", tone: "danger", icon: HelpCircle },
  unexpected: { label: "Registro inesperado", tone: "danger", icon: XCircle },
  partial: { label: "Conciliação parcial", tone: "warning", icon: SplitSquareHorizontal },
  in_review: { label: "Em revisão", tone: "info", icon: Eye },
  rejected: { label: "Rejeitado", tone: "neutral", icon: Ban },
  reversed: { label: "Estornado", tone: "neutral", icon: Undo2 },
};

export const STATUS_ORDER: StatusCode[] = [
  "reconciled",
  "amount_mismatch",
  "date_mismatch",
  "late_settlement",
  "duplicate",
  "unexpected",
  "missing",
  "pending",
  "in_review",
  "partial",
  "reversed",
  "rejected",
];

export function StatusBadge({ status, className }: { status: StatusCode; className?: string }) {
  const meta = STATUS_META[status];
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} icon={<Icon className="size-3.5 shrink-0" aria-hidden />} className={className}>
      {meta.label}
    </Badge>
  );
}
