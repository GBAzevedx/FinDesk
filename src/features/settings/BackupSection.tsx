import {
  AlertTriangle,
  Archive,
  CheckCircle2,
  Clock,
  Download,
  FolderOpen,
  HardDrive,
  History,
  Info,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  ShieldQuestion,
  XCircle,
} from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Select } from "@/components/ui/Field";
import {
  EmptyState,
  ErrorState,
  ProgressBar,
  Skeleton,
} from "@/components/ui/States";
import { useEngineQuery } from "@/hooks/useEngineQuery";
import { call, EngineError, getTransport } from "@/services/engine/client";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatBytes, formatDateTime, formatRelative } from "@/utils/format";

// ------------------------------------------------------------------ tipos (espelham engine/findesk/backup/service.py)

type Ws = "personal" | "demo";
type Kind = "manual" | "auto" | "safety";
type Location = "default" | "custom";

interface DirInfo {
  location: Location;
  display: string | null;
  available: boolean;
  free_bytes: number | null;
  total_bytes: number | null;
  used_bytes: number;
  count: number;
  error?: { code: string; message: string };
}

interface LastResult {
  at: string;
  ok: boolean;
  kind: Kind;
  name: string | null;
  location: Location | null;
  error_code: string | null;
  error_message: string | null;
}

interface BackupStatus {
  app_version: string;
  schema_version: number;
  settings: {
    auto_enabled: boolean;
    on_open: boolean;
    interval_hours: number;
    retention: number;
    destination: Location;
    has_custom_dir: boolean;
  };
  intervals: number[];
  destination: DirInfo;
  default: DirInfo | null;
  last: LastResult | null;
  last_success_at: string | null;
  last_auto_at: string | null;
  last_restore_at: string | null;
  next_auto_at: string | null;
  workspaces: Record<Ws, { exists: boolean; size: number }>;
  has_receipts: boolean;
  has_ai_settings: boolean;
  busy: boolean;
  depends_on_app_open: boolean;
}

interface BackupItem {
  id: string;
  location: Location;
  name: string;
  size: number;
  kind: Kind | null;
  created_at: string | null;
  valid: boolean;
  workspaces: Ws[];
  app_version: string | null;
  schema_version: number | null;
  has_settings: boolean;
  receipts: number;
  newer_schema: boolean;
  verified: { ok: boolean; at: string } | null;
  error: { code: string; message: string } | null;
}

interface BackupList {
  items: BackupItem[];
  custom_error: { code: string; message: string } | null;
}

interface VerifyResult {
  ok: boolean;
  newer_schema: boolean;
  problems: { code: string; message: string }[];
}

interface RestoreResult {
  restored: Ws[];
  safety_backup: string | null;
  migrated_from: Partial<Record<Ws, number>>;
  settings_restored: boolean;
  receipts: { added: number; kept: number } | null;
}

interface CreateResult {
  name: string;
  location: Location;
  size: number;
  deleted: string[];
  warnings: string[];
}

type Busy = { key: string; stage: string; done: number; total: number } | null;

const LONG = 30 * 60_000;
const WS_LABEL: Record<Ws, string> = {
  personal: "Pessoal",
  demo: "Demonstração",
};
const KIND_META: Record<Kind, { label: string; tone: Tone }> = {
  manual: { label: "Manual", tone: "primary" },
  auto: { label: "Automático", tone: "info" },
  safety: { label: "Segurança", tone: "warning" },
};
const INTERVAL_LABEL: Record<number, string> = {
  0: "Somente ao abrir o FinDesk",
  6: "A cada 6 horas",
  12: "A cada 12 horas",
  24: "Uma vez por dia",
  72: "A cada 3 dias",
  168: "Uma vez por semana",
};
const RETENTION = [3, 5, 10, 20, 30, 50];

/** Dica extra para os erros que o usuário consegue resolver sozinho. */
const HINT: Record<string, string> = {
  backup_dir_unavailable:
    "Conecte o disco ou escolha outra pasta. Você também pode voltar a usar a pasta padrão.",
  disk_full: "Libere espaço no disco de destino ou escolha outra pasta.",
  file_locked: "Feche o programa que está usando o arquivo e tente novamente.",
  permission_denied:
    "Escolha uma pasta em que você tenha permissão de gravação.",
  operation_in_progress:
    "Aguarde a operação terminar (ou cancele-a) e tente novamente.",
  backup_busy: "Aguarde o backup ou a restauração em andamento.",
};

