import * as DM from "@radix-ui/react-dropdown-menu";
import { Check, ChevronDown } from "lucide-react";
import { cx } from "@/utils/cx";
import { formatInt } from "@/utils/format";

export interface MultiOption<V extends string | number> {
  value: V;
  label: string;
  count?: number;
}

/** Seleção múltipla compacta para a barra de filtros (teclado: setas, espaço, Esc). */
export function MultiSelect<V extends string | number>({
  label,
  options,
  selected,
  onChange,
  emptyText = "Nenhuma opção",
  width = 168,
}: {
  label: string;
  options: MultiOption<V>[];
  selected: V[];
  onChange: (v: V[]) => void;
  emptyText?: string;
  width?: number;
}) {
  const active = selected.length > 0;
  const summary = !active ? label : selected.length === 1 ? (options.find((o) => o.value === selected[0])?.label ?? label) : `${label}: ${selected.length}`;
  return (
    <DM.Root>
      <DM.Trigger asChild>
        <button
          type="button"
          aria-label={`${label}${active ? ` (${selected.length} selecionado(s))` : ""}`}
          className={cx(
            "inline-flex h-9 shrink-0 items-center justify-between gap-1.5 rounded-md border px-2.5 text-sm transition-colors focus-visible:ring-2 focus-visible:ring-[color-mix(in_srgb,var(--primary)_22%,transparent)] focus-visible:outline-none",
            active ? "border-primary bg-primary-soft font-medium text-primary" : "border-border bg-surface text-muted hover:border-border-strong hover:text-text",
          )}
          style={{ width }}
        >
          <span className="truncate">{summary}</span>
          <ChevronDown className="size-4 shrink-0" aria-hidden />
        </button>
      </DM.Trigger>
      <DM.Portal>
        <DM.Content align="start" sideOffset={6} collisionPadding={8} className="z-50 max-h-80 w-72 overflow-auto rounded-lg border border-border bg-surface p-1 shadow-pop">
          {options.length === 0 ? (
            <p className="px-2.5 py-3 text-sm text-muted">{emptyText}</p>
          ) : (
            options.map((o) => {
              const on = selected.includes(o.value);
              return (
                <DM.CheckboxItem
                  key={String(o.value)}
                  checked={on}
                  onSelect={(e) => e.preventDefault()}
                  onCheckedChange={() => onChange(on ? selected.filter((x) => x !== o.value) : [...selected, o.value])}
                  className="flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-sm outline-none data-[highlighted]:bg-surface-hover"
                >
                  <span className={cx("flex size-4 shrink-0 items-center justify-center rounded border", on ? "border-primary bg-primary text-primary-fg" : "border-border-strong")}>
                    <DM.ItemIndicator>
                      <Check className="size-3" aria-hidden />
                    </DM.ItemIndicator>
                  </span>
                  <span className="min-w-0 flex-1 truncate" title={o.label}>
                    {o.label}
                  </span>
                  {o.count !== undefined && <span className="shrink-0 text-xs text-subtle tabular">{formatInt(o.count)}</span>}
                </DM.CheckboxItem>
              );
            })
          )}
          {active && (
            <>
              <DM.Separator className="my-1 h-px bg-border" />
              <DM.Item onSelect={() => onChange([])} className="cursor-pointer rounded-md px-2.5 py-1.5 text-sm text-muted outline-none data-[highlighted]:bg-surface-hover data-[highlighted]:text-text">
                Limpar seleção
              </DM.Item>
            </>
          )}
        </DM.Content>
      </DM.Portal>
    </DM.Root>
  );
}
