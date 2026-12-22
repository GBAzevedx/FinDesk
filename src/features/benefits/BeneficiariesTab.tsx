import { Eye, EyeOff, FileUp, Save, Search, Trash2, Users } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { type Column, Pagination, VirtualTable } from "@/components/data/VirtualTable";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Field, Input, Select } from "@/components/ui/Field";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { ConfirmDialog, DetailRow, SidePanel, toastError, toastOk, useDebounced } from "@/features/expenses/shared";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { formatDateTime, formatInt } from "@/utils/format";
import type { Beneficiary, BeneficiaryPage } from "./types";

const PAGE = 500;

export function BeneficiariesTab({ reveal, onImport }: { reveal: boolean; onImport: () => void }) {
  const [searchText, setSearchText] = useState("");
  const search = useDebounced(searchText);
  const [dept, setDept] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [active, setActive] = useState<Beneficiary | null>(null);
  const q = useEngineQuery<BeneficiaryPage>("benefit.beneficiary.list", { search: search || null, department: dept, offset, limit: PAGE, reveal });
  useEffect(() => setOffset(0), [search, dept]);
  useEffect(() => {
    // Mantém o painel coerente com a lista (máscara e edições).
    if (active && q.data) setActive(q.data.rows.find((r) => r.id === active.id) ?? active);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q.data]);

  const columns: Column<Beneficiary>[] = useMemo(
    () => [
      { key: "ident", header: "Identificador", width: 150, render: (r) => <span className="tabular">{r.ident}</span> },
      { key: "kind", header: "Tipo", width: 96, render: (r) => <span className="text-muted">{r.ident_kind === "cpf" ? "CPF" : "Matrícula"}</span> },
      { key: "name", header: "Nome", width: 280, render: (r) => <span className="truncate font-medium">{r.name || <span className="text-subtle">—</span>}</span>, title: (r) => r.name },
      { key: "dept", header: "Departamento", width: 200, render: (r) => <span className="truncate">{r.department || <span className="text-subtle">Sem departamento</span>}</span> },
      { key: "active", header: "Situação", width: 100, render: (r) => <Badge tone={r.active ? "success" : "neutral"}>{r.active ? "Ativo" : "Inativo"}</Badge> },
      { key: "upd", header: "Atualizado em", width: 160, render: (r) => <span className="text-muted tabular">{formatDateTime(r.updated_at)}</span> },
    ],
    [],
  );

  const total = q.data?.total ?? 0;
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center gap-2 border-b border-border p-3">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-subtle" aria-hidden />
          <Input aria-label="Pesquisar por nome ou identificador" placeholder="Nome, CPF ou matrícula…" value={searchText} onChange={(e) => setSearchText(e.target.value)} className="pl-8" />
        </div>
        <div className="w-56">
          <Select aria-label="Filtrar por departamento" value={dept ?? "\u0000"} onChange={(e) => setDept(e.target.value === "\u0000" ? null : e.target.value)}>
            <option value={"\u0000"}>Departamento: todos</option>
            {(q.data?.departments ?? []).map((d) => (
              <option key={d.value} value={d.value}>
                {d.name} ({formatInt(d.count)})
              </option>
            ))}
          </Select>
        </div>
        <span className="text-sm text-muted tabular" aria-live="polite">
          {formatInt(total)} beneficiário(s)
        </span>
        <div className="ml-auto">
          <Button variant="primary" icon={<FileUp className="size-4" />} onClick={onImport}>
            Importar beneficiários
          </Button>
        </div>
      </div>
      <div className="flex" style={{ height: "calc(100vh - 330px)", minHeight: 360 }}>
        <div className="min-w-0 flex-1">
          {q.error ? (
            <ErrorState error={q.error} onRetry={q.reload} />
          ) : q.initialLoading ? (
            <div className="flex flex-col gap-2 p-4">
              {Array.from({ length: 8 }, (_, i) => (
                <Skeleton key={i} className="h-9" />
              ))}
            </div>
          ) : (
            <VirtualTable
              ariaLabel="Beneficiários"
              columns={columns}
              rows={q.data?.rows ?? []}
              rowKey={(r) => r.id}
              height="100%"
              activeKey={active?.id ?? null}
              onRowClick={setActive}
              empty={
                <EmptyState
                  icon={<Users />}
                  title={search || dept !== null ? "Nenhum beneficiário encontrado" : "Nenhum beneficiário cadastrado"}
                  description="Importe o cadastro a partir de um conjunto já importado (CPF ou matrícula, nome e departamento)."
                  actions={
                    <Button variant="primary" icon={<FileUp className="size-4" />} onClick={onImport}>
                      Importar beneficiários
                    </Button>
                  }
                />
              }
            />
          )}
        </div>
        {active && <BeneficiaryPanel b={active} reveal={reveal} onClose={() => setActive(null)} />}
      </div>
      <Pagination offset={offset} limit={PAGE} total={total} onChange={setOffset} />
    </Card>
  );
}

