/** Campos reutilizados pelos formulários das ferramentas (genéricos, acessíveis, com rótulos). */

import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Field, Select } from "@/components/ui/Field";
import { cx } from "@/utils/cx";

export interface ColumnMeta {
  name: string;
  typeLabel?: string;
  warn?: boolean;
}

export function Check({
  label,
  checked,
  onChange,
  hint,
  disabled,
}: {
  label: ReactNode;
  checked: boolean;
  onChange: (v: boolean) => void;
  hint?: ReactNode;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <div className={cx("flex items-start gap-2", disabled && "opacity-60")}>
      <input id={id} type="checkbox" disabled={disabled} checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 size-4 accent-[var(--primary)]" />
      <label htmlFor={id} className="text-sm">
        {label}
        {hint && <span className="block text-xs text-muted">{hint}</span>}
      </label>
    </div>
  );
}

export function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
  hint,
  className,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  hint?: ReactNode;
  className?: string;
}) {
  return (
    <Field label={label} hint={hint} className={className}>
      {(id, d) => (
        <Select id={id} aria-describedby={d} value={value} onChange={(e) => onChange(e.target.value as T)}>
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </Select>
      )}
    </Field>
  );
}

export function ColumnSelect({
  label,
  value,
  columns,
  onChange,
  allowNone,
  noneLabel = "— nenhuma —",
  hint,
  className,
}: {
  label: string;
  value: string | null;
  columns: string[];
  onChange: (v: string | null) => void;
  allowNone?: boolean;
  noneLabel?: string;
  hint?: ReactNode;
  className?: string;
}) {
  return (
    <Field label={label} hint={hint} className={className}>
      {(id, d) => (
        <Select id={id} aria-describedby={d} value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : e.target.value)}>
          {(allowNone || !value) && <option value="">{allowNone ? noneLabel : "Escolha uma coluna"}</option>}
          {columns.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </Select>
      )}
    </Field>
  );
}

/** Lista de colunas com caixas de seleção, atalhos "todas/nenhuma" e o tipo detectado. */
export function ColumnPicker({
  label,
  columns,
  selected,
  onChange,
  hint,
  emptyMeansAll,
}: {
  label: string;
  columns: ColumnMeta[];
  selected: string[];
  onChange: (v: string[]) => void;
  hint?: ReactNode;
  emptyMeansAll?: boolean;
}) {
  const groupId = useId();
  const set = new Set(selected);
  return (
    <fieldset className="flex min-w-0 flex-col gap-1.5" aria-describedby={hint ? `${groupId}-hint` : undefined}>
      <div className="flex items-center justify-between gap-2">
        <legend className="text-sm font-medium">{label}</legend>
        <div className="flex gap-1">
          <Button size="sm" variant="ghost" onClick={() => onChange(columns.map((c) => c.name))}>
            Todas
          </Button>
          <Button size="sm" variant="ghost" onClick={() => onChange([])}>
            Nenhuma
          </Button>
        </div>
      </div>
      <div className="grid max-h-56 grid-cols-1 gap-x-4 gap-y-1 overflow-auto rounded-md border border-border p-2 sm:grid-cols-2">
        {columns.map((c) => (
          <label key={c.name} className="flex min-w-0 items-center gap-2 rounded px-1 py-0.5 text-sm hover:bg-surface-hover">
            <input
              type="checkbox"
              className="size-4 shrink-0 accent-[var(--primary)]"
              checked={set.has(c.name)}
              onChange={(e) => onChange(e.target.checked ? [...selected, c.name] : selected.filter((x) => x !== c.name))}
            />
            <span className="truncate" title={c.name}>
              {c.name}
            </span>
            {c.typeLabel && (
              <Badge tone={c.warn ? "warning" : "neutral"} className="ml-auto shrink-0">
                {c.typeLabel}
              </Badge>
            )}
          </label>
        ))}
      </div>
      <p id={`${groupId}-hint`} className="text-xs text-muted">
        {hint ?? (emptyMeansAll && selected.length === 0 ? "Nenhuma marcada = todas as colunas." : `${selected.length} de ${columns.length} coluna(s).`)}
      </p>
    </fieldset>
  );
}

/** Lista ordenável (setas) — usada para reordenar colunas. */
export function OrderList({ items, onChange, label }: { items: string[]; onChange: (v: string[]) => void; label: string }) {
  const move = (i: number, d: number) => {
    const j = i + d;
    if (j < 0 || j >= items.length) return;
    const next = [...items];
    [next[i], next[j]] = [next[j]!, next[i]!];
    onChange(next);
  };
  return (
    <ol aria-label={label} className="flex max-h-72 flex-col gap-1 overflow-auto rounded-md border border-border p-2">
      {items.map((c, i) => (
        <li key={c} className="flex items-center gap-2 rounded px-1 py-0.5 text-sm hover:bg-surface-hover">
          <span className="w-6 text-right text-xs text-subtle tabular">{i + 1}</span>
          <span className="min-w-0 flex-1 truncate" title={c}>
            {c}
          </span>
          <Button size="icon-sm" variant="ghost" aria-label={`Mover ${c} para cima`} disabled={i === 0} onClick={() => move(i, -1)} icon={<ArrowUp className="size-4" />} />
          <Button
            size="icon-sm"
            variant="ghost"
            aria-label={`Mover ${c} para baixo`}
            disabled={i === items.length - 1}
            onClick={() => move(i, 1)}
            icon={<ArrowDown className="size-4" />}
          />
        </li>
      ))}
    </ol>
  );
}

/** Lista de linhas editáveis com "adicionar" e "remover". */
export function Rows<T>({
  items,
  onChange,
  render,
  make,
  addLabel,
  max = 20,
  min = 1,
}: {
  items: T[];
  onChange: (v: T[]) => void;
  render: (item: T, set: (v: T) => void, index: number) => ReactNode;
  make: () => T;
  addLabel: string;
  max?: number;
  min?: number;
}) {
  return (
    <div className="flex flex-col gap-2">
      {items.map((it, i) => (
        <div key={i} className={cx("flex flex-wrap items-end gap-2 rounded-md border border-border p-2")}>
          <div className="flex min-w-0 flex-1 flex-wrap items-end gap-2">{render(it, (v) => onChange(items.map((x, j) => (j === i ? v : x))), i)}</div>
          <Button
            size="icon"
            variant="ghost"
            aria-label={`Remover item ${i + 1}`}
            disabled={items.length <= min}
            onClick={() => onChange(items.filter((_, j) => j !== i))}
            icon={<Trash2 className="size-4" />}
          />
        </div>
      ))}
      <div>
        <Button size="sm" icon={<Plus className="size-4" />} disabled={items.length >= max} onClick={() => onChange([...items, make()])}>
          {addLabel}
        </Button>
      </div>
    </div>
  );
}
