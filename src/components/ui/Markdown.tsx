import { Check, Copy } from "lucide-react";
import { Fragment, type ReactNode, useState } from "react";
import { cx } from "@/utils/cx";

/**
 * Markdown seguro para respostas do assistente.
 *
 * Gera apenas elementos React (nunca HTML bruto): sem `dangerouslySetInnerHTML`,
 * sem imagens, sem iframes e sem links clicáveis — URLs aparecem como texto, para
 * que nenhuma resposta do modelo carregue recursos remotos ou abra páginas.
 * Suporta: títulos, parágrafos, listas (2 níveis), tabelas, citações, blocos de
 * código (com botão copiar), separadores, **negrito**, *itálico*, `código`, ~~riscado~~.
 */

type Block =
  | { t: "h"; level: number; text: string }
  | { t: "p"; text: string }
  | { t: "code"; lang: string; text: string }
  | { t: "list"; ordered: boolean; start: number; items: { text: string; sub: string[] }[] }
  | { t: "table"; head: string[]; rows: string[][]; align: ("left" | "right" | "center")[] }
  | { t: "quote"; text: string }
  | { t: "hr" };

const LIST_RE = /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/;

function splitRow(line: string): string[] {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  return s.split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
}

export function parseBlocks(src: string): Block[] {
  const lines = src.replace(/\r\n?/g, "\n").split("\n");
  const out: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    const trimmed = line.trim();
    if (!trimmed) {
      i++;
      continue;
    }
    const fence = /^(`{3,}|~{3,})\s*([\w+#.-]*)/.exec(trimmed);
    if (fence) {
      const marker = fence[1] ?? "```";
      const body: string[] = [];
      i++;
      while (i < lines.length && !(lines[i] ?? "").trim().startsWith(marker)) body.push(lines[i++] ?? "");
      i++; // fecha (ou fim do texto durante o streaming)
      out.push({ t: "code", lang: fence[2] ?? "", text: body.join("\n") });
      continue;
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(trimmed);
    if (h) {
      out.push({ t: "h", level: (h[1] ?? "#").length, text: (h[2] ?? "").replace(/\s#+$/, "") });
      i++;
      continue;
    }
    if (/^([-*_])(\s*\1){2,}$/.test(trimmed)) {
      out.push({ t: "hr" });
      i++;
      continue;
    }
    const next = (lines[i + 1] ?? "").trim();
    if (trimmed.includes("|") && /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$/.test(next)) {
      const head = splitRow(trimmed);
      const align = splitRow(next).map((c) => (c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : "left") as "left" | "right" | "center");
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && (lines[i] ?? "").includes("|") && (lines[i] ?? "").trim()) rows.push(splitRow(lines[i++] ?? ""));
      out.push({ t: "table", head, rows, align });
      continue;
    }
    if (trimmed.startsWith(">")) {
      const body: string[] = [];
      while (i < lines.length && (lines[i] ?? "").trim().startsWith(">")) body.push((lines[i++] ?? "").trim().replace(/^>\s?/, ""));
      out.push({ t: "quote", text: body.join("\n") });
      continue;
    }
    const li = LIST_RE.exec(line);
    if (li) {
      const ordered = /\d/.test(li[2] ?? "");
      const baseIndent = (li[1] ?? "").length;
      const items: { text: string; sub: string[] }[] = [];
      while (i < lines.length) {
        const m = LIST_RE.exec(lines[i] ?? "");
        if (!m) {
          const cont = lines[i] ?? "";
          // Lista "solta": linhas em branco entre itens não encerram a lista (senão cada
          // item numerado viraria uma lista nova começando em 1).
          if (!cont.trim() && items.length) {
            let j = i + 1;
            while (j < lines.length && !(lines[j] ?? "").trim()) j++;
            const nm = LIST_RE.exec(lines[j] ?? "");
            if (nm && ((nm[1] ?? "").length > baseIndent || /\d/.test(nm[2] ?? "") === ordered)) {
              i = j;
              continue;
            }
            break;
          }
          if (cont.trim() && /^\s{2,}/.test(cont) && items.length) {
            const last = items[items.length - 1]!;
            last.text += " " + cont.trim();
            i++;
            continue;
          }
          break;
        }
        if ((m[1] ?? "").length > baseIndent && items.length) items[items.length - 1]!.sub.push(m[3] ?? "");
        else items.push({ text: m[3] ?? "", sub: [] });
        i++;
      }
      out.push({ t: "list", ordered, start: ordered ? Number.parseInt(li[2] ?? "1", 10) || 1 : 1, items });
      continue;
    }
    const para: string[] = [];
    while (i < lines.length) {
      const l = lines[i] ?? "";
      const tl = l.trim();
      if (!tl || /^(#{1,6}\s|```|~~~|>)/.test(tl) || LIST_RE.test(l) || (tl.includes("|") && /^\|?\s*:?-{2,}/.test((lines[i + 1] ?? "").trim()))) break;
      para.push(tl);
      i++;
    }
    if (para.length) out.push({ t: "p", text: para.join("\n") });
    else i++;
  }
  return out;
}

const INLINE = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*|__[^_\n]+__)|(~~[^~\n]+~~)|(\*[^*\s\n][^*\n]*\*|(?<![\w])_[^_\s\n][^_\n]*_(?![\w]))|(\[[^\]\n]+\]\([^)\s]+\))/g;

export function renderInline(text: string, keyPrefix = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const m of text.matchAll(INLINE)) {
    const idx = m.index ?? 0;
    if (idx > last) out.push(...withBreaks(text.slice(last, idx), `${keyPrefix}t${n}`));
    const tok = m[0];
    const key = `${keyPrefix}-${n++}`;
    if (m[1]) out.push(<code key={key} className="rounded bg-surface-2 px-1 py-0.5 font-mono text-[0.92em]">{tok.slice(1, -1)}</code>);
    else if (m[2]) out.push(<strong key={key} className="font-semibold">{renderInline(tok.slice(2, -2), key)}</strong>);
    else if (m[3]) out.push(<del key={key}>{renderInline(tok.slice(2, -2), key)}</del>);
    else if (m[4]) out.push(<em key={key}>{renderInline(tok.slice(1, -1), key)}</em>);
    else if (m[5]) {
      // Link: só texto. A URL aparece entre parênteses e não é clicável.
      const lm = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(tok);
      out.push(
        <span key={key}>
          {renderInline(lm?.[1] ?? tok, key)}
          <span className="text-muted"> ({lm?.[2]})</span>
        </span>,
      );
    }
    last = idx + tok.length;
  }
  if (last < text.length) out.push(...withBreaks(text.slice(last), `${keyPrefix}t${n}`));
  return out;
}

