import { AlertTriangle, ArrowRight, Copy, FlaskConical } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Textarea } from "@/components/ui/Field";
import { formatBytes, formatInt } from "@/utils/format";
import { Check } from "./ParamsPanel";
import type { DuplicatesResult, OcrResult, OrganizeRow, PlanResult, RenameRow, TablesResult, TextResult } from "./types";

export function Warnings({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return (
    <ul className="flex flex-col gap-1.5" aria-label="Avisos">
      {items.map((w, i) => (
        <li key={i} className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2 text-sm text-warning">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>{w}</span>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ texto

export function TextReview({ data }: { data: TextResult }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        {formatInt(data.pages.length)} página(s) · {formatInt(data.total_chars)} caracteres
        {data.pages_without_text > 0 && ` · ${formatInt(data.pages_without_text)} sem texto`}
      </p>
      {data.note && <Warnings items={[data.note]} />}
      {data.truncated && <Warnings items={["A prévia mostra só o início do texto. O arquivo TXT exportado contém o texto completo das páginas escolhidas."]} />}
      <div className="flex max-h-[480px] flex-col gap-3 overflow-auto rounded-md border border-border bg-surface-2 p-3" tabIndex={0} aria-label="Texto extraído">
        {data.pages.map((pg) => (
          <section key={pg.n} aria-label={`Página ${pg.n}`}>
            <h4 className="mb-1 text-xs font-semibold text-muted uppercase">Página {pg.n}</h4>
            {pg.text ? (
              <pre className="font-sans text-sm break-words whitespace-pre-wrap">{pg.text}</pre>
            ) : (
              <p className="text-sm text-subtle italic">Sem texto selecionável.</p>
            )}
          </section>
        ))}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ tabelas

export function TablesReview({ data, selected, onSelected }: { data: TablesResult; selected: number[] | null; onSelected: (s: number[] | null) => void }) {
  const chosen = new Set(selected ?? data.tables.map((t) => t.index));
  const toggle = (i: number, on: boolean) => {
    const next = new Set(chosen);
    if (on) next.add(i);
    else next.delete(i);
    onSelected(next.size === data.tables.length ? null : [...next].sort((a, b) => a - b));
  };
  return (
    <div className="flex flex-col gap-3">
      <p className="flex flex-wrap items-center gap-2 text-sm text-muted">
        <Badge tone="info" icon={<FlaskConical className="size-3.5" aria-hidden />}>
          Experimental
        </Badge>
        Detecção por colunas alinhadas no texto. Confira cada tabela: os valores ficam como texto, sem conversão de números ou datas.
      </p>
      {data.truncated && <Warnings items={["Há tabelas ou linhas demais para mostrar todas aqui; a prévia foi limitada."]} />}
      {data.tables.length === 0 ? (
        <p className="rounded-md bg-surface-2 px-3 py-6 text-center text-sm text-muted">Nenhuma tabela encontrada nas {formatInt(data.pages_scanned)} página(s) analisadas.</p>
      ) : (
        data.tables.map((t) => (
          <section key={t.index} className="rounded-md border border-border">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-3 py-2">
              <Check checked={chosen.has(t.index)} onChange={(v) => toggle(t.index, v)}>
                Tabela {t.index + 1} · página {t.page} · {t.columns} colunas · {formatInt(t.rows.length)} linhas
              </Check>
              {t.irregular_rows > 0 && <Badge tone="warning">{formatInt(t.irregular_rows)} linha(s) irregulares</Badge>}
            </div>
            <div className="max-h-72 overflow-auto">
              <table className="w-full text-sm">
                <tbody>
                  {t.rows.map((row, r) => (
                    <tr key={r} className="border-t border-border first:border-t-0">
                      {row.map((cell, c) => (
                        <td key={c} className="px-3 py-1.5 whitespace-nowrap tabular">
                          {cell}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {t.preview_truncated && <p className="border-t border-border px-3 py-1.5 text-xs text-muted">Prévia limitada; a exportação inclui todas as linhas.</p>}
          </section>
        ))
      )}
    </div>
  );
}

// ------------------------------------------------------------------ OCR

export function OcrReview({ data, text, onText }: { data: OcrResult; text: string; onText: (t: string) => void }) {
  return (
    <div className="flex flex-col gap-2">
      <Warnings items={["Texto obtido por OCR: o reconhecimento pode errar letras e números. Revise e corrija antes de salvar."]} />
      <label className="text-sm font-medium" htmlFor="ocr-text">
        Texto reconhecido ({formatInt(data.chars)} caracteres) — pode ser editado
      </label>
      <Textarea id="ocr-text" className="min-h-72 font-mono text-sm" value={text} onChange={(e) => onText(e.target.value)} />
    </div>
  );
}

// ------------------------------------------------------------------ planos

const RENAME_TONE: Record<RenameRow["status"], Tone> = { ok: "success", same: "neutral", conflict: "warning", exists: "warning", invalid: "danger" };
const RENAME_LABEL: Record<RenameRow["status"], string> = { ok: "Pronto", same: "Mesmo nome", conflict: "Conflito", exists: "Já existe", invalid: "Ignorado" };

export function SourceNotes({ data }: { data: PlanResult<unknown> | DuplicatesResult }) {
  return <Warnings items={data.warnings} />;
}

export function RenamePlan({ data }: { data: PlanResult<RenameRow> }) {
  const counts = useMemo(() => data.plan.reduce<Record<string, number>>((acc, r) => ({ ...acc, [r.status]: (acc[r.status] ?? 0) + 1 }), {}), [data]);
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        {formatInt(data.plan.length)} arquivo(s) · cópias com novos nomes na pasta de saída · originais intactos
        {(counts.conflict ?? 0) + (counts.exists ?? 0) > 0 && ` · ${formatInt((counts.conflict ?? 0) + (counts.exists ?? 0))} conflito(s) recebem número`}
      </p>
      <SourceNotes data={data} />
      <PlanTable
        head={["Nome atual", "", "Nome da cópia", "Situação"]}
        rows={data.plan.map((r) => [
          <span className="block max-w-[280px] truncate" title={r.old}>{r.old}</span>,
          <ArrowRight className="size-4 text-subtle" aria-label="vira" />,
          <span className="block max-w-[280px] truncate font-medium" title={r.new}>{r.new || "—"}</span>,
          <span title={r.message}>
            <Badge tone={RENAME_TONE[r.status]}>{RENAME_LABEL[r.status]}</Badge>
          </span>,
        ])}
      />
    </div>
  );
}

export function OrganizePlan({ data }: { data: PlanResult<OrganizeRow> }) {
  const folders = useMemo(() => {
    const m = new Map<string, number>();
    for (const r of data.plan) m.set(r.folder, (m.get(r.folder) ?? 0) + 1);
    return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0], "pt-BR"));
  }, [data]);
  const [showAll, setShowAll] = useState(false);
  const rows = showAll ? data.plan : data.plan.slice(0, 200);
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        {formatInt(data.plan.length)} arquivo(s) serão copiados para {formatInt(folders.length)} subpasta(s) da pasta de saída. Nada é movido.
      </p>
      <SourceNotes data={data} />
      <ul className="flex flex-wrap gap-1.5" aria-label="Subpastas">
        {folders.map(([f, n]) => (
          <li key={f}>
            <Badge tone="primary">
              {f} · {formatInt(n)}
            </Badge>
          </li>
        ))}
      </ul>
      <PlanTable
        head={["Arquivo", "Subpasta", "Critério"]}
        rows={rows.map((r) => [
          <span className="block max-w-[320px] truncate" title={r.source}>{r.source}</span>,
          <span className="whitespace-nowrap">{r.folder}</span>,
          <span className="text-muted">{r.origin}</span>,
        ])}
      />
      {data.plan.length > rows.length && (
        <button type="button" className="self-start text-sm text-primary hover:underline" onClick={() => setShowAll(true)}>
          Mostrar todos os {formatInt(data.plan.length)} arquivos
        </button>
      )}
    </div>
  );
}

function PlanTable({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="max-h-[420px] overflow-auto rounded-md border border-border">
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-surface-2 text-xs text-muted">
          <tr>
            {head.map((h, i) => (
              <th key={i} className="px-3 py-2 text-left font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((cells, r) => (
            <tr key={r} className="border-t border-border">
              {cells.map((c, i) => (
                <td key={i} className="px-3 py-1.5 align-middle">
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------ duplicados

export function DuplicatesView({ data }: { data: DuplicatesResult }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        {formatInt(data.scanned)} arquivo(s) analisados · {formatInt(data.groups.length)} grupo(s) de duplicados · {formatInt(data.duplicate_files)} cópia(s) extras ·{" "}
        {formatBytes(data.wasted_bytes)} ocupados por cópias. Nada foi apagado.
      </p>
      <SourceNotes data={data} />
      {data.groups.length === 0 ? (
        <p className="rounded-md bg-surface-2 px-3 py-6 text-center text-sm text-muted">Nenhum arquivo duplicado encontrado.</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {data.groups.map((g) => (
            <li key={g.sha256} className="rounded-md border border-border">
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2 text-sm">
                <Copy className="size-4 text-muted" aria-hidden />
                <span className="font-medium">{formatInt(g.files.length)} arquivos idênticos</span>
                <span className="text-muted tabular">· {formatBytes(g.size)} cada</span>
                <code className="ml-auto truncate text-xs text-subtle" title={`sha256 ${g.sha256}`}>
                  sha256 {g.sha256.slice(0, 16)}…
                </code>
              </div>
              <ul className="px-3 py-1.5">
                {g.files.map((f) => (
                  <li key={f.rel} className="truncate py-0.5 text-sm" title={f.rel}>
                    {f.rel}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
