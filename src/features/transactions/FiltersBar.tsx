import { Search, X } from "lucide-react";
import { Input, Select } from "@/components/ui/Field";
import { cx } from "@/utils/cx";
import { activeFilterCount, EMPTY_FILTERS, type FilterState, PERIOD_OPTIONS } from "./logic";
import { MultiSelect } from "./MultiSelect";
import type { TxFacets, TxPeriod } from "./types";

/** Barra de filtros numa linha (quebra só em telas estreitas). */
export function FiltersBar({
  state,
  onChange,
  facets,
  errors,
}: {
  state: FilterState;
  onChange: (s: FilterState) => void;
  facets: TxFacets | null;
  errors: { min?: string; max?: string; period?: string };
}) {
  const set = <K extends keyof FilterState>(k: K, v: FilterState[K]) => onChange({ ...state, [k]: v });
  const n = activeFilterCount(state);
  return (
    <div className="flex flex-wrap items-center gap-2 2xl:flex-nowrap" role="search" aria-label="Filtros de transações">
      <div className="relative w-full min-w-48 sm:w-64 2xl:w-72">
        <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-subtle" aria-hidden />
        <Input
          aria-label="Pesquisar por identificador ou estabelecimento"
          placeholder="Identificador ou estabelecimento"
          value={state.search}
          onChange={(e) => set("search", e.target.value)}
          className="pl-8"
          maxLength={200}
        />
      </div>
      <div className="w-44 shrink-0">
        <Select aria-label="Período (data da transação)" value={state.period} onChange={(e) => set("period", e.target.value as TxPeriod)}>
          {PERIOD_OPTIONS.map((p) => (
            <option key={p.key} value={p.key}>
              {p.label}
            </option>
          ))}
        </Select>
      </div>
      {state.period === "custom" && (
        <div className="flex shrink-0 items-center gap-1.5">
          <Input type="date" aria-label="Data inicial" aria-invalid={!!errors.period} value={state.start} onChange={(e) => set("start", e.target.value)} className="w-[9.5rem]" />
          <span className="text-subtle" aria-hidden>
            –
          </span>
          <Input type="date" aria-label="Data final" aria-invalid={!!errors.period} value={state.end} onChange={(e) => set("end", e.target.value)} className="w-[9.5rem]" />
        </div>
      )}
      <div className="flex shrink-0 items-center gap-1.5">
        <Input
          aria-label="Valor bruto mínimo"
          aria-invalid={!!errors.min}
          title={errors.min}
          inputMode="decimal"
          placeholder="Mín. R$"
          value={state.minText}
          onChange={(e) => set("minText", e.target.value)}
          className="w-24 text-right tabular"
        />
        <Input
          aria-label="Valor bruto máximo"
          aria-invalid={!!errors.max}
          title={errors.max}
          inputMode="decimal"
          placeholder="Máx. R$"
          value={state.maxText}
          onChange={(e) => set("maxText", e.target.value)}
          className="w-24 text-right tabular"
        />
      </div>
      <MultiSelect label="Categoria" options={facets?.categories ?? []} selected={state.categories} onChange={(v) => set("categories", v)} />
      <MultiSelect label="Status" options={facets?.statuses ?? []} selected={state.statuses} onChange={(v) => set("statuses", v)} />
      <MultiSelect label="Conciliação" options={facets?.recon_statuses ?? []} selected={state.reconStatuses} onChange={(v) => set("reconStatuses", v)} />
      <MultiSelect
        label="Origem"
        options={(facets?.sources ?? []).map((s) => ({ value: s.id, label: `${s.name} · ${s.role_label}`, count: s.count }))}
        selected={state.sourceIds}
        onChange={(v) => set("sourceIds", v)}
      />
      {n > 0 && (
        <button
          type="button"
          onClick={() => onChange(EMPTY_FILTERS)}
          className={cx("inline-flex h-9 shrink-0 items-center gap-1 rounded-md px-2 text-sm text-muted hover:text-text")}
        >
          <X className="size-3.5" aria-hidden /> Limpar ({n})
        </button>
      )}
      {(errors.min || errors.max || errors.period) && (
        <p role="alert" className="w-full text-xs text-danger 2xl:w-auto">
          {[errors.period, errors.min && `Mínimo: ${errors.min}`, errors.max && `Máximo: ${errors.max}`].filter(Boolean).join(" · ")}
        </p>
      )}
    </div>
  );
}
