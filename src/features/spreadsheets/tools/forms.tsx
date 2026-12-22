/** Formulário de parâmetros de cada ferramenta (sem conjuntos: esses vêm da etapa de seleção). */

import { Field, Input } from "@/components/ui/Field";
import { Check, Choice, type ColumnMeta, ColumnPicker, ColumnSelect, OrderList, Rows } from "./fields";
import { type AggFunc, type AnyParams, type CondOp, type Condition, newCondition, type ParamsMap, type ValueType } from "./params";
import type { OperationId } from "./types";

const VALUE_TYPES: { value: ValueType; label: string }[] = [
  { value: "text", label: "Texto" },
  { value: "number", label: "Número" },
  { value: "money", label: "Dinheiro" },
  { value: "date", label: "Data" },
];
const STYLES = [
  { value: "br" as const, label: "BR (1.234,56)" },
  { value: "us" as const, label: "US (1,234.56)" },
];
const COND_OPS: { value: CondOp; label: string }[] = [
  { value: "eq", label: "é igual a" },
  { value: "ne", label: "é diferente de" },
  { value: "contains", label: "contém" },
  { value: "not_contains", label: "não contém" },
  { value: "starts_with", label: "começa com" },
  { value: "ends_with", label: "termina com" },
  { value: "gt", label: "maior que" },
  { value: "gte", label: "maior ou igual a" },
  { value: "lt", label: "menor que" },
  { value: "lte", label: "menor ou igual a" },
  { value: "empty", label: "está vazio" },
  { value: "not_empty", label: "não está vazio" },
];
const AGGS: { value: AggFunc; label: string }[] = [
  { value: "count", label: "Contagem de linhas" },
  { value: "count_non_empty", label: "Contagem de preenchidos" },
  { value: "sum", label: "Soma" },
  { value: "avg", label: "Média" },
  { value: "min", label: "Mínimo" },
  { value: "max", label: "Máximo" },
  { value: "pct", label: "% do total" },
];

function ConditionsEditor({
  conditions,
  combinator,
  columns,
  onChange,
}: {
  conditions: Condition[];
  combinator: "and" | "or";
  columns: string[];
  onChange: (c: Condition[], comb: "and" | "or") => void;
}) {
  return (
    <div className="flex flex-col gap-3">
      <Choice
        label="Combinar condições"
        value={combinator}
        onChange={(v) => onChange(conditions, v)}
        options={[
          { value: "and", label: "Todas as condições (E)" },
          { value: "or", label: "Qualquer condição (OU)" },
        ]}
        className="max-w-xs"
      />
      <Rows
        items={conditions}
        make={() => newCondition(columns[0] ?? "")}
        addLabel="Adicionar condição"
        onChange={(c) => onChange(c, combinator)}
        render={(c, set, i) => (
          <>
            <ColumnSelect label={`Coluna ${i + 1}`} value={c.column} columns={columns} onChange={(v) => set({ ...c, column: v ?? "" })} className="w-48" />
            <Choice label="Condição" value={c.op} options={COND_OPS} onChange={(v) => set({ ...c, op: v })} className="w-44" />
            {c.op !== "empty" && c.op !== "not_empty" && (
              <Field label="Valor" className="w-40">
                {(id) => <Input id={id} value={c.value ?? ""} maxLength={1000} onChange={(e) => set({ ...c, value: e.target.value })} />}
              </Field>
            )}
            <Choice label="Comparar como" value={c.type} options={VALUE_TYPES} onChange={(v) => set({ ...c, type: v })} className="w-36" />
            {c.type === "money" && <Choice label="Formato do valor" value={c.money_style} options={STYLES} onChange={(v) => set({ ...c, money_style: v })} className="w-40" />}
            {c.type === "text" && <Check label="Diferenciar maiúsculas" checked={c.case_sensitive} onChange={(v) => set({ ...c, case_sensitive: v })} />}
          </>
        )}
      />
      <p className="text-xs text-muted">
        Datas no formato dd/mm/aaaa. Linhas cujo valor não pode ser comparado no tipo escolhido vão para os rejeitados, com o motivo — nunca somem em silêncio.
      </p>
    </div>
  );
}

