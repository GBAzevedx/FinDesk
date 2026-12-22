import { AlertTriangle, Copy, Plus, Save, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatCents, formatDate, formatInt, parseCentsInput } from "@/utils/format";
import { centsToInput, formatBps, formatMonth, REGISTRY_KINDS, REGISTRY_META } from "./logic";
import { ConfirmDialog, Money, Notice, SimpleTable, toastError, toastOk } from "./shared";
import type { Alerts, Budget, DuplicateRule, Limit, Monthly, Registries, RegistryKind } from "./types";

const bump = () => useUi.getState().bumpData();
const SCOPE_LABEL: Record<Limit["scope"], string> = { category: "Categoria", department: "Departamento", owner: "Responsável" };
const PERIOD_LABEL: Record<Limit["period"], string> = { monthly: "Mensal (soma do mês)", per_expense: "Por despesa" };

export function BudgetsTab({ month, registries }: { month: string; registries: Registries | null }) {
  return (
    <div className="flex flex-col gap-4">
      <AlertsCard month={month} />
      <div className="grid gap-4 2xl:grid-cols-2">
        <BudgetsCard month={month} registries={registries} />
        <LimitsCard registries={registries} />
      </div>
      <MonthlyCard month={month} />
      <RuleCard />
    </div>
  );
}

function AlertsCard({ month }: { month: string }) {
  const q = useEngineQuery<Alerts>("expense.alerts", { month });
  const a = q.data;
  return (
    <Card>
      <CardHeader title={`Alertas de ${formatMonth(month)}`} description="Comprovantes ausentes, orçamentos estourados, limites ultrapassados e duplicidades prováveis. Despesas rejeitadas não contam." />
      <div className="p-4">
        {q.error ? (
          <ErrorState error={q.error} onRetry={q.reload} compact />
        ) : !a ? (
          <Skeleton className="h-24" />
        ) : a.missing_receipts.count + a.budgets_over.length + a.limit_violations.length + a.duplicates.group_count === 0 ? (
          <Notice>Nenhum alerta neste mês.</Notice>
        ) : (
          <ul className="flex flex-col gap-2">
            {a.missing_receipts.count > 0 && (
              <li>
                <Notice tone="warning">
                  {formatInt(a.missing_receipts.count)} despesa(s) sem comprovante, somando {formatCents(a.missing_receipts.total_cents)}.
                </Notice>
              </li>
            )}
            {a.budgets_over.map((b) => (
              <li key={`b${b.id}`}>
                <Notice tone="danger">
                  Orçamento {budgetScope(b)} estourado: gasto {formatCents(b.spent_cents)} de {formatCents(b.amount_cents)} ({formatBps(b.used_bps)}), excesso de {formatCents(-b.remaining_cents)}.
                </Notice>
              </li>
            ))}
            {a.limit_violations.map((v) => (
              <li key={`l${v.id}-${v.expense_ids.join(",")}`}>
                <Notice tone="danger">
                  Limite {v.period === "monthly" ? "mensal" : "por despesa"} de {SCOPE_LABEL[v.scope].toLowerCase()} “{v.ref_name}” ({formatCents(v.amount_cents)}) ultrapassado em {formatCents(v.excess_cents)}
                  {v.expense_ids.length ? ` — despesa(s) ${v.expense_ids.slice(0, 8).map((i) => `nº ${i}`).join(", ")}${v.expense_ids.length > 8 ? "…" : ""}` : ""}.
                </Notice>
              </li>
            ))}
            {a.duplicates.group_count > 0 && (
              <li>
                <Notice tone="warning">
                  {formatInt(a.duplicates.group_count)} grupo(s) de duplicidade provável envolvendo {formatInt(a.duplicates.expense_count)} despesa(s). Confira na aba Lançamentos com o filtro “Duplicidade provável”.
                </Notice>
              </li>
            )}
          </ul>
        )}
      </div>
    </Card>
  );
}

function budgetScope(b: Budget): string {
  const parts = [b.category_name && `da categoria “${b.category_name}”`, b.department_name && `do departamento “${b.department_name}”`].filter(Boolean);
  return parts.join(" e ");
}

