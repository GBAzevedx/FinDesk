import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { ROUTES, type RouteDef } from "@/app/routes";
import { Tooltip } from "@/components/ui/Tooltip";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { LogoMark } from "./Logo";

function NavItem({ route, active, collapsed }: { route: RouteDef; active: boolean; collapsed: boolean }) {
  const navigate = useUi((s) => s.navigate);
  const Icon = route.icon;
  return (
    <Tooltip content={route.label} side="right" disabled={!collapsed}>
      <button
        type="button"
        onClick={() => navigate(route.id)}
        aria-current={active ? "page" : undefined}
        aria-label={collapsed ? route.label : undefined}
        className={cx(
          "group relative flex h-9 w-full items-center gap-3 rounded-md text-base font-medium transition-colors",
          collapsed ? "justify-center px-0" : "px-2.5",
          active ? "bg-primary-soft text-primary" : "text-muted hover:bg-surface-hover hover:text-text",
        )}
      >
        {active && <span aria-hidden className="absolute top-2 bottom-2 -left-2 w-[3px] rounded-r bg-primary" />}
        <Icon className="size-[18px] shrink-0" aria-hidden />
        {!collapsed && <span className="truncate">{route.label}</span>}
      </button>
    </Tooltip>
  );
}

export function Sidebar() {
  const collapsed = useUi((s) => s.sidebarCollapsed);
  const toggle = useUi((s) => s.toggleSidebar);
  const page = useUi((s) => s.route.page);
  const main = ROUTES.filter((r) => r.group === "main");
  const footer = ROUTES.filter((r) => r.group === "footer");

  return (
    <aside
      aria-label="Navegação principal"
      className={cx(
        "flex h-full shrink-0 flex-col border-r border-border bg-surface transition-[width] duration-150",
        collapsed ? "w-[60px]" : "w-[232px]",
      )}
    >
      <div className={cx("flex h-14 shrink-0 items-center border-b border-border", collapsed ? "justify-center" : "gap-2.5 px-4")}>
        <LogoMark className="size-7 shrink-0" />
        {!collapsed && (
          <div className="min-w-0 leading-tight">
            <div className="truncate text-[15px] font-semibold tracking-tight">FinDesk</div>
            <div className="truncate text-[11px] text-subtle">Financial Automation Suite</div>
          </div>
        )}
      </div>
      <nav className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto px-2 py-3">
        {main.map((r) => (
          <NavItem key={r.id} route={r} active={page === r.id} collapsed={collapsed} />
        ))}
      </nav>
      <div className="flex flex-col gap-0.5 border-t border-border px-2 py-2">
        {footer.map((r) => (
          <NavItem key={r.id} route={r} active={page === r.id} collapsed={collapsed} />
        ))}
        <Tooltip content={collapsed ? "Expandir menu" : "Recolher menu"} side="right">
          <button
            type="button"
            onClick={toggle}
            aria-label={collapsed ? "Expandir menu" : "Recolher menu"}
            aria-expanded={!collapsed}
            className={cx(
              "flex h-9 w-full items-center gap-3 rounded-md text-base text-muted hover:bg-surface-hover hover:text-text",
              collapsed ? "justify-center" : "px-2.5",
            )}
          >
            {collapsed ? <PanelLeftOpen className="size-[18px]" aria-hidden /> : <PanelLeftClose className="size-[18px]" aria-hidden />}
            {!collapsed && <span>Recolher</span>}
          </button>
        </Tooltip>
      </div>
    </aside>
  );
}
