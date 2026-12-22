import { Minus } from "lucide-react";
import { Badge, STATUS_META } from "@/components/ui/Badge";
import type { StatusCode } from "@/services/engine/types";

/** Situação de conciliação da linha; "none" = conjunto sem conciliação concluída. */
export function ReconBadge({ status, label }: { status: string; label: string }) {
  const meta = status in STATUS_META ? STATUS_META[status as StatusCode] : null;
  if (!meta) {
    return (
      <Badge tone="neutral" icon={<Minus className="size-3.5 shrink-0" aria-hidden />}>
        {label}
      </Badge>
    );
  }
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} icon={<Icon className="size-3.5 shrink-0" aria-hidden />}>
      {meta.label}
    </Badge>
  );
}