function BudgetsCard({ month, registries }: { month: string; registries: Registries | null }) {
  const q = useEngineQuery<Budget[]>("expense.budget.list", { month });
  const [editing, setEditing] = useState<Budget | "new" | null>(null);
  const [del, setDel] = useState<Budget | null>(null);
  return (
    <Card className="min-w-0">
      <CardHeader
        title={`Orçamentos de ${formatMonth(month)}`}
        description="Valor planejado por categoria, departamento ou ambos. Gasto = despesas não rejeitadas do mês."
        actions={
          <Button size="sm" icon={<Plus className="size-4" />} onClick={() => setEditing("new")}>
            Novo orçamento
          </Button>
        }
      />
      {q.error ? (
        <ErrorState error={q.error} onRetry={q.reload} compact />
      ) : !q.data ? (
        <Skeleton className="m-4 h-24" />
      ) : (
        <SimpleTable
          caption="Orçamentos do mês"
          rows={q.data}
          rowKey={(b) => b.id}
          empty="Nenhum orçamento para este mês."
          onRowClick={(b) => setEditing(b)}
          columns={[
            { key: "cat", header: "Categoria", render: (b) => b.category_name ?? <span className="text-subtle">todas</span> },
            { key: "dep", header: "Departamento", render: (b) => b.department_name ?? <span className="text-subtle">todos</span> },
            { key: "amt", header: "Orçado", align: "right", render: (b) => <Money cents={b.amount_cents} /> },
            { key: "spent", header: "Gasto", align: "right", render: (b) => <Money cents={b.spent_cents} /> },
            { key: "rem", header: "Saldo", align: "right", render: (b) => <Money cents={b.remaining_cents} /> },
            {
              key: "used",
              header: "Uso",
              align: "right",
              render: (b) => (
                <span className="inline-flex items-center gap-2">
                  <UsageBar bps={b.used_bps} />
                  <span className={cx(b.over && "font-semibold text-danger")}>{formatBps(b.used_bps)}</span>
                </span>
              ),
            },
            {
              key: "act",
              header: <span className="sr-only">Ações</span>,
              align: "right",
              render: (b) => (
                <button type="button" aria-label="Excluir orçamento" className="inline-flex size-7 items-center justify-center rounded-md text-muted hover:text-danger" onClick={(e) => (e.stopPropagation(), setDel(b))}>
                  <Trash2 className="size-4" aria-hidden />
                </button>
              ),
            },
          ]}
        />
      )}
      <BudgetDialog month={month} registries={registries} editing={editing} onClose={() => setEditing(null)} />
      {del && (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setDel(null)}
          danger
          title="Excluir orçamento?"
          description={`Orçamento ${budgetScope(del)} de ${formatMonth(del.month)} (${formatCents(del.amount_cents)}). As despesas não são afetadas.`}
          confirmLabel="Excluir"
          onConfirm={async () => {
            try {
              await call("expense.budget.delete", { id: del.id });
              bump();
            } catch (e) {
              toastError("Não foi possível excluir", e);
            }
          }}
        />
      )}
    </Card>
  );
}

function UsageBar({ bps }: { bps: number | null }) {
  const pct = bps === null ? 0 : Math.min(100, Math.max(0, bps / 100));
  return (
    <span className="relative inline-block h-1.5 w-16 overflow-hidden rounded-full bg-surface-2" aria-hidden>
      <span className={cx("absolute inset-y-0 left-0 rounded-full", bps !== null && bps > 10000 ? "bg-danger" : bps !== null && bps >= 8000 ? "bg-warning" : "bg-primary")} style={{ width: `${pct}%` }} />
    </span>
  );
}

