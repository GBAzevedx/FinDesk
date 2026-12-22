import * as Popover from "@radix-ui/react-popover";
import { ArrowUp, FileText, GitCompareArrows, Link2, Loader2, Maximize2, Minimize2, Paperclip, Sheet, Square, Workflow, X } from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import { Tooltip } from "@/components/ui/Tooltip";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import type { Dataset, Run } from "@/services/engine/types";
import { cx } from "@/utils/cx";
import { formatInt } from "@/utils/format";

export interface ContextItem {
  kind: "dataset" | "run" | "document";
  id: number;
  label: string;
}

function ContextPicker({ onPick, open, onOpenChange, tab, onTab }: { onPick: (c: ContextItem) => void; open: boolean; onOpenChange: (o: boolean) => void; tab: "dataset" | "run"; onTab: (t: "dataset" | "run") => void }) {
  const datasets = useEngineQuery<Dataset[]>("dataset.list", open ? {} : null);
  const runs = useEngineQuery<Run[]>("recon.list", open ? {} : null);
  return (
    <Popover.Root open={open} onOpenChange={onOpenChange}>
      <Tooltip content="Vincular planilha ou conciliação">
        <Popover.Trigger asChild>
          <button type="button" className="rounded-md p-2 text-muted hover:bg-surface-hover hover:text-text" aria-label="Vincular planilha ou conciliação">
            <Link2 className="size-4" aria-hidden />
          </button>
        </Popover.Trigger>
      </Tooltip>
      <Popover.Portal>
        <Popover.Content side="top" align="start" sideOffset={6} className="z-50 w-80 rounded-lg border border-border bg-surface p-2 shadow-pop">
          <div className="mb-2 flex gap-1 rounded-md bg-surface-2 p-0.5 text-sm" role="tablist">
            {(["dataset", "run"] as const).map((t) => (
              <button
                key={t}
                type="button"
                role="tab"
                aria-selected={tab === t}
                onClick={() => onTab(t)}
                className={cx("flex-1 rounded px-2 py-1", tab === t ? "bg-surface font-medium shadow-card" : "text-muted")}
              >
                {t === "dataset" ? "Planilhas" : "Conciliações"}
              </button>
            ))}
          </div>
          <ul className="max-h-64 overflow-y-auto">
            {tab === "dataset" &&
              (datasets.data ?? []).map((d) => (
                <li key={d.id}>
                  <button
                    type="button"
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-surface-hover"
                    onClick={() => onPick({ kind: "dataset", id: d.id, label: d.name })}
                  >
                    <Sheet className="size-4 shrink-0 text-muted" aria-hidden />
                    <span className="min-w-0 flex-1 truncate">{d.name}</span>
                    <span className="text-xs text-subtle tabular-nums">{formatInt(d.row_count)} linhas</span>
                  </button>
                </li>
              ))}
            {tab === "run" &&
              (runs.data ?? []).map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-surface-hover"
                    onClick={() => onPick({ kind: "run", id: r.id, label: r.name })}
                  >
                    <GitCompareArrows className="size-4 shrink-0 text-muted" aria-hidden />
                    <span className="min-w-0 flex-1 truncate">{r.name}</span>
                    <span className="text-xs text-subtle">nº {r.id}</span>
                  </button>
                </li>
              ))}
            {tab === "dataset" && datasets.data?.length === 0 && <li className="px-2 py-4 text-center text-sm text-muted">Nenhuma planilha importada.</li>}
            {tab === "run" && runs.data?.length === 0 && <li className="px-2 py-4 text-center text-sm text-muted">Nenhuma conciliação.</li>}
          </ul>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