function withBreaks(text: string, key: string): ReactNode[] {
  const parts = text.split("\n");
  return parts.map((p, i) => (
    <Fragment key={`${key}-${i}`}>
      {p}
      {i < parts.length - 1 && <br />}
    </Fragment>
  ));
}

function CodeBlock({ lang, text }: { lang: string; text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="group relative my-2 overflow-hidden rounded-lg border border-border bg-surface-2">
      <div className="flex items-center justify-between border-b border-border px-3 py-1 text-xs text-muted">
        <span>{lang || "texto"}</span>
        <button
          type="button"
          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-surface-hover hover:text-text"
          onClick={() => {
            void navigator.clipboard?.writeText(text).then(() => {
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            });
          }}
          aria-label="Copiar código"
        >
          {copied ? <Check className="size-3.5" aria-hidden /> : <Copy className="size-3.5" aria-hidden />}
          {copied ? "Copiado" : "Copiar"}
        </button>
      </div>
      <pre className="overflow-x-auto p-3 font-mono text-sm leading-relaxed">
        <code>{text}</code>
      </pre>
    </div>
  );
}

export function Markdown({ text, className }: { text: string; className?: string }) {
  const blocks = parseBlocks(text);
  return (
    <div className={cx("flex min-w-0 flex-col gap-2 text-base leading-relaxed break-words", className)}>
      {blocks.map((b, i) => {
        const k = `b${i}`;
        switch (b.t) {
          case "h": {
            const size = b.level <= 1 ? "text-lg" : b.level === 2 ? "text-md" : "text-base";
            return (
              <p key={k} role="heading" aria-level={Math.min(6, b.level + 2)} className={cx("mt-1 font-semibold", size)}>
                {renderInline(b.text, k)}
              </p>
            );
          }
          case "p":
            return <p key={k}>{renderInline(b.text, k)}</p>;
          case "code":
            return <CodeBlock key={k} lang={b.lang} text={b.text} />;
          case "hr":
            return <hr key={k} className="my-1 border-border" />;
          case "quote":
            return (
              <blockquote key={k} className="border-l-2 border-border-strong pl-3 text-muted">
                {renderInline(b.text, k)}
              </blockquote>
            );
          case "list": {
            const Tag = b.ordered ? "ol" : "ul";
            return (
              <Tag key={k} start={b.ordered && b.start !== 1 ? b.start : undefined} className={cx("flex flex-col gap-1 pl-5", b.ordered ? "list-decimal" : "list-disc")}>
                {b.items.map((it, j) => (
                  <li key={`${k}-${j}`}>
                    {renderInline(it.text, `${k}-${j}`)}
                    {it.sub.length > 0 && (
                      <ul className="mt-1 flex list-[circle] flex-col gap-1 pl-5">
                        {it.sub.map((s, z) => (
                          <li key={`${k}-${j}-${z}`}>{renderInline(s, `${k}-${j}-${z}`)}</li>
                        ))}
                      </ul>
                    )}
                  </li>
                ))}
              </Tag>
            );
          }
          case "table":
            return (
              <div key={k} className="my-1 max-w-full overflow-x-auto rounded-lg border border-border">
                <table className="w-full border-collapse text-sm">
                  <thead className="bg-surface-2">
                    <tr>
                      {b.head.map((c, j) => (
                        <th key={j} className="border-b border-border px-3 py-1.5 font-semibold whitespace-nowrap" style={{ textAlign: b.align[j] ?? "left" }}>
                          {renderInline(c, `${k}h${j}`)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {b.rows.map((r, ri) => (
                      <tr key={ri} className="border-b border-border last:border-0">
                        {b.head.map((_, j) => (
                          <td key={j} className="px-3 py-1.5 tabular-nums" style={{ textAlign: b.align[j] ?? "left" }}>
                            {renderInline(r[j] ?? "", `${k}r${ri}c${j}`)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
        }
      })}
    </div>
  );
}