function BudgetDialog({ month, registries, editing, onClose }: { month: string; registries: Registries | null; editing: Budget | "new" | null; onClose: () => void }) {
  const [cat, setCat] = useState("");
  const [dep, setDep] = useState("");
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (!editing) return;
    const b = editing === "new" ? null : editing;
    setCat(b?.category_id ? String(b.category_id) : "");
    setDep(b?.department_id ? String(b.department_id) : "");
    setAmount(b ? centsToInput(b.amount_cents) : "");
    setTouched(false);
  }, [editing]);
  const cents = parseCentsInput(amount);
  const err = !cat && !dep ? "Escolha uma categoria, um departamento ou ambos." : cents === null || cents <= 0 ? "Informe um valor maior que zero." : null;

  async function save() {
    setTouched(true);
    if (err || cents === null) return;
    setBusy(true);
    try {
      await call("expense.budget.save", { id: editing === "new" ? null : editing?.id, month: editing === "new" ? month : (editing?.month ?? month), category_id: cat ? Number(cat) : null, department_id: dep ? Number(dep) : null, amount_cents: cents });
      bump();
      toastOk("Orçamento salvo");
      onClose();
    } catch (e) {
      toastError("Não foi possível salvar", e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={editing !== null}
      onOpenChange={(o) => !o && !busy && onClose()}
      title={editing === "new" ? `Novo orçamento — ${formatMonth(month)}` : "Editar orçamento"}
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </Button>
          <Button variant="primary" icon={<Save className="size-4" />} loading={busy} onClick={save}>
            Salvar
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <RegistrySelect kind="category" registries={registries} value={cat} onChange={setCat} emptyLabel="— todas —" />
        <RegistrySelect kind="department" registries={registries} value={dep} onChange={setDep} emptyLabel="— todos —" />
        <Field label="Valor orçado (R$) *" error={touched ? err : null}>
          {(id, d) => <Input id={id} aria-describedby={d} inputMode="decimal" className="text-right tabular" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="0,00" />}
        </Field>
      </div>
    </Dialog>
  );
}

function RegistrySelect({ kind, registries, value, onChange, emptyLabel }: { kind: RegistryKind; registries: Registries | null; value: string; onChange: (v: string) => void; emptyLabel: string }) {
  return (
    <Field label={REGISTRY_META[kind].label}>
      {(id) => (
        <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{emptyLabel}</option>
          {(registries?.[kind] ?? [])
            .filter((it) => it.active || String(it.id) === value)
            .map((it) => (
              <option key={it.id} value={it.id}>
                {it.name}
              </option>
            ))}
        </Select>
      )}
    </Field>
  );
}

function LimitsCard({ registries }: { registries: Registries | null }) {
  const q = useEngineQuery<Limit[]>("expense.limit.list", {});
  const [open, setOpen] = useState(false);
  const [del, setDel] = useState<Limit | null>(null);
  return (
    <Card className="min-w-0">
      <CardHeader
        title="Limites de gasto"
        description="Mensal: soma do mês no escopo. Por despesa: cada lançamento individual."
        actions={
          <Button size="sm" icon={<Plus className="size-4" />} onClick={() => setOpen(true)}>
            Novo limite
          </Button>
        }
      />
      {q.error ? (
        <ErrorState error={q.error} onRetry={q.reload} compact />
      ) : !q.data ? (
        <Skeleton className="m-4 h-24" />
      ) : (
        <SimpleTable
          caption="Limites"
          rows={q.data}
          rowKey={(l) => l.id}
          empty="Nenhum limite configurado."
          columns={[
            { key: "scope", header: "Escopo", render: (l) => SCOPE_LABEL[l.scope] },
            { key: "ref", header: "Item", render: (l) => l.ref_name },
            { key: "period", header: "Período", render: (l) => <Badge tone="neutral">{PERIOD_LABEL[l.period]}</Badge> },
            { key: "amt", header: "Limite", align: "right", render: (l) => <Money cents={l.amount_cents} /> },
            {
              key: "act",
              header: <span className="sr-only">Ações</span>,
              align: "right",
              render: (l) => (
                <button type="button" aria-label={`Excluir limite de ${l.ref_name}`} className="inline-flex size-7 items-center justify-center rounded-md text-muted hover:text-danger" onClick={() => setDel(l)}>
                  <Trash2 className="size-4" aria-hidden />
                </button>
              ),
            },
          ]}
        />
      )}
      <LimitDialog open={open} onClose={() => setOpen(false)} registries={registries} />
      {del && (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setDel(null)}
          danger
          title="Excluir limite?"
          description={`Limite ${PERIOD_LABEL[del.period].toLowerCase()} de ${del.ref_name} (${formatCents(del.amount_cents)}).`}
          confirmLabel="Excluir"
          onConfirm={async () => {
            try {
              await call("expense.limit.delete", { id: del.id });
              bump();
            } catch (e) {
              toastError("Não foi possível excluir", e);
            }
          }}
        />
      )}
    </Card>
  );
}

