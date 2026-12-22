import {
  ArchiveRestore,
  Bot,
  Cpu,
  Database,
  FlaskConical,
  Monitor,
  Moon,
  Palette,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sun,
  User,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader, PageHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Select } from "@/components/ui/Field";
import { ProgressBar } from "@/components/ui/States";
import {
  call,
  cancel,
  EngineError,
  restartEngine,
  useEngineStore,
} from "@/services/engine/client";
import { switchWorkspace } from "@/services/workspace";
import { type Theme, useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { formatInt } from "@/utils/format";
import { AISection } from "./AISection";
import { BackupSection } from "./BackupSection";

const VOLUMES = [100, 1_000, 10_000, 50_000, 100_000];

type SectionId =
  "geral" | "dados" | "backup" | "ai" | "sistema" | "privacidade";
const SECTIONS: { id: SectionId; label: string; icon: ReactNode }[] = [
  { id: "geral", label: "Aparência e ambiente", icon: <Palette /> },
  { id: "dados", label: "Dados e demonstração", icon: <Database /> },
  { id: "backup", label: "Backup e restauração", icon: <ArchiveRestore /> },
  { id: "ai", label: "Assistente de IA", icon: <Bot /> },
  { id: "sistema", label: "Motor de processamento", icon: <Cpu /> },
  {
    id: "privacidade",
    label: "Privacidade e segurança",
    icon: <ShieldCheck />,
  },
];

function Choice({
  active,
  onClick,
  icon,
  title,
  description,
}: {
  active: boolean;
  onClick: () => void;
  icon: ReactNode;
  title: string;
  description: string;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cx(
        "flex min-w-0 flex-1 items-start gap-3 rounded-lg border p-3 text-left transition-colors",
        active
          ? "border-primary bg-primary-soft"
          : "border-border hover:border-border-strong hover:bg-surface-hover",
      )}
    >
      <span
        className={cx(
          "mt-0.5 shrink-0 [&_svg]:size-4",
          active ? "text-primary" : "text-muted",
        )}
      >
        {icon}
      </span>
      <span className="min-w-0">
        <span className="block font-medium">{title}</span>
        <span className="block text-sm text-muted">{description}</span>
      </span>
    </button>
  );
}