function KeyPairs({
  keyLeft,
  keyRight,
  colsA,
  colsB,
  onChange,
}: {
  keyLeft: string[];
  keyRight: string[];
  colsA: string[];
  colsB: string[];
  onChange: (l: string[], r: string[]) => void;
}) {
  const pairs = keyLeft.map((l, i) => ({ l, r: keyRight[i] ?? (colsB.includes(l) ? l : "") }));
  const items = pairs.length ? pairs : [{ l: "", r: "" }];
  return (
    <Rows
      items={items}
      max={5}
      make={() => ({ l: "", r: "" })}
      addLabel="Adicionar coluna-chave"
      onChange={(ps) =>
        onChange(
          ps.map((p) => p.l),
          ps.map((p) => p.r),
        )
      }
      render={(p, set, i) => (
        <>
          <ColumnSelect label={`Chave ${i + 1} em A`} value={p.l || null} columns={colsA} onChange={(v) => set({ l: v ?? "", r: p.r || (v && colsB.includes(v) ? v : "") })} className="w-56" />
          <ColumnSelect label={`Correspondente em B`} value={p.r || null} columns={colsB} onChange={(v) => set({ ...p, r: v ?? "" })} className="w-56" />
        </>
      )}
    />
  );
}

export function ParamsForm({
  op,
  params,
  onChange,
  colsA,
  colsB,
  meta,
}: {
  op: OperationId;
  params: AnyParams;
  onChange: (p: AnyParams) => void;
  colsA: string[];
  colsB: string[];
  meta: ColumnMeta[];
}) {
  const set = <K extends OperationId>(patch: Partial<ParamsMap[K]>) => onChange({ ...(params as ParamsMap[K]), ...patch } as AnyParams);

  switch (op) {
    case "merge": {
      const p = params as ParamsMap["merge"];
      return (
        <div className="grid gap-4 sm:grid-cols-2">
          <Choice
            label="Alinhar colunas"
            value={p.align}
            onChange={(v) => set<"merge">({ align: v })}
            options={[
              { value: "by_name", label: "Pelo nome da coluna" },
              { value: "by_position", label: "Pela posição (1ª com 1ª…)" },
            ]}
          />
          {p.align === "by_name" && (
            <Choice
              label="Comparação de nomes"
              value={p.match_names}
              onChange={(v) => set<"merge">({ match_names: v })}
              hint="Normalizada ignora maiúsculas, acentos e espaços extras."
              options={[
                { value: "normalized", label: "Normalizada" },
                { value: "exact", label: "Exata" },
              ]}
            />
          )}
          <Check label="Adicionar coluna com o arquivo de origem" checked={p.add_source_column} onChange={(v) => set<"merge">({ add_source_column: v })} />
          {p.add_source_column && (
            <Field label="Nome da coluna de origem">
              {(id) => <Input id={id} value={p.source_column_name} maxLength={120} onChange={(e) => set<"merge">({ source_column_name: e.target.value })} />}
            </Field>
          )}
        </div>
      );
    }
    case "split": {
      const p = params as ParamsMap["split"];
      return (
        <div className="grid gap-4 sm:grid-cols-2">
          <ColumnSelect label="Separar pela coluna" value={p.column || null} columns={colsA} onChange={(v) => set<"split">({ column: v ?? "" })} />
          <Field label="Máximo de partes" hint="Acima disso a operação é recusada (até 200).">
            {(id, d) => (
              <Input id={id} aria-describedby={d} type="number" min={1} max={200} value={p.max_parts} onChange={(e) => set<"split">({ max_parts: Math.max(1, Math.min(200, Number(e.target.value) || 1)) })} />
            )}
          </Field>
          <Check label="Diferenciar maiúsculas e minúsculas" checked={p.case_sensitive} onChange={(v) => set<"split">({ case_sensitive: v })} />
        </div>
      );
    }
    case "dedupe":
    case "find_duplicates": {
      const p = params as ParamsMap["dedupe"] & ParamsMap["find_duplicates"];
      return (
        <div className="flex flex-col gap-4">
          <ColumnPicker
            label="Colunas que identificam o registro"
            columns={meta}
            selected={p.columns}
            onChange={(v) => set({ columns: v })}
            hint={p.columns.length === 0 ? "Nenhuma marcada = a linha inteira precisa ser igual." : `${p.columns.length} coluna(s) formam a chave.`}
          />
          <div className="grid gap-3 sm:grid-cols-2">
            {op === "dedupe" ? (
              <Choice
                label="Manter"
                value={p.keep}
                onChange={(v) => set<"dedupe">({ keep: v })}
                options={[
                  { value: "first", label: "A primeira ocorrência" },
                  { value: "last", label: "A última ocorrência" },
                ]}
              />
            ) : (
              <Check label="Mostrar só as linhas repetidas" checked={p.only_duplicates} onChange={(v) => set<"find_duplicates">({ only_duplicates: v })} />
            )}
            <Check label="Ignorar espaços no início e no fim" checked={p.trim} onChange={(v) => set({ trim: v })} />
            <Check label="Diferenciar maiúsculas e minúsculas" checked={p.case_sensitive} onChange={(v) => set({ case_sensitive: v })} />
            <Check label="Chaves vazias não contam como duplicidade" checked={p.ignore_empty_keys} onChange={(v) => set({ ignore_empty_keys: v })} />
          </div>
          <p className="text-xs text-muted">Códigos são comparados como texto: “001” e “1” são registros diferentes.</p>
        </div>
      );
    }
    case "find_empty": {
      const p = params as ParamsMap["find_empty"];
      return (
        <div className="flex flex-col gap-4">
          <ColumnPicker label="Campos obrigatórios" columns={meta} selected={p.columns} onChange={(v) => set<"find_empty">({ columns: v })} emptyMeansAll />
          <Choice
            label="Listar linhas em que"
            value={p.mode}
            onChange={(v) => set<"find_empty">({ mode: v })}
            options={[
              { value: "any", label: "Algum campo está vazio" },
              { value: "all", label: "Todos os campos estão vazios" },
            ]}
            className="max-w-xs"
          />
        </div>
      );
    }
    case "std_dates": {
      const p = params as ParamsMap["std_dates"];
      return (
        <div className="flex flex-col gap-4">
          <ColumnPicker label="Colunas de data" columns={meta} selected={p.columns} onChange={(v) => set<"std_dates">({ columns: v })} />
          <div className="grid gap-3 sm:grid-cols-2">
            <Choice
              label="Ordem das datas no arquivo"
              value={p.order}
              onChange={(v) => set<"std_dates">({ order: v })}
              hint="Só mude se tiver certeza: datas como 03/04/2025 dependem disso."
              options={[
                { value: "dmy", label: "Dia/mês/ano (padrão BR)" },
                { value: "mdy", label: "Mês/dia/ano (padrão US)" },
              ]}
            />
            <Choice
              label="Resultado"
              value={p.output}
              onChange={(v) => set<"std_dates">({ output: v })}
              options={[
                { value: "date", label: "Data (dd/mm/aaaa)" },
                { value: "text", label: "Texto dd/mm/aaaa" },
              ]}
            />
            <Choice
              label="Datas inválidas ou ambíguas"
              value={p.on_invalid}
              onChange={(v) => set<"std_dates">({ on_invalid: v })}
              options={[
                { value: "reject", label: "Enviar para os rejeitados" },
                { value: "keep", label: "Manter o valor original" },
              ]}
            />
            <Check label="Manter o horário, se houver" checked={p.keep_time} onChange={(v) => set<"std_dates">({ keep_time: v })} />
          </div>
          <p className="text-xs text-muted">Anos com 2 dígitos e datas ambíguas nunca são adivinhados.</p>
        </div>
      );
    }
    case "std_money": {
      const p = params as ParamsMap["std_money"];
      return (
        <div className="flex flex-col gap-4">
          <ColumnPicker label="Colunas de valor" columns={meta} selected={p.columns} onChange={(v) => set<"std_money">({ columns: v })} />
          <div className="grid gap-3 sm:grid-cols-3">
            <Choice
              label="Formato no arquivo"
              value={p.style}
              onChange={(v) => set<"std_money">({ style: v })}
              hint="Se a detecção for ambígua (ex.: 1.234), a prévia pede a escolha."
              options={[
                { value: "auto", label: "Detectar (sem adivinhar)" },
                { value: "br", label: "BR (1.234,56)" },
                { value: "us", label: "US (1,234.56)" },
              ]}
            />
            <Choice
              label="Resultado"
              value={p.output}
              onChange={(v) => set<"std_money">({ output: v })}
              options={[
                { value: "number", label: "Valor numérico (2 casas)" },
                { value: "cents", label: "Centavos (inteiro)" },
                { value: "br_text", label: "Texto BR (1.234,56)" },
              ]}
            />
            <Choice
              label="Valores inválidos"
              value={p.on_invalid}
              onChange={(v) => set<"std_money">({ on_invalid: v })}
              options={[
                { value: "reject", label: "Enviar para os rejeitados" },
                { value: "keep", label: "Manter o valor original" },
              ]}
            />
          </div>
        </div>
      );
    }
    case "trim": {
      const p = params as ParamsMap["trim"];
      return (
        <div className="flex flex-col gap-4">
          <ColumnPicker label="Colunas" columns={meta} selected={p.columns} onChange={(v) => set<"trim">({ columns: v })} emptyMeansAll />
          <Check label="Reduzir espaços repetidos no meio do texto" checked={p.collapse_internal} onChange={(v) => set<"trim">({ collapse_internal: v })} />
          <Check label="Trocar quebras de linha por espaço" checked={p.remove_line_breaks} onChange={(v) => set<"trim">({ remove_line_breaks: v })} />
        </div>
      );
    }
    case "std_text": {
      const p = params as ParamsMap["std_text"];
      return (
        <div className="flex flex-col gap-4">
          <ColumnPicker label="Colunas de texto" columns={meta} selected={p.columns} onChange={(v) => set<"std_text">({ columns: v })} />
          <div className="grid gap-3 sm:grid-cols-3">
            <Choice
              label="Maiúsculas/minúsculas"
              value={p.case}
              onChange={(v) => set<"std_text">({ case: v })}
              options={[
                { value: "none", label: "Não alterar" },
                { value: "upper", label: "MAIÚSCULAS" },
                { value: "lower", label: "minúsculas" },
                { value: "title", label: "Iniciais Maiúsculas" },
              ]}
            />
            <Check label="Remover acentos" checked={p.remove_accents} onChange={(v) => set<"std_text">({ remove_accents: v })} />
            <Check label="Limpar espaços" checked={p.trim} onChange={(v) => set<"std_text">({ trim: v })} />
          </div>
        </div>
      );
    }
    case "rename": {
      const p = params as ParamsMap["rename"];
      return (
        <div className="grid max-h-[46vh] gap-2 overflow-auto sm:grid-cols-2">
          {colsA.map((c) => (
            <Field key={c} label={c}>
              {(id) => (
                <Input id={id} placeholder="Manter o nome" maxLength={255} value={p.mapping[c] ?? ""} onChange={(e) => set<"rename">({ mapping: { ...p.mapping, [c]: e.target.value } })} />
              )}
            </Field>
          ))}
        </div>
      );
    }
    case "drop": {
      const p = params as ParamsMap["drop"];
      return <ColumnPicker label="Colunas a excluir da cópia" columns={meta} selected={p.columns} onChange={(v) => set<"drop">({ columns: v })} />;
    }
    case "reorder": {
      const p = params as ParamsMap["reorder"];
      const order = p.order.length ? [...p.order.filter((c) => colsA.includes(c)), ...colsA.filter((c) => !p.order.includes(c))] : colsA;
      return (
        <div className="flex flex-col gap-2">
          <OrderList label="Nova ordem das colunas" items={order} onChange={(v) => set<"reorder">({ order: v })} />
          <p className="text-xs text-muted">Use as setas para mover. A cópia terá as colunas nesta ordem.</p>
        </div>
      );
    }
    case "filter": {
      const p = params as ParamsMap["filter"];
      return <ConditionsEditor conditions={p.conditions} combinator={p.combinator} columns={colsA} onChange={(c, comb) => set<"filter">({ conditions: c, combinator: comb })} />;
    }
    case "conditional": {
      const p = params as ParamsMap["conditional"];
      return (
        <div className="flex flex-col gap-4">
          <ConditionsEditor conditions={p.conditions} combinator={p.combinator} columns={colsA} onChange={(c, comb) => set<"conditional">({ conditions: c, combinator: comb })} />
          <div>
            <p className="mb-2 text-sm font-medium">Somar (SOMASE/SOMASES)</p>
            <Rows
              items={p.sum_columns}
              min={0}
              max={10}
              make={() => ({ column: colsA[0] ?? "", type: "money" as const, money_style: "br" as const })}
              addLabel="Adicionar coluna para somar"
              onChange={(v) => set<"conditional">({ sum_columns: v })}
              render={(s, setS) => (
                <>
                  <ColumnSelect label="Coluna" value={s.column} columns={colsA} onChange={(v) => setS({ ...s, column: v ?? "" })} className="w-56" />
                  <Choice
                    label="Tipo"
                    value={s.type}
                    onChange={(v) => setS({ ...s, type: v })}
                    options={[
                      { value: "money", label: "Dinheiro" },
                      { value: "number", label: "Número" },
                    ]}
                    className="w-36"
                  />
                  {s.type === "money" && <Choice label="Formato" value={s.money_style} options={STYLES} onChange={(v) => setS({ ...s, money_style: v })} className="w-40" />}
                </>
              )}
            />
          </div>
          <ColumnSelect
            label="Detalhar por (opcional)"
            value={p.group_by}
            columns={colsA}
            allowNone
            noneLabel="Sem detalhamento — só o total"
            onChange={(v) => set<"conditional">({ group_by: v })}
            className="max-w-xs"
          />
          <p className="text-xs text-muted">A contagem (CONT.SE/CONT.SES) é sempre calculada.</p>
        </div>
      );
    }
    case "sort": {
      const p = params as ParamsMap["sort"];
      return (
        <Rows
          items={p.keys}
          max={5}
          make={() => ({ column: "", type: "text" as const, desc: false, money_style: "br" as const })}
          addLabel="Adicionar critério"
          onChange={(v) => set<"sort">({ keys: v })}
          render={(k, setK, i) => (
            <>
              <ColumnSelect label={`${i + 1}º critério`} value={k.column || null} columns={colsA} onChange={(v) => setK({ ...k, column: v ?? "" })} className="w-56" />
              <Choice label="Tipo" value={k.type} options={VALUE_TYPES} onChange={(v) => setK({ ...k, type: v })} className="w-32" />
              {k.type === "money" && <Choice label="Formato" value={k.money_style} options={STYLES} onChange={(v) => setK({ ...k, money_style: v })} className="w-40" />}
              <Choice
                label="Ordem"
                value={k.desc ? "desc" : "asc"}
                onChange={(v) => setK({ ...k, desc: v === "desc" })}
                options={[
                  { value: "asc", label: "Crescente" },
                  { value: "desc", label: "Decrescente" },
                ]}
                className="w-36"
              />
            </>
          )}
        />
      );
    }
    case "group": {
      const p = params as ParamsMap["group"];
      return (
        <div className="flex flex-col gap-4">
          <ColumnPicker
            label="Agrupar por (até 5 colunas)"
            columns={meta}
            selected={p.group_by}
            onChange={(v) => set<"group">({ group_by: v.slice(0, 5) })}
            hint={p.group_by.length === 0 ? "Nenhuma marcada = um único total geral." : `${p.group_by.length} nível(is) de agrupamento.`}
          />
          <div>
            <p className="mb-2 text-sm font-medium">Cálculos</p>
            <Rows
              items={p.aggregations}
              make={() => ({ func: "sum" as const, column: colsA[0] ?? null, type: "money" as const, money_style: "br" as const })}
              addLabel="Adicionar cálculo"
              onChange={(v) => set<"group">({ aggregations: v })}
              render={(a, setA) => (
                <>
                  <Choice label="Cálculo" value={a.func} options={AGGS} onChange={(v) => setA({ ...a, func: v })} className="w-52" />
                  {a.func !== "count" && <ColumnSelect label="Coluna" value={a.column} columns={colsA} onChange={(v) => setA({ ...a, column: v })} className="w-56" />}
                  {a.func !== "count" && a.func !== "count_non_empty" && (
                    <>
                      <Choice
                        label="Tipo"
                        value={a.type}
                        onChange={(v) => setA({ ...a, type: v })}
                        options={[
                          { value: "money", label: "Dinheiro" },
                          { value: "number", label: "Número" },
                        ]}
                        className="w-32"
                      />
                      {a.type === "money" && <Choice label="Formato" value={a.money_style} options={STYLES} onChange={(v) => setA({ ...a, money_style: v })} className="w-40" />}
                    </>
                  )}
                </>
              )}
            />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Check label="Incluir total geral" checked={p.include_total} onChange={(v) => set<"group">({ include_total: v })} />
            <Check label="Subtotais por nível" checked={p.subtotals} disabled={p.group_by.length < 2} onChange={(v) => set<"group">({ subtotals: v })} hint="Disponível com 2 ou mais colunas de agrupamento." />
            <Check label="Diferenciar maiúsculas e minúsculas" checked={p.case_sensitive} onChange={(v) => set<"group">({ case_sensitive: v })} />
            <Choice
              label="Ordem dos grupos"
              value={p.order}
              onChange={(v) => set<"group">({ order: v })}
              options={[
                { value: "key", label: "Alfabética" },
                { value: "first_seen", label: "Como aparecem no arquivo" },
              ]}
            />
          </div>
          <p className="text-xs text-muted">Médias e percentuais são arredondados em 2 casas, com arredondamento comercial (metade para cima). Somas são exatas, em centavos.</p>
        </div>
      );
    }
    case "compare": {
      const p = params as ParamsMap["compare"];
      return (
        <div className="flex flex-col gap-4">
          <KeyPairs keyLeft={p.key_left} keyRight={p.key_right} colsA={colsA} colsB={colsB} onChange={(l, r) => set<"compare">({ key_left: l, key_right: r })} />
          <div className="grid gap-3 sm:grid-cols-2">
            <Check label="Comparar valores e datas pelo tipo" hint="Ex.: 10,00 e 10 são iguais; 01/02/2025 e 2025-02-01 também." checked={p.typed} onChange={(v) => set<"compare">({ typed: v })} />
            {p.typed && <Choice label="Formato dos valores" value={p.money_style} options={STYLES} onChange={(v) => set<"compare">({ money_style: v })} />}
            <Check label="Listar também os registros iguais" checked={p.include_equal} onChange={(v) => set<"compare">({ include_equal: v })} />
            <Check label="Diferenciar maiúsculas e minúsculas" checked={p.case_sensitive} onChange={(v) => set<"compare">({ case_sensitive: v })} />
          </div>
          <p className="text-xs text-muted">São comparadas as colunas com o mesmo nome nas duas planilhas. Chaves repetidas são sinalizadas, nunca pareadas ao acaso.</p>
        </div>
      );
    }
    case "lookup": {
      const p = params as ParamsMap["lookup"];
      const bringable = colsB.filter((c) => !(p.key_right.length ? p.key_right : p.key_left).includes(c));
      return (
        <div className="flex flex-col gap-4">
          <KeyPairs keyLeft={p.key_left} keyRight={p.key_right} colsA={colsA} colsB={colsB} onChange={(l, r) => set<"lookup">({ key_left: l, key_right: r })} />
          <ColumnPicker
            label="Colunas a trazer de B"
            columns={bringable.map((name) => ({ name }))}
            selected={p.bring.map((b) => b.column)}
            onChange={(v) => set<"lookup">({ bring: v.map((column) => p.bring.find((b) => b.column === column) ?? { column, as_name: null }) })}
          />
          <div className="grid gap-3 sm:grid-cols-2">
            <Choice
              label="Se a chave se repetir em B"
              value={p.on_duplicate}
              onChange={(v) => set<"lookup">({ on_duplicate: v })}
              options={[
                { value: "none", label: "Não trazer nada e sinalizar" },
                { value: "first", label: "Usar a primeira ocorrência" },
                { value: "last", label: "Usar a última ocorrência" },
              ]}
            />
            <Field label="Valor quando não encontrar" hint="Vazio por padrão (como SEERRO).">
              {(id, d) => <Input id={id} aria-describedby={d} maxLength={100} value={p.missing_value} onChange={(e) => set<"lookup">({ missing_value: e.target.value })} />}
            </Field>
            <Check label="Adicionar coluna “Resultado da busca”" checked={p.status_column} onChange={(v) => set<"lookup">({ status_column: v })} />
            <Check label="Diferenciar maiúsculas e minúsculas" checked={p.case_sensitive} onChange={(v) => set<"lookup">({ case_sensitive: v })} />
          </div>
        </div>
      );
    }
    default:
      return null;
  }
}