function LimitDialog({ open, onClose, registries }: { open: boolean; onClose: () => void; registries: Registries | null }) {
  const [scope, setScope] = useState<Limit["scope"]>("category");
  const [period, setPeriod] = useState<Limit["period"]>("monthly");
  const [ref, setRef] = useState("");
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (open) {
      setRef("");
      setAmount("");
      setTouched(false);
    }
  }, [open]);
  const cents = parseCentsInput(amount);
  const err = !ref ? "Escolha o item." : cents === null || cents <= 0 ? "Informe um valor maior que zero." : null;

  async function save() {
    setTouched(true);
    if (err || cents === null) return;
    setBusy(true);
    try {
      await call("expense.limit.save", { period, scope, ref_id: Number(ref), amount_cents: cents });
      bump();
      toastOk("Limite salvo");
      onClose();
    } catch (e) {
      toastError("Não foi possível salvar", e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !o && !busy && onClose()}
      title="Novo limite de gasto"
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancelar
          </Button>
          <Button variant="primary" icon={<Save className="size-4" />} loading={busy} onClick={save}>
            Salvar
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Field label="Escopo">
          {(id) => (
            <Select
              id={id}
              value={scope}
              onChange={(e) => {
                setScope(e.target.value as Limit["scope"]);
                setRef("");
              }}
            >
              {(Object.keys(SCOPE_LABEL) as Limit["scope"][]).map((s) => (
                <option key={s} value={s}>
                  {SCOPE_LABEL[s]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <RegistrySelect kind={scope} registries={registries} value={ref} onChange={setRef} emptyLabel="— escolha —" />
        <Field label="Período">
          {(id) => (
            <Select id={id} value={period} onChange={(e) => setPeriod(e.target.value as Limit["period"])}>
              {(Object.keys(PERIOD_LABEL) as Limit["period"][]).map((s) => (
                <option key={s} value={s}>
                  {PERIOD_LABEL[s]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Limite (R$) *" error={touched ? err : null}>
          {(id, d) => <Input id={id} aria-describedby={d} inputMode="decimal" className="text-right tabular" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="0,00" />}
        </Field>
      </div>
    </Dialog>
  );
}

const BY_OPTIONS: { id: Monthly["by"]; label: string }[] = REGISTRY_KINDS.map((k) => ({ id: k, label: REGISTRY_META[k].label }));

function MonthlyCard({ month }: { month: string }) {
  const [by, setBy] = useState<string>("category");
  const q = useEngineQuery<Monthly>("expense.monthly", { month, by });
  const m = q.data;
  return (
    <Card>
      <CardHeader
        title="Comparação com o mês anterior"
        description={m ? `${formatMonth(m.month)} × ${formatMonth(m.previous_month)}. ${m.methodology}` : "Variação = (atual − anterior) ÷ |anterior|; “sem base” quando o anterior é zero ou não existe."}
        actions={
          <div className="w-44">
            <Select aria-label="Agrupar por" value={by} onChange={(e) => setBy(e.target.value)}>
              {BY_OPTIONS.map((o) => (
                <option key={o.id} value={o.id}>
                  Por {o.label.toLowerCase()}
                </option>
              ))}
            </Select>
          </div>
        }
      />
      {q.error ? (
        <ErrorState error={q.error} onRetry={q.reload} compact />
      ) : !m ? (
        <Skeleton className="m-4 h-32" />
      ) : (
        <>
          {!m.has_previous && (
            <div className="px-4 pt-3">
              <Notice>O mês anterior não tem despesas: as variações aparecem como “sem base”.</Notice>
            </div>
          )}
          <SimpleTable
            caption="Comparação mensal"
            rows={m.rows}
            rowKey={(r) => `${r.group_id ?? "none"}-${r.name}`}
            empty="Sem despesas nos dois meses."
            maxHeight={420}
            columns={[
              { key: "name", header: REGISTRY_META[by as RegistryKind]?.label ?? "Grupo", render: (r) => (r.group_id === null ? <span className="text-subtle">{r.name}</span> : r.name) },
              { key: "prev", header: formatMonth(m.previous_month), align: "right", render: (r) => <Money cents={r.previous_cents} /> },
              { key: "cur", header: formatMonth(m.month), align: "right", render: (r) => <Money cents={r.current_cents} /> },
              { key: "delta", header: "Diferença", align: "right", render: (r) => <Money cents={r.delta_cents} sign /> },
              { key: "chg", header: "Variação", align: "right", render: (r) => <span className={cx(r.change_bps === null && "text-subtle")}>{formatBps(r.change_bps, { sign: true })}</span> },
            ]}
          />
          <p className="border-t border-border px-4 py-2 text-right text-sm tabular">
            Total: {formatCents(m.totals.previous_cents ?? 0)} → <strong>{formatCents(m.totals.current_cents)}</strong> ({formatBps(m.totals.change_bps, { sign: true })})
          </p>
        </>
      )}
    </Card>
  );
}

function RuleCard() {
  const q = useEngineQuery<DuplicateRule>("expense.rule.get", {});
  const [rule, setRule] = useState<DuplicateRule | null>(null);
  const [busy, setBusy] = useState(false);
  const dups = useEngineQuery<{ group_count: number; expense_count: number; not_evaluated_no_supplier: number; groups: { group: number; amount_cents: number; supplier: string; count: number; excess_cents: number; expenses: { id: number; expense_date: string }[] }[] }>("expense.duplicates", {});
  useEffect(() => {
    if (q.data) setRule(q.data);
  }, [q.data]);
  const dirty = rule && q.data && JSON.stringify(rule) !== JSON.stringify(q.data);

  async function save() {
    if (!rule) return;
    setBusy(true);
    try {
      await call("expense.rule.set", { ...rule });
      bump();
      toastOk("Regra de duplicidade salva");
    } catch (e) {
      toastError("Não foi possível salvar", e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader
        title="Regra de duplicidade provável"
        description="Explícita e configurável. Valor igual sozinho nunca basta: exige o mesmo valor em centavos e o mesmo fornecedor."
        actions={
          <Button size="sm" variant="primary" icon={<Save className="size-4" />} disabled={!dirty} loading={busy} onClick={save}>
            Salvar regra
          </Button>
        }
      />
      <div className="grid gap-4 p-4 lg:grid-cols-[320px_1fr]">
        {!rule ? (
          q.error ? (
            <ErrorState error={q.error} onRetry={q.reload} compact />
          ) : (
            <Skeleton className="h-28" />
          )
        ) : (
          <div className="flex flex-col gap-3">
            <Field label="Janela de datas (dias)" hint="0 = mesma data. Datas encadeadas dentro da janela formam um grupo.">
              {(id, d) => <Input id={id} aria-describedby={d} type="number" min={0} max={30} value={rule.date_window_days} onChange={(e) => setRule({ ...rule, date_window_days: Math.max(0, Math.min(30, Number(e.target.value) || 0)) })} className="w-28 tabular" />}
            </Field>
            <label className="inline-flex items-center gap-2 text-sm">
              <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={rule.match_owner} onChange={(e) => setRule({ ...rule, match_owner: e.target.checked })} />
              Exigir o mesmo responsável
            </label>
            <label className="inline-flex items-center gap-2 text-sm">
              <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={rule.match_description} onChange={(e) => setRule({ ...rule, match_description: e.target.checked })} />
              Exigir a mesma descrição (sem acentos e caixa)
            </label>
          </div>
        )}
        <div className="min-w-0">
          {dups.data ? (
            <>
              <p className="mb-2 flex items-center gap-2 text-sm">
                <Copy className="size-4 text-muted" aria-hidden />
                {formatInt(dups.data.group_count)} grupo(s), {formatInt(dups.data.expense_count)} despesa(s) em todo o período.
                {dups.data.not_evaluated_no_supplier > 0 && (
                  <span className="inline-flex items-center gap-1 text-warning">
                    <AlertTriangle className="size-3.5" aria-hidden /> {formatInt(dups.data.not_evaluated_no_supplier)} sem fornecedor não foram avaliadas.
                  </span>
                )}
              </p>
              <SimpleTable
                caption="Grupos de duplicidade"
                rows={dups.data.groups}
                rowKey={(g) => g.group}
                maxHeight={260}
                empty="Nenhuma duplicidade provável."
                columns={[
                  { key: "g", header: "Grupo", align: "right", render: (g) => g.group },
                  { key: "s", header: "Fornecedor", render: (g) => g.supplier },
                  { key: "e", header: "Despesas", render: (g) => g.expenses.map((e) => `nº ${e.id} (${formatDate(e.expense_date)})`).join(", ") },
                  { key: "a", header: "Valor", align: "right", render: (g) => <Money cents={g.amount_cents} /> },
                  { key: "x", header: "Excedente", align: "right", render: (g) => <Money cents={g.excess_cents} /> },
                ]}
              />
            </>
          ) : dups.error ? (
            <ErrorState error={dups.error} onRetry={dups.reload} compact />
          ) : (
            <Skeleton className="h-28" />
          )}
        </div>
      </div>
    </Card>
  );
}