function DemoSection() {
  const workspace = useUi((s) => s.workspace);
  const toast = useUi((s) => s.toast);
  const bumpData = useUi((s) => s.bumpData);
  const navigate = useUi((s) => s.navigate);
  const [volume, setVolume] = useState(1_000);
  const [busy, setBusy] = useState<null | {
    id: string | null;
    stage: string;
    done: number;
    total: number;
  }>(null);
  const [confirmReset, setConfirmReset] = useState(false);

  const load = async (replace: boolean) => {
    setBusy({ id: null, stage: "Iniciando", done: 0, total: 0 });
    try {
      const r = await call<{ run_id: number }>(
        "demo.load",
        { volume, replace },
        {
          label: "Carregando demonstração",
          onStart: (id) => setBusy((b) => (b ? { ...b, id } : b)),
          onProgress: (p) => setBusy((b) => (b ? { ...b, ...p } : b)),
        },
      );
      bumpData();
      toast({
        tone: "success",
        title: replace ? "Demonstração restaurada" : "Demonstração carregada",
        description: `${formatInt(volume)} pagamentos fictícios conciliados.`,
        action: {
          label: "Ver resultado",
          onClick: () => navigate("reconciliation", { run: String(r.run_id) }),
        },
      });
    } catch (e) {
      const err =
        e instanceof EngineError
          ? e
          : new EngineError("internal_error", String(e));
      if (err.code !== "cancelled")
        toast({
          tone: "error",
          title: "Não foi possível carregar a demonstração",
          description: err.message,
        });
      else toast({ tone: "info", title: "Carregamento cancelado" });
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card>
      <CardHeader
        title="Demonstração"
        description="Dados 100% fictícios, gerados localmente, em um banco separado dos seus dados pessoais."
      />
      <div className="flex flex-col gap-4 p-4">
        {workspace !== "demo" ? (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-surface-2 p-3 text-sm">
            <span className="text-muted">
              Para carregar dados de demonstração, mude para o ambiente de
              demonstração.
            </span>
            <Button
              size="sm"
              icon={<FlaskConical className="size-4" />}
              onClick={() => void switchWorkspace("demo")}
            >
              Abrir demonstração
            </Button>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-3">
              <Field label="Volume de pagamentos fictícios">
                {(id) => (
                  <Select
                    id={id}
                    value={volume}
                    onChange={(e) => setVolume(Number(e.target.value))}
                    disabled={busy !== null}
                    className="w-48"
                  >
                    {VOLUMES.map((v) => (
                      <option key={v} value={v}>
                        {formatInt(v)} pagamentos
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Button
                variant="primary"
                icon={<FlaskConical className="size-4" />}
                disabled={busy !== null}
                onClick={() => void load(false)}
              >
                Carregar demonstração
              </Button>
              <Button
                icon={<RotateCcw className="size-4" />}
                disabled={busy !== null}
                onClick={() => setConfirmReset(true)}
              >
                Restaurar demonstração
              </Button>
            </div>
            {busy && (
              <div className="flex items-center gap-3 rounded-lg border border-border p-3">
                <div className="min-w-0 flex-1">
                  <div className="mb-1.5 text-sm">{busy.stage}…</div>
                  <ProgressBar
                    done={busy.done}
                    total={busy.total}
                    label="Progresso da demonstração"
                  />
                </div>
                {busy.id && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => cancel(busy.id!)}
                  >
                    Cancelar
                  </Button>
                )}
              </div>
            )}
          </>
        )}
      </div>
      <Dialog
        open={confirmReset}
        onOpenChange={setConfirmReset}
        size="sm"
        title="Restaurar demonstração?"
        description="Os dados fictícios atuais serão apagados e gerados novamente."
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmReset(false)}>
              Cancelar
            </Button>
            <Button
              variant="primary"
              onClick={() => {
                setConfirmReset(false);
                void load(true);
              }}
            >
              Restaurar
            </Button>
          </>
        }
      >
        <p className="text-base text-muted">
          A restauração afeta <strong className="text-text">somente</strong> o
          banco da demonstração. Seus dados pessoais ficam em outro arquivo e
          não são tocados.
        </p>
      </Dialog>
    </Card>
  );
}

export default function SettingsPage() {
  const theme = useUi((s) => s.theme);
  const setTheme = useUi((s) => s.setTheme);
  const workspace = useUi((s) => s.workspace);
  const status = useEngineStore((s) => s.status);
  const version = useEngineStore((s) => s.version);
  const params = useUi((s) => s.route.params);
  const navigate = useUi((s) => s.navigate);
  const section: SectionId = SECTIONS.some((x) => x.id === params.section)
    ? (params.section as SectionId)
    : "geral";

  const themes: {
    key: Theme;
    title: string;
    description: string;
    icon: ReactNode;
  }[] = [
    { key: "light", title: "Claro", description: "Fundo claro", icon: <Sun /> },
    {
      key: "dark",
      title: "Escuro",
      description: "Fundo escuro",
      icon: <Moon />,
    },
    {
      key: "system",
      title: "Sistema",
      description: "Segue o Windows",
      icon: <Monitor />,
    },
  ];

  const statusLabel = {
    ready: "Em execução",
    connecting: "Iniciando",
    crashed: "Encerrado com falha",
    unavailable: "Indisponível",
  }[status];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Configurações"
        description="Preferências deste computador. Nenhuma configuração é enviada para fora da máquina."
      />
      <div className="grid gap-5 lg:grid-cols-[14rem_minmax(0,1fr)]">
        <nav
          aria-label="Seções das configurações"
          className="lg:sticky lg:top-0 lg:self-start"
        >
          <ul className="flex gap-1 overflow-x-auto lg:flex-col">
            {SECTIONS.map((x) => (
              <li key={x.id} className="shrink-0">
                <button
                  type="button"
                  aria-current={section === x.id ? "page" : undefined}
                  onClick={() => navigate("settings", { section: x.id })}
                  className={cx(
                    "flex h-9 w-full items-center gap-2.5 rounded-md px-2.5 text-left text-sm font-medium whitespace-nowrap transition-colors [&_svg]:size-4",
                    section === x.id
                      ? "bg-primary-soft text-primary"
                      : "text-muted hover:bg-surface-hover hover:text-text",
                  )}
                >
                  {x.icon}
                  {x.label}
                </button>
              </li>
            ))}
          </ul>
        </nav>
        <div className="flex max-w-4xl min-w-0 flex-col gap-5">
          {section === "geral" && (
            <>
              <Card>
                <CardHeader title="Aparência" />
                <div
                  className="flex flex-wrap gap-3 p-4"
                  role="group"
                  aria-label="Tema"
                >
                  {themes.map((t) => (
                    <Choice
                      key={t.key}
                      active={theme === t.key}
                      onClick={() => setTheme(t.key)}
                      icon={t.icon}
                      title={t.title}
                      description={t.description}
                    />
                  ))}
                </div>
              </Card>

              <Card>
                <CardHeader
                  title="Ambiente"
                  description="Os ambientes usam bancos de dados separados e nunca se misturam."
                />
                <div
                  className="flex flex-wrap gap-3 p-4"
                  role="group"
                  aria-label="Ambiente ativo"
                >
                  <Choice
                    active={workspace === "personal"}
                    onClick={() =>
                      workspace !== "personal" &&
                      void switchWorkspace("personal")
                    }
                    icon={<User />}
                    title="Pessoal"
                    description="Somente os arquivos que você importa."
                  />
                  <Choice
                    active={workspace === "demo"}
                    onClick={() =>
                      workspace !== "demo" && void switchWorkspace("demo")
                    }
                    icon={<FlaskConical />}
                    title="Demonstração"
                    description="Dados fictícios para explorar o sistema."
                  />
                </div>
              </Card>
            </>
          )}

          {section === "dados" && <DemoSection />}

          {section === "backup" && <BackupSection />}

          {section === "sistema" && (
            <Card>
              <CardHeader
                title="Motor de processamento"
                description="Processo local que lê planilhas, concilia e gera relatórios. Não abre portas de rede."
              />
              <div className="flex flex-wrap items-center justify-between gap-3 p-4 text-sm">
                <div className="flex items-center gap-3">
                  <Cpu className="size-4 text-muted" aria-hidden />
                  <span>
                    {statusLabel}
                    {version && (
                      <span className="text-muted"> · versão {version}</span>
                    )}
                  </span>
                </div>
                <Button
                  size="sm"
                  icon={<RefreshCw className="size-4" />}
                  onClick={restartEngine}
                >
                  Reiniciar motor
                </Button>
              </div>
            </Card>
          )}

          {section === "ai" && <AISection />}

          {section === "privacidade" && (
            <Card>
              <CardHeader title="Privacidade e segurança" />
              <ul className="flex flex-col gap-2 p-4 text-sm text-muted">
                {[
                  "Funciona sem internet. Não há telemetria, anúncios ou rastreamento.",
                  "Os dados ficam em bancos SQLite locais na pasta do aplicativo. O banco não é criptografado: proteja sua conta do Windows.",
                  "Arquivos importados nunca são alterados; relatórios são gravados como arquivos novos.",
                  "Fórmulas e macros de planilhas nunca são executadas.",
                  "O FinDesk não movimenta dinheiro, não acessa bancos e não realiza pagamentos.",
                  "O assistente de IA usa somente o Ollama local (127.0.0.1); nenhuma planilha, documento ou conversa é enviada para a internet.",
                ].map((t) => (
                  <li key={t} className="flex gap-2">
                    <ShieldCheck
                      className="mt-0.5 size-4 shrink-0 text-success"
                      aria-hidden
                    />
                    <span>{t}</span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
