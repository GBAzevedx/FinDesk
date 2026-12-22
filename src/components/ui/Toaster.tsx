import { AlertCircle, CheckCircle2, Info, TriangleAlert, X } from "lucide-react";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";

const ICONS = { success: CheckCircle2, error: AlertCircle, info: Info, warning: TriangleAlert };
const COLORS = { success: "text-success", error: "text-danger", info: "text-info", warning: "text-warning" };

export function Toaster() {
  const toasts = useUi((s) => s.toasts);
  const dismiss = useUi((s) => s.dismissToast);
  const collapsed = useUi((s) => s.sidebarCollapsed);
  // Canto inferior ESQUERDO do conteúdo (ao lado da barra lateral): nunca cobre o painel
  // lateral do registro nem as ações dele, que ficam à direita.
  return (
    <div
      aria-live="polite"
      aria-relevant="additions"
      style={{ left: (collapsed ? 60 : 232) + 16 }}
      className="pointer-events-none fixed bottom-4 z-[70] flex w-[320px] max-w-[calc(100vw-32px)] flex-col gap-2"
    >
      {toasts.map((t) => {
        const Icon = ICONS[t.tone];
        return (
          <div
            key={t.id}
            role={t.tone === "error" ? "alert" : "status"}
            className="pointer-events-auto flex items-start gap-3 rounded-lg border border-border bg-surface p-3 shadow-pop [animation:pop-in_160ms_ease-out]"
          >
            <Icon className={cx("mt-0.5 size-4 shrink-0", COLORS[t.tone])} aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="text-base font-medium">{t.title}</p>
              {t.description && <p className="mt-0.5 text-sm break-words text-muted">{t.description}</p>}
              {t.action && (
                <button
                  type="button"
                  className="mt-1.5 text-sm font-medium text-primary hover:underline"
                  onClick={() => {
                    t.action?.onClick();
                    dismiss(t.id);
                  }}
                >
                  {t.action.label}
                </button>
              )}
            </div>
            <button type="button" aria-label="Fechar notificação" onClick={() => dismiss(t.id)} className="rounded p-0.5 text-muted hover:text-text">
              <X className="size-4" aria-hidden />
            </button>
          </div>
        );
      })}
    </div>
  );
}