function errorText(e: unknown): {
  message: string;
  hint?: string;
  code: string;
} {
  const err =
    e instanceof EngineError ? e : new EngineError("internal_error", String(e));
  return { message: err.message, hint: HINT[err.code], code: err.code };
}

// ------------------------------------------------------------------ pequenos componentes

function Row({
  icon,
  label,
  children,
}: {
  icon: ReactNode;
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="flex items-start gap-3 py-2">
      <span className="mt-0.5 shrink-0 text-muted [&_svg]:size-4">{icon}</span>
      <span className="w-36 shrink-0 text-sm text-muted">{label}</span>
      <span className="min-w-0 flex-1 text-sm break-words">{children}</span>
    </div>
  );
}

function Switch({
  checked,
  onChange,
  label,
  description,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  description: string;
  disabled?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-4 py-2">
      <span className="min-w-0">
        <span className="block text-sm font-medium">{label}</span>
        <span className="block text-sm text-muted">{description}</span>
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cx(
          "relative mt-0.5 h-5 w-9 shrink-0 rounded-full transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-not-allowed disabled:opacity-50",
          checked ? "bg-primary" : "bg-border-strong",
        )}
      >
        <span
          aria-hidden
          className={cx(
            "absolute top-0.5 left-0 size-4 rounded-full bg-white shadow transition-transform",
            checked ? "translate-x-[18px]" : "translate-x-0.5",
          )}
        />
      </button>
    </div>
  );
}

function Check({
  checked,
  onChange,
  children,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  children: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label
      className={cx(
        "flex cursor-pointer items-start gap-2.5 text-sm",
        disabled && "cursor-not-allowed opacity-60",
      )}
    >
      <input
        type="checkbox"
        className="mt-0.5 size-4 shrink-0 accent-primary"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="min-w-0">{children}</span>
    </label>
  );
}

function VerifiedBadge({ item }: { item: BackupItem }) {
  if (!item.valid)
    return (
      <Badge tone="danger" icon={<XCircle className="size-3.5" aria-hidden />}>
        Danificado
      </Badge>
    );
  if (item.newer_schema)
    return (
      <Badge
        tone="warning"
        icon={<AlertTriangle className="size-3.5" aria-hidden />}
      >
        Versão mais nova
      </Badge>
    );
  if (!item.verified)
    return (
      <Badge
        tone="neutral"
        icon={<ShieldQuestion className="size-3.5" aria-hidden />}
      >
        Não verificado
      </Badge>
    );
  return item.verified.ok ? (
    <Badge
      tone="success"
      icon={<CheckCircle2 className="size-3.5" aria-hidden />}
    >
      Verificado
    </Badge>
  ) : (
    <Badge tone="danger" icon={<XCircle className="size-3.5" aria-hidden />}>
      Falhou na verificação
    </Badge>
  );
}

function SpaceText({ dir }: { dir: DirInfo }) {
  if (!dir.available)
    return (
      <span className="text-danger">
        {dir.error?.message ?? "Pasta indisponível."}
      </span>
    );
  return (
    <span className="tabular-nums">
      {formatBytes(dir.used_bytes)} em {dir.count}{" "}
      {dir.count === 1 ? "backup" : "backups"}
      {dir.free_bytes != null && (
        <span className="text-muted">
          {" "}
          · {formatBytes(dir.free_bytes)} livres no disco
        </span>
      )}
    </span>
  );
}

// ------------------------------------------------------------------ restauração

