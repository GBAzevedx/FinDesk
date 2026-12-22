import { useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { call } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { centsToInput, EXPENSE_STATUS, EXPENSE_STATUS_ORDER, type ExpenseFormValues, PAYMENT_METHODS, REGISTRY_KINDS, REGISTRY_META, validateExpenseForm } from "./logic";
import { toastError, toastOk } from "./shared";
import type { Expense, ExpenseDetail, Registries } from "./types";

const today = () => new Date().toISOString().slice(0, 10);

function initial(e: Expense | null): ExpenseFormValues {
  return {
    expense_date: e?.expense_date ?? today(),
    description: e?.description ?? "",
    amount: e ? centsToInput(e.amount_cents) : "",
    category_id: e?.category_id ? String(e.category_id) : "",
    cost_center_id: e?.cost_center_id ? String(e.cost_center_id) : "",
    department_id: e?.department_id ? String(e.department_id) : "",
    owner_id: e?.owner_id ? String(e.owner_id) : "",
    supplier: e?.supplier ?? "",
    payment_method: e?.payment_method ?? "",
    status: e?.status ?? "pending",
    notes: e?.notes ?? "",
  };
}

export function ExpenseForm({ open, onOpenChange, expense, registries, onSaved }: { open: boolean; onOpenChange: (o: boolean) => void; expense: Expense | null; registries: Registries | null; onSaved?: (e: ExpenseDetail) => void }) {
  const [values, setValues] = useState<ExpenseFormValues>(() => initial(expense));
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (open) {
      setValues(initial(expense));
      setTouched(false);
    }
  }, [open, expense]);

  const { errors, payload } = validateExpenseForm(values);
  const set = <K extends keyof ExpenseFormValues>(k: K, v: ExpenseFormValues[K]) => setValues((cur) => ({ ...cur, [k]: v }));
  const err = (k: keyof ExpenseFormValues) => (touched ? (errors[k] ?? null) : null);

  async function save() {
    setTouched(true);
    if (!payload) return;
    setBusy(true);
    try {
      const saved = await call<ExpenseDetail>("expense.save", { id: expense?.id ?? null, data: payload });
      useUi.getState().bumpData();
      toastOk(expense ? "Despesa atualizada" : "Despesa cadastrada", `Nº ${saved.id}`);
      onSaved?.(saved);
      onOpenChange(false);
    } catch (e) {
      toastError("Não foi possível salvar", e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !busy && onOpenChange(o)}
      title={expense ? `Editar despesa nº ${expense.id}` : "Nova despesa"}
      description="Valores em reais; use sinal negativo para estornos. Os campos com * são obrigatórios."
      size="lg"
      dismissible={!busy}
      footer={
        <>
          <Button variant="ghost" disabled={busy} onClick={() => onOpenChange(false)}>
            Cancelar
          </Button>
          <Button variant="primary" loading={busy} onClick={save}>
            Salvar
          </Button>
        </>
      }
    >
      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
        noValidate
      >
        <Field label="Data *" error={err("expense_date")}>
          {(id, d) => <Input id={id} type="date" aria-describedby={d} aria-invalid={!!err("expense_date") || undefined} value={values.expense_date} onChange={(e) => set("expense_date", e.target.value)} required />}
        </Field>
        <Field label="Valor (R$) *" hint="Ex.: 1.234,56 ou -45,90 para estorno" error={err("amount")}>
          {(id, d) => (
            <Input id={id} inputMode="decimal" aria-describedby={d} aria-invalid={!!err("amount") || undefined} value={values.amount} onChange={(e) => set("amount", e.target.value)} className="text-right tabular" placeholder="0,00" required />
          )}
        </Field>
        <Field label="Descrição *" error={err("description")} className="sm:col-span-2">
          {(id, d) => <Input id={id} aria-describedby={d} aria-invalid={!!err("description") || undefined} value={values.description} maxLength={300} onChange={(e) => set("description", e.target.value)} required />}
        </Field>
        <Field label="Fornecedor" hint="Usado na identificação de duplicidades" error={err("supplier")}>
          {(id, d) => <Input id={id} aria-describedby={d} value={values.supplier} maxLength={160} onChange={(e) => set("supplier", e.target.value)} />}
        </Field>
        <Field label="Forma de pagamento">
          {(id) => (
            <>
              <Input id={id} list="fd-payment-methods" value={values.payment_method} maxLength={60} onChange={(e) => set("payment_method", e.target.value)} />
              <datalist id="fd-payment-methods">
                {PAYMENT_METHODS.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </>
          )}
        </Field>
        {REGISTRY_KINDS.map((k) => {
          const field = REGISTRY_META[k].field;
          const items = registries?.[k] ?? [];
          return (
            <Field key={k} label={REGISTRY_META[k].label}>
              {(id) => (
                <Select id={id} value={values[field]} onChange={(e) => set(field, e.target.value)}>
                  <option value="">— não informado —</option>
                  {items
                    .filter((it) => it.active || String(it.id) === values[field])
                    .map((it) => (
                      <option key={it.id} value={it.id}>
                        {it.name}
                        {it.active ? "" : " (inativo)"}
                      </option>
                    ))}
                </Select>
              )}
            </Field>
          );
        })}
        <Field label="Prestação de contas">
          {(id) => (
            <Select id={id} value={values.status} onChange={(e) => set("status", e.target.value as ExpenseFormValues["status"])}>
              {EXPENSE_STATUS_ORDER.map((s) => (
                <option key={s} value={s}>
                  {EXPENSE_STATUS[s].label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Observações" error={err("notes")} className="sm:col-span-2">
          {(id, d) => <Textarea id={id} aria-describedby={d} value={values.notes} maxLength={2000} onChange={(e) => set("notes", e.target.value)} />}
        </Field>
        <button type="submit" className="hidden" aria-hidden tabIndex={-1} />
      </form>
    </Dialog>
  );
}
