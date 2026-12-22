import { useLayoutEffect, useRef, useState } from "react";
import type { DashboardSummary } from "@/services/engine/types";
import { formatCents, formatDate, formatInt } from "@/utils/format";

type Point = DashboardSummary["series"][number];

const compactBrl = new Intl.NumberFormat("pt-BR", { notation: "compact", maximumFractionDigits: 1 });

const HEIGHT = 256;
const PAD = { top: 8, right: 8, bottom: 24, left: 72 };
const MAX_BAR = 28;
const RADIUS = 4;

/** Escala "redonda" para o eixo Y (1, 2 ou 5 × 10ⁿ), em centavos. Só para exibição. */
function niceTicks(max: number, count = 4): number[] {
  if (max <= 0) return [0];
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const ticks: number[] = [];
  for (let i = 0; i * step < max + step * 0.001; i++) ticks.push(i * step);
  const last = ticks[ticks.length - 1] ?? 0;
  if (last < max) ticks.push(last + step);
  return ticks;
}

/** Barra com cantos arredondados só no topo, ancorada na linha de base. */
function barPath(x: number, y: number, w: number, h: number): string {
  const r = Math.min(RADIUS, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    const ro = new ResizeObserver(([entry]) => entry && setWidth(entry.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

function BarsSvg({ series }: { series: Point[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);

  const plotW = Math.max(0, width - PAD.left - PAD.right);
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const ticks = niceTicks(Math.max(0, ...series.map((p) => p.reconciled_cents)));
  const top = (ticks[ticks.length - 1] ?? 0) || 1;
  const band = series.length ? plotW / series.length : 0;
  const barW = Math.max(1, Math.min(MAX_BAR, band - 2));
  const labelEvery = Math.max(1, Math.ceil(48 / Math.max(band, 1)));
  const y = (v: number) => PAD.top + plotH - (v / top) * plotH;

  const hovered = hover !== null ? series[hover] : undefined;
  const tipLeft = hover !== null ? PAD.left + band * hover + band / 2 : 0;

  return (
    <div ref={ref} className="relative h-64" onMouseLeave={() => setHover(null)}>
      {width > 0 && (
        <svg width={width} height={HEIGHT} className="block" aria-hidden="true">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--border)" />
              <text x={PAD.left - 8} y={y(t)} dy="0.32em" textAnchor="end" fontSize={12} fill="var(--muted)">
                {`R$ ${compactBrl.format(t / 100)}`}
              </text>
            </g>
          ))}
          <line x1={PAD.left} x2={width - PAD.right} y1={y(0)} y2={y(0)} stroke="var(--border-strong)" />
          {series.map((p, i) => {
            const x0 = PAD.left + band * i;
            const h = y(0) - y(p.reconciled_cents);
            return (
              <g key={p.date}>
                {hover === i && <rect x={x0} y={PAD.top} width={band} height={plotH} fill="var(--surface-hover)" />}
                {h > 0 && <path d={barPath(x0 + (band - barW) / 2, y(p.reconciled_cents), barW, h)} fill="var(--primary)" />}
                {i % labelEvery === 0 && (
                  <text x={x0 + band / 2} y={HEIGHT - 6} textAnchor="middle" fontSize={12} fill="var(--muted)">
                    {formatDate(p.date).slice(0, 5)}
                  </text>
                )}
                {/* Alvo de hover maior que a barra: a coluna inteira. */}
                <rect x={x0} y={PAD.top} width={band} height={plotH} fill="transparent" onMouseEnter={() => setHover(i)} />
              </g>
            );
          })}
        </svg>
      )}
      {hovered && (
        <div
          className="pointer-events-none absolute top-2 z-10 rounded-md border border-border bg-surface px-3 py-2 text-sm shadow-pop"
          style={{ left: tipLeft, transform: tipLeft > width / 2 ? "translateX(calc(-100% - 12px))" : "translateX(12px)" }}
        >
          <div className="mb-1 font-medium">{formatDate(hovered.date)}</div>
          <div className="tabular whitespace-nowrap">{formatCents(hovered.reconciled_cents)} conciliados</div>
          <div className="whitespace-nowrap text-xs text-muted tabular">
            {formatInt(hovered.reconciled)} grupos conciliados · {formatInt(hovered.divergent)} divergentes · {formatInt(hovered.open)} pendentes
          </div>
        </div>
      )}
    </div>
  );
}

/** Série única (valor conciliado por dia): uma cor, sem legenda; tooltip por barra e visão em tabela.
 *  SVG próprio (sem biblioteca de gráficos): funciona com `Object.prototype` congelado no app desktop. */
export default function DailyChart({ series }: { series: Point[] }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <div>
      <div className="mb-2 flex justify-end">
        <button type="button" aria-pressed={asTable} onClick={() => setAsTable((v) => !v)} className="text-xs text-muted underline-offset-2 hover:text-text hover:underline">
          {asTable ? "Ver gráfico" : "Ver como tabela"}
        </button>
      </div>
      {asTable ? (
        <div className="max-h-64 overflow-auto rounded-md border border-border">
          <table className="w-full text-sm">
            <caption className="sr-only">Valor conciliado por dia</caption>
            <thead className="sticky top-0 bg-surface-2 text-xs text-muted">
              <tr>
                <th className="px-3 py-2 text-left font-medium">Data</th>
                <th className="px-3 py-2 text-right font-medium">Conciliado</th>
                <th className="px-3 py-2 text-right font-medium">Divergentes</th>
                <th className="px-3 py-2 text-right font-medium">Pendentes</th>
              </tr>
            </thead>
            <tbody className="tabular">
              {series.map((p) => (
                <tr key={p.date} className="border-t border-border">
                  <td className="px-3 py-1.5">{formatDate(p.date)}</td>
                  <td className="px-3 py-1.5 text-right">{formatCents(p.reconciled_cents)}</td>
                  <td className="px-3 py-1.5 text-right">{formatInt(p.divergent)}</td>
                  <td className="px-3 py-1.5 text-right">{formatInt(p.open)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div role="img" aria-label={`Gráfico de barras do valor conciliado por dia, ${series.length} dia(s). Use “Ver como tabela” para os valores.`}>
          <BarsSvg series={series} />
        </div>
      )}
    </div>
  );
}
