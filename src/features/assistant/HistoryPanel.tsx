import { Check, MessageSquare, Pencil, Plus, Search, Trash2, X } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Input } from "@/components/ui/Field";
import { Skeleton } from "@/components/ui/States";
import { cx } from "@/utils/cx";
import { formatRelative } from "@/utils/format";
import type { AIConversationSummary } from "./api";

export function HistoryPanel({
  items,
  loading,
  activeId,
  search,
  onSearch,
  onSelect,
  onNew,
  onRename,
  onDelete,
  saving,
}: {
  items: AIConversationSummary[];
  loading: boolean;
  activeId: number | null;
  search: string;
  onSearch: (s: string) => void;
  onSelect: (id: number) => void;
  onNew: () => void;
  onRename: (id: number, title: string) => Promise<void>;
  onDelete: (id: number) => Promise<void>;
  saving: boolean;
}) {
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [confirm, setConfirm] = useState<AIConversationSummary | null>(null);

  return (
    <aside className="flex h-full w-64 shrink-0 flex-col border-r border-border bg-surface" aria-label="Histórico de conversas">
      <div className="flex flex-col gap-2 border-b border-border p-3">
        <Button variant="primary" size="sm" icon={<Plus className="size-4" />} onClick={onNew}>
          Nova conversa
        </Button>
        <div className="relative">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-subtle" aria-hidden />
          <Input value={search} onChange={(e) => onSearch(e.target.value)} placeholder="Buscar conversas" aria-label="Buscar conversas" className="h-8 pl-8 text-sm" />
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {!saving && (
          <p className="mb-2 rounded-md bg-surface-2 px-2.5 py-2 text-xs text-muted">O histórico está desligado: as conversas não são salvas.</p>
        )}
        {loading && items.length === 0 ? (
          <div className="flex flex-col gap-2 p-1">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-9" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <p className="px-2 py-6 text-center text-sm text-muted">{search ? "Nenhuma conversa encontrada." : "Nenhuma conversa ainda."}</p>
        ) : (
          <ul className="flex flex-col gap-0.5">
            {items.map((c) => (
              <li key={c.id} className="group relative">
                {editing === c.id ? (
                  <form
                    className="flex items-center gap-1 p-1"
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (draft.trim()) void onRename(c.id, draft.trim()).then(() => setEditing(null));
                    }}
                  >
                    <Input autoFocus value={draft} maxLength={80} onChange={(e) => setDraft(e.target.value)} className="h-7 text-sm" aria-label="Novo título" onKeyDown={(e) => e.key === "Escape" && setEditing(null)} />
                    <button type="submit" className="rounded p-1 text-muted hover:text-text" aria-label="Salvar título">
                      <Check className="size-4" />
                    </button>
                    <button type="button" className="rounded p-1 text-muted hover:text-text" aria-label="Cancelar" onClick={() => setEditing(null)}>
                      <X className="size-4" />
                    </button>
                  </form>
                ) : (
                  <button
                    type="button"
                    onClick={() => onSelect(c.id)}
                    aria-current={activeId === c.id ? "true" : undefined}
                    className={cx(
                      "flex w-full items-start gap-2 rounded-md px-2.5 py-2 pr-14 text-left text-sm",
                      activeId === c.id ? "bg-primary-soft text-text" : "text-muted hover:bg-surface-hover hover:text-text",
                    )}
                  >
                    <MessageSquare className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                    <span className="min-w-0">
                      <span className="block truncate font-medium text-text">{c.title}</span>
                      <span className="block text-xs text-subtle">{formatRelative(c.updated_at)}</span>
                    </span>
                  </button>
                )}
                {editing !== c.id && (
                  <div className="absolute top-1.5 right-1 hidden gap-0.5 group-focus-within:flex group-hover:flex">
                    <button
                      type="button"
                      className="rounded p-1 text-muted hover:bg-surface hover:text-text"
                      aria-label={`Renomear “${c.title}”`}
                      onClick={() => {
                        setDraft(c.title);
                        setEditing(c.id);
                      }}
                    >
                      <Pencil className="size-3.5" />
                    </button>
                    <button type="button" className="rounded p-1 text-muted hover:bg-surface hover:text-danger" aria-label={`Excluir “${c.title}”`} onClick={() => setConfirm(c)}>
                      <Trash2 className="size-3.5" />
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      <Dialog
        open={confirm !== null}
        onOpenChange={(o) => !o && setConfirm(null)}
        size="sm"
        title="Excluir conversa?"
        description={confirm ? `“${confirm.title}” será apagada deste computador.` : undefined}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirm(null)}>
              Cancelar
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                const c = confirm;
                setConfirm(null);
                if (c) void onDelete(c.id);
              }}
            >
              Excluir
            </Button>
          </>
        }
      >
        <p className="text-base text-muted">A exclusão é definitiva. Planilhas, conciliações e documentos não são afetados.</p>
      </Dialog>
    </aside>
  );
}
