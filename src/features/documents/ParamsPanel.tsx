import type { ReactNode } from "react";
import { Field, Input, Select } from "@/components/ui/Field";
import { DEFAULT_RULE, type RenameRule, type ToolDef, type ToolParams } from "./logic";
import { SortableList } from "./SortableList";
import type { InspectPdf, OcrStatus } from "./types";

export function Check({ checked, onChange, children, hint }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode; hint?: string }) {
  return (
    <label className="flex cursor-pointer items-start gap-2 text-sm">
      <input type="checkbox" className="mt-0.5 size-4 accent-[var(--primary)]" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>
        {children}
        {hint && <span className="block text-xs text-muted">{hint}</span>}
      </span>
    </label>
  );
}

function Radio<V extends string>({ legend, value, options, onChange }: { legend: string; value: V; options: { value: V; label: string }[]; onChange: (v: V) => void }) {
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1 text-sm font-medium">{legend}</legend>
      <div className="flex flex-wrap gap-x-4 gap-y-1.5">
        {options.map((o) => (
          <label key={o.value} className="flex cursor-pointer items-center gap-1.5 text-sm">
            <input type="radio" className="size-4 accent-[var(--primary)]" checked={value === o.value} onChange={() => onChange(o.value)} />
            {o.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

const NAME_TOOLS = new Set(["merge", "extract", "reorder", "rotate", "images_to_pdf", "text", "tables", "ocr"]);

export function ParamsPanel({
  tool,
  p,
  set,
  pdf,
  ocrStatus,
  hasFolder,
  pageError,
}: {
  tool: ToolDef;
  p: ToolParams;
  set: (patch: Partial<ToolParams>) => void;
  pdf: InspectPdf | null;
  ocrStatus: OcrStatus | null;
  hasFolder: boolean;
  pageError: string | null;
}) {
  const total = pdf?.pages ?? 0;
  const rule = p.rule;
  const setRule = (patch: Partial<RenameRule>) => set({ rule: { ...rule, ...patch } });
  const pagesHint = total ? `O PDF tem ${total} página(s). Exemplo: 1-3,5,7-9.` : "Exemplo: 1-3,5,7-9.";

  return (
    <div className="flex flex-col gap-4">
      {tool.id === "split" && (
        <>
          <Radio
            legend="Como separar"
            value={p.splitMode}
            onChange={(v) => set({ splitMode: v })}
            options={[
              { value: "ranges", label: "Por intervalos" },
              { value: "every", label: "A cada N páginas" },
              { value: "single", label: "Uma página por arquivo" },
            ]}
          />
          {p.splitMode === "ranges" && (
            <Field label="Intervalos (um arquivo por intervalo)" hint={pagesHint} error={pageError}>
              {(id, d) => <Input id={id} aria-describedby={d} aria-invalid={!!pageError} placeholder="1-3,5,7-9" value={p.ranges} onChange={(e) => set({ ranges: e.target.value })} />}
            </Field>
          )}
          {p.splitMode === "every" && (
            <Field label="Páginas por arquivo" error={pageError}>
              {(id, d) => (
                <Input id={id} aria-describedby={d} type="number" min={1} max={10000} className="max-w-40" value={p.every} onChange={(e) => set({ every: Math.max(1, Number(e.target.value) || 1) })} />
              )}
            </Field>
          )}
        </>
      )}

      {(tool.id === "extract" || tool.id === "rotate" || tool.id === "text" || tool.id === "tables") && (
        <Field
          label={tool.id === "extract" ? "Páginas a extrair (na ordem informada)" : "Páginas (deixe vazio para todas)"}
          hint={pagesHint}
          error={pageError}
        >
          {(id, d) => <Input id={id} aria-describedby={d} aria-invalid={!!pageError} placeholder={tool.id === "extract" ? "1-3,5" : "todas"} value={p.pages} onChange={(e) => set({ pages: e.target.value })} />}
        </Field>
      )}

      {tool.id === "rotate" && (
        <Field label="Rotação (sentido horário)">
          {(id, d) => (
            <Select id={id} aria-describedby={d} className="max-w-48" value={String(p.angle)} onChange={(e) => set({ angle: Number(e.target.value) as 90 | 180 | 270 })}>
              <option value="90">90°</option>
              <option value="180">180°</option>
              <option value="270">270°</option>
            </Select>
          )}
        </Field>
      )}

      {tool.id === "reorder" && pdf && total > 0 && (
        <div>
          <p className="mb-1 text-sm font-medium">Nova ordem das páginas</p>
          <SortableList
            label="Páginas do PDF"
            dense
            items={p.order}
            getKey={(n) => String(n)}
            itemLabel={(n) => `Página ${n}`}
            onChange={(order) => set({ order })}
            render={(n) => {
              const row = pdf.page_rows?.[n - 1];
              return (
                <div className="flex min-w-0 items-baseline gap-2">
                  <span className="shrink-0 text-sm font-medium whitespace-nowrap">Página {n}</span>
                  <span className="truncate text-xs text-muted">{row?.excerpt || (row?.has_text === false ? "sem texto selecionável" : "")}</span>
                  {row?.rotation ? <span className="shrink-0 text-xs text-muted">{row.rotation}°</span> : null}
                </div>
              );
            }}
          />
        </div>
      )}

      {tool.id === "images_to_pdf" && (
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Tamanho da página">
            {(id, d) => (
              <Select id={id} aria-describedby={d} value={p.pageSize} onChange={(e) => set({ pageSize: e.target.value as ToolParams["pageSize"] })}>
                <option value="a4">A4</option>
                <option value="letter">Carta</option>
                <option value="fit">Ajustar à imagem</option>
              </Select>
            )}
          </Field>
          <Field label="Orientação" hint="Automática: paisagem para imagens largas.">
            {(id, d) => (
              <Select id={id} aria-describedby={d} value={p.orientation} disabled={p.pageSize === "fit"} onChange={(e) => set({ orientation: e.target.value as ToolParams["orientation"] })}>
                <option value="auto">Automática</option>
                <option value="portrait">Retrato</option>
                <option value="landscape">Paisagem</option>
              </Select>
            )}
          </Field>
          <Field label="Margem (mm)">
            {(id, d) => (
              <Input id={id} aria-describedby={d} type="number" min={0} max={50} value={p.marginMm} onChange={(e) => set({ marginMm: Math.min(50, Math.max(0, Number(e.target.value) || 0)) })} />
            )}
          </Field>
        </div>
      )}

      {tool.id === "ocr" && (
        <Field label="Idioma do texto" hint={ocrStatus?.available && !ocrStatus.has_portuguese ? "O idioma português (por) não foi encontrado no Tesseract instalado." : undefined}>
          {(id, d) => (
            <Select id={id} aria-describedby={d} className="max-w-60" value={p.lang} onChange={(e) => set({ lang: e.target.value as ToolParams["lang"] })}>
              <option value="por">Português</option>
              <option value="eng">Inglês</option>
              <option value="por+eng">Português e inglês</option>
            </Select>
          )}
        </Field>
      )}

      {tool.id === "text" && (
        <Check checked={p.pageMarkers} onChange={(v) => set({ pageMarkers: v })} hint="Insere “===== Página N =====” antes do texto de cada página no TXT.">
          Marcar o início de cada página
        </Check>
      )}

      {tool.id === "tables" && (
        <Field label="Formato de exportação">
          {(id, d) => (
            <Select id={id} aria-describedby={d} className="max-w-60" value={p.tableFormat} onChange={(e) => set({ tableFormat: e.target.value as "csv" | "xlsx" })}>
              <option value="xlsx">Excel (XLSX, uma aba por tabela)</option>
              <option value="csv">CSV (um arquivo por tabela)</option>
            </Select>
          )}
        </Field>
      )}

      {tool.id === "rename" && (
        <div className="flex flex-col gap-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Prefixo">{(id, d) => <Input id={id} aria-describedby={d} maxLength={60} value={rule.prefix} onChange={(e) => setRule({ prefix: e.target.value })} />}</Field>
            <Field label="Sufixo">{(id, d) => <Input id={id} aria-describedby={d} maxLength={60} value={rule.suffix} onChange={(e) => setRule({ suffix: e.target.value })} />}</Field>
            <Field label="Substituir o texto">{(id, d) => <Input id={id} aria-describedby={d} maxLength={100} value={rule.find} onChange={(e) => setRule({ find: e.target.value })} />}</Field>
            <Field label="Por">{(id, d) => <Input id={id} aria-describedby={d} maxLength={100} value={rule.replace} disabled={!rule.find} onChange={(e) => setRule({ replace: e.target.value })} />}</Field>
          </div>
          <Check checked={!rule.case_sensitive} onChange={(v) => setRule({ case_sensitive: !v })}>
            Ignorar maiúsculas e minúsculas na substituição
          </Check>
          <div className="grid gap-4 sm:grid-cols-4">
            <div className="sm:col-span-4">
              <Check checked={rule.numbering} onChange={(v) => setRule({ numbering: v })} hint="A numeração segue a ordem da lista.">
                Numerar as cópias
              </Check>
            </div>
            {rule.numbering && (
              <>
                <Field label="Começar em">
                  {(id, d) => <Input id={id} aria-describedby={d} type="number" min={0} value={rule.start} onChange={(e) => setRule({ start: Math.max(0, Number(e.target.value) || 0) })} />}
                </Field>
                <Field label="Dígitos">
                  {(id, d) => <Input id={id} aria-describedby={d} type="number" min={1} max={6} value={rule.digits} onChange={(e) => setRule({ digits: Math.min(6, Math.max(1, Number(e.target.value) || 1)) })} />}
                </Field>
                <Field label="Posição do número">
                  {(id, d) => (
                    <Select id={id} aria-describedby={d} value={rule.number_position} onChange={(e) => setRule({ number_position: e.target.value as "prefix" | "suffix" })}>
                      <option value="prefix">Antes do nome</option>
                      <option value="suffix">Depois do nome</option>
                    </Select>
                  )}
                </Field>
              </>
            )}
          </div>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Incluir data">
              {(id, d) => (
                <Select id={id} aria-describedby={d} value={rule.date} onChange={(e) => setRule({ date: e.target.value as RenameRule["date"] })}>
                  <option value="none">Não incluir</option>
                  <option value="modified">Data de modificação do arquivo</option>
                  <option value="today">Data de hoje</option>
                </Select>
              )}
            </Field>
            {rule.date !== "none" && (
              <>
                <Field label="Formato da data">
                  {(id, d) => (
                    <Select id={id} aria-describedby={d} value={rule.date_format} onChange={(e) => setRule({ date_format: e.target.value as RenameRule["date_format"] })}>
                      <option value="yyyy-mm-dd">aaaa-mm-dd</option>
                      <option value="yyyymmdd">aaaammdd</option>
                      <option value="dd-mm-yyyy">dd-mm-aaaa</option>
                    </Select>
                  )}
                </Field>
                <Field label="Posição da data">
                  {(id, d) => (
                    <Select id={id} aria-describedby={d} value={rule.date_position} onChange={(e) => setRule({ date_position: e.target.value as "prefix" | "suffix" })}>
                      <option value="prefix">Antes do nome</option>
                      <option value="suffix">Depois do nome</option>
                    </Select>
                  )}
                </Field>
              </>
            )}
          </div>
          <div className="flex flex-wrap items-end gap-4">
            <Field label="Separador" className="w-48">
              {(id, d) => (
                <Select id={id} aria-describedby={d} value={rule.separator} onChange={(e) => setRule({ separator: e.target.value as RenameRule["separator"] })}>
                  <option value="_">Sublinhado (_)</option>
                  <option value="-">Hífen (-)</option>
                  <option value=" ">Espaço</option>
                  <option value="">Nenhum</option>
                </Select>
              )}
            </Field>
            <Check checked={rule.lowercase_extension} onChange={(v) => setRule({ lowercase_extension: v })}>
              Extensão em minúsculas
            </Check>
            <button type="button" className="text-sm text-primary hover:underline" onClick={() => set({ rule: DEFAULT_RULE })}>
              Limpar regras
            </button>
          </div>
        </div>
      )}

      {tool.id === "organize" && (
        <div className="flex flex-col gap-4">
          <Radio
            legend="Organizar por"
            value={p.orgMode}
            onChange={(v) => set({ orgMode: v })}
            options={[
              { value: "category", label: "Tipo de arquivo (PDFs, Imagens, Planilhas…)" },
              { value: "date", label: "Data (ano/mês)" },
            ]}
          />
          {p.orgMode === "date" && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field
                label="Origem da data"
                hint={p.dateSource === "name" ? "Aceita aaaa-mm-dd, aaaammdd e dd-mm-aaaa. Ano com 2 dígitos é ambíguo e vai para “Sem data no nome”." : undefined}
              >
                {(id, d) => (
                  <Select id={id} aria-describedby={d} value={p.dateSource} onChange={(e) => set({ dateSource: e.target.value as "modified" | "name" })}>
                    <option value="modified">Data de modificação</option>
                    <option value="name">Data escrita no nome do arquivo</option>
                  </Select>
                )}
              </Field>
              <Field label="Subpastas">
                {(id, d) => (
                  <Select id={id} aria-describedby={d} value={p.granularity} onChange={(e) => set({ granularity: e.target.value as "year" | "month" })}>
                    <option value="month">Ano e mês (2024/03 - Março)</option>
                    <option value="year">Somente ano (2024)</option>
                  </Select>
                )}
              </Field>
            </div>
          )}
        </div>
      )}

      {tool.folder && hasFolder && (
        <Check checked={p.recursive} onChange={(v) => set({ recursive: v })} hint="Links simbólicos e pontos de nova análise nunca são seguidos.">
          Incluir subpastas
        </Check>
      )}

      {NAME_TOOLS.has(tool.id) && (
        <Field label="Nome do arquivo gerado (opcional)" hint="Se já existir, o FinDesk acrescenta um número — nada é sobrescrito." className="max-w-md">
          {(id, d) => <Input id={id} aria-describedby={d} maxLength={150} placeholder="Nome automático" value={p.name} onChange={(e) => set({ name: e.target.value })} />}
        </Field>
      )}
    </div>
  );
}