function BeneficiaryPanel({ b, reveal, onClose }: { b: Beneficiary; reveal: boolean; onClose: () => void }) {
  const [name, setName] = useState(b.name);
  const [dept, setDept] = useState(b.department);
  const [activeFlag, setActiveFlag] = useState(b.active);
  const [busy, setBusy] = useState(false);
  const [del, setDel] = useState(false);
  useEffect(() => {
    setName(b.name);
    setDept(b.department);
    setActiveFlag(b.active);
  }, [b]);
  const dirty = name !== b.name || dept !== b.department || activeFlag !== b.active;

  async function save() {
    setBusy(true);
    try {
      await call("benefit.beneficiary.save", { id: b.id, name: name.trim(), department: dept.trim(), active: activeFlag });
      useUi.getState().bumpData();
      toastOk("Beneficiário atualizado");
    } catch (e) {
      toastError("Não foi possível salvar", e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <SidePanel
      title={b.name || "Beneficiário"}
      onClose={onClose}
      footer={
        <>
          <Button size="sm" variant="primary" icon={<Save className="size-4" />} disabled={!dirty} loading={busy} onClick={save}>
            Salvar
          </Button>
          <Button size="sm" variant="ghost" className="text-danger" icon={<Trash2 className="size-4" />} onClick={() => setDel(true)}>
            Excluir
          </Button>
        </>
      }
    >
      <dl className="mb-4">
        <DetailRow label={b.ident_kind === "cpf" ? "CPF" : "Matrícula"}>
          <span className="inline-flex items-center gap-1.5 tabular">
            {b.ident}
            {reveal ? <Eye className="size-3.5 text-warning" aria-label="Identificador completo visível" /> : <EyeOff className="size-3.5 text-subtle" aria-label="Identificador mascarado" />}
          </span>
        </DetailRow>
        <DetailRow label="Cadastrado em">{formatDateTime(b.created_at)}</DetailRow>
        <DetailRow label="Atualizado em">{formatDateTime(b.updated_at)}</DetailRow>
      </dl>
      <div className="flex flex-col gap-3">
        <Field label="Nome">{(id) => <Input id={id} value={name} maxLength={160} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Departamento">{(id) => <Input id={id} value={dept} maxLength={80} onChange={(e) => setDept(e.target.value)} />}</Field>
        <label className="inline-flex items-center gap-2 text-sm">
          <input type="checkbox" className="size-4 accent-[var(--primary)]" checked={activeFlag} onChange={(e) => setActiveFlag(e.target.checked)} />
          Ativo (inativos não contam em “cadastrados sem previsão”)
        </label>
        <p className="text-xs text-subtle">O identificador não é editável: ele é a chave da conferência. Para corrigir, exclua e importe novamente.</p>
      </div>
      {del && (
        <ConfirmDialog
          open
          onOpenChange={(o) => !o && setDel(false)}
          danger
          title="Excluir beneficiário?"
          description="Será recusado se o identificador aparecer em algum lote (previsto ou creditado); nesse caso, desative o cadastro."
          confirmLabel="Excluir"
          onConfirm={async () => {
            try {
              await call("benefit.beneficiary.delete", { id: b.id });
              useUi.getState().bumpData();
              onClose();
              toastOk("Beneficiário excluído");
            } catch (e) {
              toastError("Exclusão recusada", e);
            }
          }}
        />
      )}
    </SidePanel>
  );
}