export function Composer({
  value,
  onChange,
  onSend,
  onStop,
  busy,
  disabled,
  context,
  onRemoveContext,
  onAddContext,
  onAttach,
  attaching,
  planMode,
  onPlanMode,
  pickerOpen,
  onPickerOpen,
  pickerTab,
  onPickerTab,
  inputRef,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  onStop: () => void;
  busy: boolean;
  disabled: boolean;
  context: ContextItem[];
  onRemoveContext: (c: ContextItem) => void;
  onAddContext: (c: ContextItem) => void;
  onAttach: () => void;
  attaching: boolean;
  planMode: boolean;
  onPlanMode: (v: boolean) => void;
  pickerOpen: boolean;
  onPickerOpen: (o: boolean) => void;
  pickerTab: "dataset" | "run";
  onPickerTab: (t: "dataset" | "run") => void;
  inputRef: React.RefObject<HTMLTextAreaElement | null>;
}) {
  const [expanded, setExpanded] = useState(false);
  const localRef = useRef<HTMLTextAreaElement | null>(null);
  const ref = inputRef ?? localRef;

  useEffect(() => {
    const el = ref.current;
    if (!el || expanded) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [value, expanded, ref]);

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (!busy && value.trim()) onSend();
    }
  };

  return (
    <div className={cx("rounded-xl border bg-surface shadow-card transition-colors", planMode ? "border-primary" : "border-border focus-within:border-border-strong")}>
      {(context.length > 0 || planMode) && (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-border px-3 py-2">
          {planMode && (
            <span className="inline-flex h-6 items-center gap-1 rounded-md bg-primary-soft px-2 text-xs font-medium text-primary">
              <Workflow className="size-3" aria-hidden />
              Planejar ação — nada é executado sem sua confirmação
            </span>
          )}
          {context.map((c) => {
            const Icon = c.kind === "dataset" ? Sheet : c.kind === "run" ? GitCompareArrows : FileText;
            return (
              <span key={`${c.kind}-${c.id}`} className="inline-flex h-6 max-w-64 items-center gap-1 rounded-md bg-surface-2 pr-1 pl-2 text-xs">
                <Icon className="size-3 shrink-0 text-muted" aria-hidden />
                <span className="truncate">{c.label}</span>
                <button type="button" className="rounded p-0.5 text-muted hover:text-text" aria-label={`Remover ${c.label}`} onClick={() => onRemoveContext(c)}>
                  <X className="size-3" aria-hidden />
                </button>
              </span>
            );
          })}
        </div>
      )}
      <textarea
        ref={ref}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKey}
        rows={1}
        maxLength={12000}
        disabled={disabled}
        placeholder={planMode ? "Descreva o que deseja fazer (ex.: procurar duplicidades na planilha de pagamentos)" : "Pergunte sobre suas planilhas, conciliações ou documentos"}
        aria-label="Mensagem para o assistente"
        className={cx(
          "block w-full resize-none bg-transparent px-4 py-3 text-base text-text placeholder:text-subtle focus:outline-none disabled:opacity-60",
          expanded ? "h-72" : "max-h-[200px] min-h-12",
        )}
      />
      <div className="flex items-center gap-1 px-2 pb-2">
        <Tooltip content="Anexar documento (PDF, TXT, CSV, XLSX)">
          <button type="button" disabled={attaching || disabled} onClick={onAttach} className="rounded-md p-2 text-muted hover:bg-surface-hover hover:text-text disabled:opacity-40" aria-label="Anexar documento">
            {attaching ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Paperclip className="size-4" aria-hidden />}
          </button>
        </Tooltip>
        <ContextPicker open={pickerOpen} onOpenChange={onPickerOpen} tab={pickerTab} onTab={onPickerTab} onPick={(c) => { onAddContext(c); onPickerOpen(false); }} />
        <Tooltip content={planMode ? "Voltar à conversa" : "Planejar uma ação com as funções do FinDesk"}>
          <button
            type="button"
            aria-pressed={planMode}
            onClick={() => onPlanMode(!planMode)}
            className={cx("rounded-md p-2 hover:bg-surface-hover", planMode ? "text-primary" : "text-muted hover:text-text")}
            aria-label="Planejar ação"
          >
            <Workflow className="size-4" aria-hidden />
          </button>
        </Tooltip>
        <Tooltip content={expanded ? "Reduzir" : "Expandir área de texto"}>
          <button type="button" onClick={() => setExpanded((x) => !x)} className="rounded-md p-2 text-muted hover:bg-surface-hover hover:text-text" aria-label={expanded ? "Reduzir área de texto" : "Expandir área de texto"}>
            {expanded ? <Minimize2 className="size-4" aria-hidden /> : <Maximize2 className="size-4" aria-hidden />}
          </button>
        </Tooltip>
        <span className="ml-auto hidden pr-2 text-xs text-subtle sm:inline">Enter envia · Shift+Enter quebra linha</span>
        {busy ? (
          <Tooltip content="Parar resposta">
            <button type="button" onClick={onStop} className="flex size-9 items-center justify-center rounded-lg bg-text text-surface hover:opacity-90" aria-label="Parar resposta">
              <Square className="size-3.5 fill-current" aria-hidden />
            </button>
          </Tooltip>
        ) : (
          <Tooltip content="Enviar">
            <button
              type="button"
              onClick={onSend}
              disabled={!value.trim() || disabled}
              className="flex size-9 items-center justify-center rounded-lg bg-primary text-primary-fg hover:bg-primary-hover disabled:opacity-40"
              aria-label="Enviar mensagem"
            >
              <ArrowUp className="size-4" aria-hidden />
            </button>
          </Tooltip>
        )}
      </div>
    </div>
  );
}
