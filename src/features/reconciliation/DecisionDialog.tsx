import { useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Textarea } from "@/components/ui/Field";
import { call, EngineError } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { formatInt } from "@/utils/format";

export type DecisionKind = "reconciled" | "in_review" | "rejected" | "revert";

const COPY: Record<DecisionKind, { title: string; action: string; text: string }> = {
  reconciled: { title: "Aceitar como conciliado", action: "Aceitar", text: "O registro passará a contar como conciliado. A situação calculada original fica preservada na trilha de auditoria." },
  in_review: { title: "Marcar para revisão", action: "Marcar", text: "O registro ficará sinalizado como “Em revisão”." },
  rejected: { title: "Rejeitar registro", action: "Rejeitar", text: "O registro será marcado como rejeitado e deixará de contar como pendência." },
  revert: { title: "Reverter decisão manual", action: "Reverter", text: "O registro volta à situação calculada pelo motor." },
};

export function DecisionDialog({
  open,
  onOpenChange,
  runId,
  groupNos,
  kind,
  onDone,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  runId: number;
  groupNos: number[];
  kind: DecisionKind;
  onDone: () => void;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const copy = COPY[kind];

  useEffect(() => {
    if (open) {
      setText("");
      setError(null);
    }
  }, [open]);

  const valid = text.trim().length >= 5;
  const submit = async () => {
    if (!valid) {
      setError("Descreva o motivo com pelo menos 5 caracteres.");
      return;
    }
    setBusy(true);
    try {
      const r = await call<{ changed: number }>("recon.decide", { run_id: runId, group_nos: groupNos, new_status: kind, justification: text.trim() });
      toast({ tone: "success", title: `${formatInt(r.changed)} registro(s) atualizado(s)`, description: "Decisão registrada na trilha de auditoria." });
      bumpData();
      onDone();
      onOpenChange(false);
    } catch (e) {
      setError((e as EngineError).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      size="sm"
      dismissible={!busy}
      title={copy.title}
      description={`${formatInt(groupNos.length)} registro(s) selecionado(s)`}
      footer={
        <>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={busy}>
            Cancelar
          </Button>
          <Button variant={kind === "rejected" ? "danger" : "primary"} onClick={submit} loading={busy}>
            {copy.action}
          </Button>
        </>
      }
    >
      <p className="mb-4 text-sm text-muted">{copy.text}</p>
      <Field label="Justificativa *" hint="Obrigatória. Fica registrada com data e hora e não pode ser alterada depois." error={error}>
        {(id, d) => (
          <Textarea
            id={id}
            aria-describedby={d}
            aria-invalid={Boolean(error) || undefined}
            autoFocus
            maxLength={1000}
            rows={4}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              if (error) setError(null);
            }}
            placeholder="Ex.: diferença confirmada com o extrato bancário de 03/12."
          />
        )}
      </Field>
    </Dialog>
  );
}
