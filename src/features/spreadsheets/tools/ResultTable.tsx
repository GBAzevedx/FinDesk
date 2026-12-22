import { type Column, VirtualTable } from "@/components/data/VirtualTable";
import { EmptyState } from "@/components/ui/States";
import { cx } from "@/utils/cx";

const NUMERIC = new Set(["money", "percent", "number", "integer"]);

/** Largura pelo conteúdo (cabeçalho + amostra), limitada; o excedente vira tooltip. */
function widthOf(header: string, rows: string[][], i: number): number {
  const longest = Math.max(header.length, ...rows.slice(0, 200).map((r) => (r[i] ?? "").length));
  return Math.min(320, Math.max(90, 28 + 7.5 * longest));
}

type Row = { i: number; cells: string[] };

/** Tabela de amostra (prévia/resultado): cabeçalho fixo, valores à direita com algarismos tabulares. */
export function ResultTable({
  columns,
  rows,
  types = {},
  ariaLabel,
  height = 320,
  emptyTitle = "Nenhuma linha",
}: {
  columns: string[];
  rows: string[][];
  types?: Record<string, string>;
  ariaLabel: string;
  height?: number | string;
  emptyTitle?: string;
}) {
  const data: Row[] = rows.map((cells, i) => ({ i, cells }));
  const cols: Column<Row>[] = [
    { key: "#", header: "#", width: 52, align: "right", render: (r) => <span className="text-subtle tabular">{r.i + 1}</span> },
    ...columns.map((c, i): Column<Row> => {
      const t = types[c];
      const numeric = t ? NUMERIC.has(t) : false;
      return {
        key: `c${i}`,
        header: c,
        width: widthOf(c, rows, i),
        align: numeric ? "right" : "left",
        render: (r) => {
          const v = r.cells[i] ?? "";
          return v === "" ? <span className="text-subtle">—</span> : <span className={cx("truncate whitespace-nowrap", (numeric || t === "date") && "tabular")}>{v}</span>;
        },
        title: (r) => r.cells[i] || undefined,
      };
    }),
  ];
  return (
    <VirtualTable
      ariaLabel={ariaLabel}
      columns={cols}
      rows={data}
      rowKey={(r) => r.i}
      rowHeight={34}
      height={rows.length === 0 ? 120 : typeof height === "number" ? Math.min(height, rows.length * 34 + 40) : height}
      empty={<EmptyState title={emptyTitle} className="py-6" />}
    />
  );
}