function RestoreDialog({
  item,
  status,
  onClose,
  onDone,
}: {
  item: BackupItem;
  status: BackupStatus;
  onClose: () => void;
  onDone: () => void;
}) {
  const toast = useUi((s) => s.toast);
  const workspace = useUi((s) => s.workspace);
  const [selected, setSelected] = useState<Ws[]>(() =>
    item.workspaces.includes(workspace)
      ? [workspace]
      : item.workspaces.slice(0, 1),
  );
  const [withSettings, setWithSettings] = useState(false);
  const [withFiles, setWithFiles] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<{ message: string; hint?: string } | null>(
    null,
  );

  const toggle = (w: Ws, on: boolean) =>
    setSelected((s) =>
      on ? [...new Set([...s, w])] : s.filter((x) => x !== w),
    );

  const run = async () => {
    setBusy({ key: "restore", stage: "Iniciando", done: 0, total: 0 });
    setError(null);
    try {
      const r = await call<RestoreResult>(
        "backup.restore",
        {
          location: item.location,
          name: item.name,
          workspaces: selected,
          restore_files: withFiles,
          restore_settings: withSettings,
          confirm: true,
        },
        {
          label: "Restaurando backup",
          timeoutMs: LONG,
          onProgress: (p) => setBusy((b) => (b ? { ...b, ...p } : b)),
        },
      );
      const migrated = Object.keys(r.migrated_from).length > 0;
      toast({
        tone: "success",
        title: "Backup restaurado",
        description: `${r.restored.map((w) => WS_LABEL[w]).join(" e ")} restaurado(s).${r.safety_backup ? " O estado anterior foi guardado num backup de segurança." : ""}${migrated ? " O banco foi atualizado para a versão atual." : ""}`,
      });
      onDone();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Dialog
      open
      onOpenChange={(o) => !o && !busy && onClose()}
      dismissible={!busy}
      size="md"
      title="Restaurar backup"
      description={`Backup ${item.kind ? KIND_META[item.kind].label.toLowerCase() : ""} de ${formatDateTime(item.created_at)}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={!!busy}>
            Cancelar
          </Button>
          <Button
            variant="danger"
            icon={<RotateCcw className="size-4" />}
            loading={!!busy}
            disabled={!confirmed || selected.length === 0}
            onClick={() => void run()}
          >
            Restaurar
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-medium">
            Ambientes a restaurar
          </legend>
          {item.workspaces.map((w) => (
            <Check
              key={w}
              checked={selected.includes(w)}
              onChange={(v) => toggle(w, v)}
              disabled={!!busy}
            >
              <span className="font-medium">
                {w === "personal" ? "Dados pessoais" : "Demonstração"}
              </span>
              <span className="block text-muted">
                {status.workspaces[w].exists
                  ? `Os dados atuais deste ambiente (${formatBytes(status.workspaces[w].size)}) serão substituídos pelos do backup.`
                  : "Este ambiente ainda não existe neste computador e será criado a partir do backup."}
              </span>
            </Check>
          ))}
          {item.workspaces.length > 1 && (
            <p className="text-xs text-muted">
              Restaurar um ambiente nunca altera o outro.
            </p>
          )}
        </fieldset>

        {(item.has_settings || item.receipts > 0) && (
          <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-medium">Opcional</legend>
            {item.has_settings && (
              <Check
                checked={withSettings}
                onChange={setWithSettings}
                disabled={!!busy}
              >
                Restaurar também as configurações da Inteligência Artificial
              </Check>
            )}
            {item.receipts > 0 && (
              <Check
                checked={withFiles}
                onChange={setWithFiles}
                disabled={!!busy}
              >
                Restaurar comprovantes ausentes ({item.receipts} no backup){" "}
                <span className="text-muted">
                  — nenhum arquivo atual é sobrescrito ou apagado
                </span>
              </Check>
            )}
          </fieldset>
        )}

        <div className="flex gap-2.5 rounded-lg bg-surface-2 p-3 text-sm">
          <ShieldCheck
            className="mt-0.5 size-4 shrink-0 text-primary"
            aria-hidden
          />
          <p>
            Antes de substituir qualquer arquivo, o FinDesk{" "}
            <strong>verifica o backup</strong> (sha256 e integridade do banco) e{" "}
            <strong>cria automaticamente um backup de segurança</strong> do
            estado atual. Se algo falhar, o estado anterior é mantido.
          </p>
        </div>

        <Check checked={confirmed} onChange={setConfirmed} disabled={!!busy}>
          Entendo que os dados atuais dos ambientes selecionados serão
          substituídos pelos dados deste backup.
        </Check>

        {busy && (
          <div className="flex flex-col gap-1.5" aria-live="polite">
            <ProgressBar
              done={busy.done}
              total={busy.total}
              label="Andamento da restauração"
            />
            <span className="text-xs text-muted">{busy.stage}</span>
          </div>
        )}
        {error && (
          <div
            role="alert"
            className="rounded-lg bg-danger-soft p-3 text-sm text-danger"
          >
            <p className="font-medium">{error.message}</p>
            {error.hint && <p className="mt-0.5">{error.hint}</p>}
          </div>
        )}
      </div>
    </Dialog>
  );
}

// ------------------------------------------------------------------ seção

export function BackupSection() {
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const status = useEngineQuery<BackupStatus>("backup.status", {});
  const list = useEngineQuery<BackupList>("backup.list", {});
  const [busy, setBusy] = useState<Busy>(null);
  const [restoreItem, setRestoreItem] = useState<BackupItem | null>(null);
  // Somente no navegador de desenvolvimento: a pasta escolhida é temporária e os arquivos são baixados por este token.
  const [dirToken, setDirToken] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement | null>(null);
  const st = status.data;
  const transport = getTransport();

  const reload = () => {
    status.reload();
    list.reload();
  };

  const fail = (title: string, e: unknown) => {
    const t = errorText(e);
    if (t.code === "cancelled") return;
    toast({
      tone: "error",
      title,
      description: t.hint ? `${t.message} ${t.hint}` : t.message,
    });
  };

  const save = async (changes: Record<string, unknown>, ok?: string) => {
    setBusy({ key: "settings", stage: "", done: 0, total: 0 });
    try {
      await call("backup.settings.update", changes);
      if (ok) toast({ tone: "success", title: ok });
    } catch (e) {
      fail("Configuração não aplicada", e);
    } finally {
      setBusy(null);
      reload();
    }
  };

  const create = async () => {
    setBusy({ key: "create", stage: "Iniciando", done: 0, total: 0 });
    try {
      const r = await call<CreateResult>(
        "backup.create",
        {},
        {
          label: "Criando backup",
          timeoutMs: LONG,
          onProgress: (p) => setBusy((b) => (b ? { ...b, ...p } : b)),
        },
      );
      const url =
        r.location === "custom" && dirToken
          ? transport.downloadFromDirUrl(dirToken, r.name)
          : null;
      toast({
        tone: r.warnings.length ? "warning" : "success",
        title: "Backup criado e validado",
        description: [
          `${formatBytes(r.size)}.`,
          r.deleted.length
            ? `${r.deleted.length} backup(s) antigo(s) removido(s) pela retenção.`
            : "",
          ...r.warnings,
        ]
          .filter(Boolean)
          .join(" "),
        action: url
          ? {
              label: "Baixar",
              onClick: () => window.open(url, "_blank", "noopener"),
            }
          : undefined,
      });
    } catch (e) {
      fail("Não foi possível criar o backup", e);
    } finally {
      setBusy(null);
      reload();
    }
  };

  const chooseFolder = async () => {
    try {
      const dir = await transport.pickDirectory("output");
      if (!dir) return;
      if (transport.kind === "dev-bridge") setDirToken(dir.token);
      await save({ out_dir: dir.token }, "Pasta de backup definida");
    } catch (e) {
      fail("Não foi possível usar a pasta", e);
    }
  };

  const verify = async (item: BackupItem) => {
    setBusy({
      key: `verify:${item.id}`,
      stage: "Verificando",
      done: 0,
      total: 0,
    });
    try {
      const r = await call<VerifyResult>(
        "backup.verify",
        { location: item.location, name: item.name },
        {
          label: "Verificando backup",
          timeoutMs: LONG,
          onProgress: (p) => setBusy((b) => (b ? { ...b, ...p } : b)),
        },
      );
      if (r.ok)
        toast({
          tone: r.newer_schema ? "warning" : "success",
          title: "Backup íntegro",
          description: r.newer_schema
            ? "Íntegro, mas criado por uma versão mais nova do FinDesk: atualize o aplicativo para restaurá-lo."
            : "Hashes e integridade do banco conferidos.",
        });
      else
        toast({
          tone: "error",
          title: "O backup falhou na verificação",
          description: r.problems
            .slice(0, 2)
            .map((p) => p.message)
            .join(" "),
        });
    } catch (e) {
      fail("Não foi possível verificar", e);
    } finally {
      setBusy(null);
      list.reload();
    }
  };

  if (status.initialLoading) return <Skeleton className="h-72" />;
  if (status.error && !st) {
    return (
      <Card>
        <CardHeader title="Backup e restauração" />
        <ErrorState error={status.error} onRetry={reload} compact />
      </Card>
    );
  }
  if (!st) return null;

  const s = st.settings;
  const last = st.last;
  const working = busy !== null || st.busy;
  const items = list.data?.items ?? [];
  const nothingYet =
    !st.workspaces.personal.exists && !st.workspaces.demo.exists;

  return (
    <div ref={ref} id="backup" className="scroll-mt-6">
      <Card>
        <CardHeader
          title="Backup e restauração"
          description="Cópias completas e verificadas dos seus dados, gravadas neste computador ou numa pasta que você escolher. Nada é enviado pela internet."
          actions={
            last ? (
              <Badge
                tone={last.ok ? "success" : "danger"}
                icon={
                  last.ok ? (
                    <CheckCircle2 className="size-3.5" aria-hidden />
                  ) : (
                    <XCircle className="size-3.5" aria-hidden />
                  )
                }
              >
                {last.ok ? "Último backup concluído" : "Último backup falhou"}
              </Badge>
            ) : (
              <Badge tone="neutral">Nenhum backup ainda</Badge>
            )
          }
        />

        <div className="grid gap-x-8 p-4 xl:grid-cols-2">
          <div className="divide-y divide-border">
            <Row icon={<History />} label="Último backup">
              {last ? (
                <>
                  <span className="whitespace-nowrap">
                    {formatDateTime(last.at)}
                  </span>{" "}
                  <span className="text-muted">
                    ({formatRelative(last.at)} ·{" "}
                    {KIND_META[last.kind].label.toLowerCase()})
                  </span>
                  {!last.ok && (
                    <span className="mt-0.5 block text-danger">
                      {last.error_message}
                      {last.error_code && HINT[last.error_code] && (
                        <span className="block text-muted">
                          {HINT[last.error_code]}
                        </span>
                      )}
                    </span>
                  )}
                  {!last.ok && st.last_success_at && (
                    <span className="block text-muted">
                      Último concluído: {formatDateTime(st.last_success_at)}
                    </span>
                  )}
                </>
              ) : (
                <span className="text-muted">
                  Nenhum backup foi criado ainda.
                </span>
              )}
            </Row>
            <Row icon={<FolderOpen />} label="Destino">
              {s.destination === "default" ? (
                "Pasta de dados do FinDesk (padrão)"
              ) : (
                <span className="break-all">
                  {st.destination.display ?? "Pasta escolhida"}
                </span>
              )}
              {!st.destination.available && (
                <span className="block text-danger">
                  {st.destination.error?.message ?? "Pasta indisponível."}
                </span>
              )}
              {transport.kind === "dev-bridge" &&
                s.destination === "custom" && (
                  <span className="block text-xs text-muted">
                    No navegador de desenvolvimento, a pasta escolhida é
                    temporária: baixe os arquivos pelo botão “Baixar”.
                  </span>
                )}
            </Row>
            <Row icon={<HardDrive />} label="Espaço no destino">
              <SpaceText dir={st.destination} />
              {st.default && st.default.count > 0 && (
                <span className="block text-xs text-muted">
                  Pasta padrão: {formatBytes(st.default.used_bytes)} em{" "}
                  {st.default.count} backup(s), incluindo os de segurança.
                </span>
              )}
            </Row>
          </div>
          <div className="divide-y divide-border">
            <Row icon={<Clock />} label="Backup automático">
              {s.auto_enabled ? (
                <>
                  {INTERVAL_LABEL[s.interval_hours] ??
                    `A cada ${s.interval_hours} h`}
                  {s.interval_hours > 0 && s.on_open && " e ao abrir o FinDesk"}
                  {st.next_auto_at && (
                    <span className="block text-muted">
                      Próximo: por volta de {formatDateTime(st.next_auto_at)}{" "}
                      (com o FinDesk aberto)
                    </span>
                  )}
                </>
              ) : (
                <span className="text-muted">Desligado</span>
              )}
            </Row>
            <Row icon={<Archive />} label="Retenção">
              Manter os {s.retention} backups mais recentes no destino{" "}
              <span className="text-muted">
                (apaga somente backups criados pelo FinDesk)
              </span>
            </Row>
            <Row icon={<RotateCcw />} label="Última restauração">
              {st.last_restore_at ? (
                formatDateTime(st.last_restore_at)
              ) : (
                <span className="text-muted">Nenhuma</span>
              )}
            </Row>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 border-t border-border px-4 py-3">
          <Button
            variant="primary"
            size="sm"
            icon={<Archive className="size-4" />}
            loading={busy?.key === "create"}
            disabled={working || nothingYet}
            onClick={() => void create()}
          >
            Criar backup agora
          </Button>
          <Button
            size="sm"
            icon={<FolderOpen className="size-4" />}
            disabled={working}
            onClick={() => void chooseFolder()}
          >
            Escolher pasta…
          </Button>
          {s.destination === "custom" && (
            <Button
              size="sm"
              icon={<HardDrive className="size-4" />}
              disabled={working}
              onClick={() =>
                void save({ destination: "default" }, "Usando a pasta padrão")
              }
            >
              Usar pasta padrão
            </Button>
          )}
          <Button
            size="sm"
            variant="ghost"
            icon={<RefreshCw className="size-4" />}
            onClick={reload}
            disabled={working}
          >
            Atualizar
          </Button>
          {nothingYet && (
            <span className="text-sm text-muted">
              Ainda não há dados para copiar.
            </span>
          )}
        </div>
        {busy && busy.key !== "settings" && (
          <div className="flex flex-col gap-1.5 px-4 pb-3" aria-live="polite">
            <ProgressBar
              done={busy.done}
              total={busy.total}
              label="Andamento do backup"
            />
            <span className="text-xs text-muted">{busy.stage}</span>
          </div>
        )}

        <div className="grid gap-x-8 gap-y-2 border-t border-border p-4 lg:grid-cols-2">
          <div className="flex flex-col">
            <Switch
              checked={s.auto_enabled}
              disabled={working}
              onChange={(v) =>
                void save(
                  { auto_enabled: v },
                  v
                    ? "Backup automático ligado"
                    : "Backup automático desligado",
                )
              }
              label="Backup automático"
              description="Cria backups sozinho enquanto o FinDesk está aberto."
            />
            {s.interval_hours > 0 && (
              <Switch
                checked={s.on_open}
                disabled={working || !s.auto_enabled}
                onChange={(v) => void save({ on_open: v })}
                label="Também ao abrir o FinDesk"
                description="No máximo um backup por hora ao abrir o aplicativo."
              />
            )}
            <p className="mt-2 flex gap-2 text-sm text-muted">
              <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
              <span>
                O backup automático depende do FinDesk aberto: roda ao abrir o
                aplicativo e, se escolhido, periodicamente enquanto ele estiver
                aberto. Nenhuma tarefa agendada do Windows é criada e o FinDesk
                não inicia com o Windows.
              </span>
            </p>
          </div>
          <div className="grid content-start gap-4 sm:grid-cols-2">
            <Field label="Frequência">
              {(id) => (
                <Select
                  id={id}
                  value={String(s.interval_hours)}
                  disabled={working || !s.auto_enabled}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    void save(
                      v === 0
                        ? { interval_hours: 0, on_open: true }
                        : { interval_hours: v },
                    );
                  }}
                >
                  {st.intervals.map((h) => (
                    <option key={h} value={h}>
                      {INTERVAL_LABEL[h] ?? `A cada ${h} h`}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field
              label="Manter"
              hint="Backups de segurança (criados antes de restaurar) são mantidos à parte: os 5 mais recentes."
            >
              {(id) => (
                <Select
                  id={id}
                  value={String(s.retention)}
                  disabled={working}
                  onChange={(e) =>
                    void save({ retention: Number(e.target.value) })
                  }
                >
                  {[...new Set([...RETENTION, s.retention])]
                    .sort((a, b) => a - b)
                    .map((n) => (
                      <option key={n} value={n}>
                        {n} mais recentes
                      </option>
                    ))}
                </Select>
              )}
            </Field>
          </div>
        </div>

        <div className="border-t border-border">
          <div className="flex items-center justify-between gap-3 px-4 pt-3">
            <h3 className="text-sm font-semibold">Backups disponíveis</h3>
            {list.data?.custom_error && (
              <span className="text-sm text-danger">
                {list.data.custom_error.message}
              </span>
            )}
          </div>
          {list.initialLoading ? (
            <div className="flex flex-col gap-2 p-4">
              <Skeleton className="h-9" />
              <Skeleton className="h-9" />
            </div>
          ) : list.error && !list.data ? (
            <ErrorState error={list.error} onRetry={list.reload} compact />
          ) : items.length === 0 ? (
            <EmptyState
              icon={<Archive />}
              title="Nenhum backup ainda"
              description="Crie o primeiro backup agora. Ele inclui seus dados pessoais e a demonstração (se existir), já verificados."
              className="py-8"
            />
          ) : (
            <div className="overflow-x-auto px-4 pb-4">
              <table className="mt-2 w-full text-sm">
                <thead>
                  <tr className="border-b border-border text-left text-xs text-muted">
                    <th scope="col" className="py-2 pr-3 font-medium">
                      Data
                    </th>
                    <th scope="col" className="py-2 pr-3 font-medium">
                      Tipo
                    </th>
                    <th scope="col" className="py-2 pr-3 font-medium">
                      Ambientes
                    </th>
                    <th
                      scope="col"
                      className="py-2 pr-3 text-right font-medium"
                    >
                      Tamanho
                    </th>
                    <th scope="col" className="py-2 pr-3 font-medium">
                      Versão
                    </th>
                    <th scope="col" className="py-2 pr-3 font-medium">
                      Estado
                    </th>
                    <th scope="col" className="py-2 text-right font-medium">
                      <span className="sr-only">Ações</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {items.map((it) => {
                    const download =
                      it.location === "custom" && dirToken
                        ? transport.downloadFromDirUrl(dirToken, it.name)
                        : null;
                    const verifying = busy?.key === `verify:${it.id}`;
                    return (
                      <tr key={it.id}>
                        <td className="py-2 pr-3 whitespace-nowrap">
                          {it.created_at ? formatDateTime(it.created_at) : "—"}
                          <span className="block text-xs text-muted">
                            {it.location === "default"
                              ? "Pasta padrão"
                              : "Pasta escolhida"}
                          </span>
                        </td>
                        <td className="py-2 pr-3">
                          {it.kind ? (
                            <Badge tone={KIND_META[it.kind].tone}>
                              {KIND_META[it.kind].label}
                            </Badge>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="py-2 pr-3 whitespace-nowrap">
                          {it.workspaces.length
                            ? it.workspaces.map((w) => WS_LABEL[w]).join(", ")
                            : "—"}
                        </td>
                        <td className="py-2 pr-3 text-right whitespace-nowrap tabular-nums">
                          {formatBytes(it.size)}
                        </td>
                        <td className="py-2 pr-3 whitespace-nowrap text-muted">
                          {it.valid
                            ? `app ${it.app_version ?? "?"} · esquema ${it.schema_version ?? "?"}`
                            : "—"}
                        </td>
                        <td className="py-2 pr-3">
                          <VerifiedBadge item={it} />
                          {it.error && (
                            <span className="block text-xs text-danger">
                              {it.error.message}
                            </span>
                          )}
                        </td>
                        <td className="py-2 text-right whitespace-nowrap">
                          <div className="inline-flex gap-1.5">
                            {download && (
                              <a
                                href={download}
                                download={it.name}
                                className="inline-flex h-8 items-center gap-1.5 rounded-md border border-border px-3 text-sm font-medium hover:bg-surface-hover"
                              >
                                <Download className="size-4" aria-hidden />
                                Baixar
                              </a>
                            )}
                            <Button
                              size="sm"
                              variant="outline"
                              icon={<ShieldCheck className="size-4" />}
                              loading={verifying}
                              disabled={working || !it.valid}
                              onClick={() => void verify(it)}
                            >
                              Verificar
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              icon={<RotateCcw className="size-4" />}
                              disabled={
                                working ||
                                !it.valid ||
                                it.newer_schema ||
                                it.verified?.ok === false
                              }
                              title={
                                it.newer_schema
                                  ? "Criado por uma versão mais nova do FinDesk"
                                  : undefined
                              }
                              onClick={() => setRestoreItem(it)}
                            >
                              Restaurar
                            </Button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </Card>

      {restoreItem && (
        <RestoreDialog
          item={restoreItem}
          status={st}
          onClose={() => setRestoreItem(null)}
          onDone={() => {
            setRestoreItem(null);
            bumpData();
            reload();
          }}
        />
      )}
    </div>
  );
}
