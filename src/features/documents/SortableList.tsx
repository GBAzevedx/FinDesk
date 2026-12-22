import { ArrowDown, ArrowUp, GripVertical, X } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { cx } from "@/utils/cx";
import { moveItem } from "./logic";

/**
 * Lista ordenável acessível: botões subir/descer, arrastar com o mouse e teclado
 * (Alt + seta para cima/baixo no item focado). Cada mudança é anunciada por leitor de tela.
 */
export function SortableList<T>({
  items,
  getKey,
  itemLabel,
  render,
  onChange,
  onRemove,
  label,
  sortable = true,
  dense,
}: {
  items: T[];
  getKey: (item: T) => string;
  itemLabel: (item: T) => string;
  render: (item: T, index: number) => ReactNode;
  onChange: (next: T[]) => void;
  onRemove?: (index: number) => void;
  label: string;
  sortable?: boolean;
  dense?: boolean;
}) {
  const [dragFrom, setDragFrom] = useState<number | null>(null);
  const [dragOver, setDragOver] = useState<number | null>(null);
  const [announce, setAnnounce] = useState("");
  const refs = useRef(new Map<string, HTMLLIElement>());

  const move = (from: number, to: number) => {
    if (to < 0 || to >= items.length || from === to) return;
    const item = items[from];
    if (item === undefined) return;
    onChange(moveItem(items, from, to));
    setAnnounce(`${itemLabel(item)} movido para a posição ${to + 1} de ${items.length}.`);
    const key = getKey(item);
    requestAnimationFrame(() => refs.current.get(key)?.focus());
  };

  return (
    <div>
      <p className="sr-only" aria-live="polite">
        {announce}
      </p>
      {sortable && items.length > 1 && (
        <p className="mb-2 text-xs text-muted">Arraste os itens, use os botões ou Alt + seta para cima/baixo para mudar a ordem.</p>
      )}
      <ol aria-label={label} className="flex flex-col gap-1.5">
        {items.map((item, i) => {
          const key = getKey(item);
          return (
            <li
              key={key}
              ref={(el) => {
                if (el) refs.current.set(key, el);
                else refs.current.delete(key);
              }}
              tabIndex={sortable ? 0 : -1}
              aria-label={`${i + 1}. ${itemLabel(item)}`}
              draggable={sortable}
              onDragStart={(e) => {
                setDragFrom(i);
                e.dataTransfer.effectAllowed = "move";
                e.dataTransfer.setData("text/plain", String(i));
              }}
              onDragOver={(e) => {
                if (dragFrom === null) return;
                e.preventDefault();
                setDragOver(i);
              }}
              onDragLeave={() => setDragOver((o) => (o === i ? null : o))}
              onDrop={(e) => {
                if (dragFrom === null) return;
                e.preventDefault();
                e.stopPropagation();
                move(dragFrom, i);
                setDragFrom(null);
                setDragOver(null);
              }}
              onDragEnd={() => {
                setDragFrom(null);
                setDragOver(null);
              }}
              onKeyDown={(e) => {
                if (!sortable || !e.altKey) return;
                if (e.key === "ArrowUp") {
                  e.preventDefault();
                  move(i, i - 1);
                } else if (e.key === "ArrowDown") {
                  e.preventDefault();
                  move(i, i + 1);
                }
              }}
              className={cx(
                "group flex items-center gap-2 rounded-md border bg-surface px-2 outline-none",
                dense ? "py-1" : "py-1.5",
                "focus-visible:ring-2 focus-visible:ring-[color-mix(in_srgb,var(--primary)_35%,transparent)]",
                dragOver === i && dragFrom !== i ? "border-primary bg-primary-soft" : "border-border",
                dragFrom === i && "opacity-60",
              )}
            >
              {sortable && <GripVertical className="size-4 shrink-0 cursor-grab text-subtle" aria-hidden />}
              <span className="w-6 shrink-0 text-right text-xs text-muted tabular">{i + 1}</span>
              <div className="min-w-0 flex-1">{render(item, i)}</div>
              {sortable && (
                <div className="flex shrink-0 items-center">
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label={`Mover ${itemLabel(item)} para cima`}
                    disabled={i === 0}
                    onClick={() => move(i, i - 1)}
                    icon={<ArrowUp className="size-4" aria-hidden />}
                  />
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label={`Mover ${itemLabel(item)} para baixo`}
                    disabled={i === items.length - 1}
                    onClick={() => move(i, i + 1)}
                    icon={<ArrowDown className="size-4" aria-hidden />}
                  />
                </div>
              )}
              {onRemove && (
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label={`Remover ${itemLabel(item)} da lista`}
                  onClick={() => onRemove(i)}
                  icon={<X className="size-4" aria-hidden />}
                />
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
