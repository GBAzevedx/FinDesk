import { cx } from "@/utils/cx";

const MONTHS = Array.from({ length: 12 }, (_, i) => new Intl.DateTimeFormat("pt-BR", { month: "long" }).format(new Date(2024, i, 1)));

/**
 * Mês de referência no formato `AAAA-MM`, sempre em português.
 * O `<input type="month">` nativo segue o idioma do navegador e mostrava, por exemplo, "December 2026".
 */
export function MonthInput({
  value,
  onChange,
  id,
  "aria-label": ariaLabel,
  "aria-describedby": describedBy,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  id?: string;
  "aria-label"?: string;
  "aria-describedby"?: string;
  className?: string;
}) {
  const ok = /^\d{4}-\d{2}$/.test(value);
  const year = ok ? Number(value.slice(0, 4)) : new Date().getFullYear();
  const month = ok ? Number(value.slice(5, 7)) : new Date().getMonth() + 1;
  const years = Array.from({ length: 21 }, (_, i) => year - 10 + i);
  const emit = (y: number, m: number) => onChange(`${y}-${String(m).padStart(2, "0")}`);
  const sel = "h-8 rounded-md border border-border bg-surface px-2 text-sm text-text focus-visible:outline-2 focus-visible:outline-primary";
  return (
    <span role="group" aria-label={ariaLabel} aria-describedby={describedBy} className={cx("inline-flex items-center gap-1", className)}>
      <select id={id} aria-label="Mês" className={cx(sel, "capitalize")} value={month} onChange={(e) => emit(year, Number(e.target.value))}>
        {MONTHS.map((name, i) => (
          <option key={name} value={i + 1}>
            {name}
          </option>
        ))}
      </select>
      <select aria-label="Ano" className={cx(sel, "tabular-nums")} value={year} onChange={(e) => emit(Number(e.target.value), month)}>
        {years.map((y) => (
          <option key={y} value={y}>
            {y}
          </option>
        ))}
      </select>
    </span>
  );
}
