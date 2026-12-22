import { ChevronDown, PanelLeftClose, PanelLeftOpen, Star } from "lucide-react";
import { useState } from "react";
import { VISIBLE_ROUTES as ROUTES, type RouteDef } from "@/app/routes";
import type { PageId } from "@/stores/ui";
import { Tooltip } from "@/components/ui/Tooltip";
import { useUi } from "@/stores/ui";
import { cx } from "@/utils/cx";
import { LogoMark } from "./Logo";

const SECTIONS: { id: RouteDef["section"]; label: string }[] = [
  { id: "principal", label: "Principal" },
  { id: "ferramentas", label: "Ferramentas" },
  { id: "financeiro", label: "Financeiro" },
  { id: "analise", label: "Análise" },
];

// Preferências do menu (seções recolhidas e favoritos): só interface, nunca dados.
const NAV_KEY = "findesk.nav.v1";
interface NavPrefs {
  closed: string[];
  favorites: PageId[];
}
function loadNav(): NavPrefs {
  try {
    const p = JSON.parse(localStorage.getItem(NAV_KEY) ?? "{}") as Partial<NavPrefs>;
    return { closed: Array.isArray(p.closed) ? p.closed : [], favorites: Array.isArray(p.favorites) ? p.favorites : [] };
  } catch {
    return { closed: [], favorites: [] };
  }
}

function NavItem({
  route,
  active,
  collapsed,
  favorite,
  onFavorite,
}: {
  route: RouteDef;
  active: boolean;
  collapsed: boolean;
  favorite?: boolean;
  onFavorite?: () => void;
}) {
  const navigate = useUi((s) => s.navigate);
  const Icon = route.icon;
  return (
    <div className="group relative">
      <Tooltip content={route.label} side="right" disabled={!collapsed}>
        <button
          type="button"
          onClick={() => navigate(route.id)}
          aria-current={active ? "page" : undefined}
          aria-label={collapsed ? route.label : undefined}
          className={cx(
            "relative flex h-9 w-full items-center gap-3 rounded-md text-base font-medium transition-colors",
            collapsed ? "justify-center px-0" : "pr-8 pl-2.5",
            active ? "bg-primary-soft text-primary" : "text-muted hover:bg-surface-hover hover:text-text",
          )}
        >
          {active && <span aria-hidden className="absolute top-2 bottom-2 -left-2 w-[3px] rounded-r bg-primary" />}
          <Icon className="size-[18px] shrink-0" aria-hidden />
          {!collapsed && <span className="truncate">{route.label}</span>}
        </button>
      </Tooltip>
      {!collapsed && onFavorite && (
        <button
          type="button"
          onClick={onFavorite}
          aria-label={favorite ? `Remover ${route.label} dos favoritos` : `Adicionar ${route.label} aos favoritos`}
          aria-pressed={favorite}
          className={cx(
            "absolute top-1/2 right-1.5 -translate-y-1/2 rounded p-1 text-subtle transition-opacity hover:text-warning focus-visible:opacity-100",
            favorite ? "opacity-100 text-warning" : "opacity-0 group-hover:opacity-100",
          )}
        >
          <Star className={cx("size-3.5", favorite && "fill-current")} aria-hidden />
        </button>
      )}
    </div>
  );
}

function SectionHeader({ label, open, onToggle, collapsed }: { label: string; open: boolean; onToggle: () => void; collapsed: boolean }) {
  if (collapsed) return <div aria-hidden className="mx-2 my-1.5 border-t border-border" />;
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={open}
      className="mt-2 flex h-7 w-full items-center gap-1 rounded px-2.5 text-[11px] font-semibold tracking-wider text-subtle uppercase hover:text-muted"
    >
      <span className="flex-1 text-left">{label}</span>
      <ChevronDown className={cx("size-3.5 transition-transform", !open && "-rotate-90")} aria-hidden />
    </button>
  );
}

export function Sidebar() {
  const collapsed = useUi((s) => s.sidebarCollapsed);
  const toggle = useUi((s) => s.toggleSidebar);
  const page = useUi((s) => s.route.page);
  const [nav, setNav] = useState<NavPrefs>(loadNav);
  const save = (next: NavPrefs) => {
    setNav(next);
    try {
      localStorage.setItem(NAV_KEY, JSON.stringify(next));
    } catch {
      // Sem armazenamento local: as preferências valem só nesta sessão.
    }
  };
  const toggleSection = (id: string) => save({ ...nav, closed: nav.closed.includes(id) ? nav.closed.filter((x) => x !== id) : [...nav.closed, id] });
  const toggleFavorite = (id: PageId) => save({ ...nav, favorites: nav.favorites.includes(id) ? nav.favorites.filter((x) => x !== id) : [...nav.favorites, id] });
  const favorites = nav.favorites.map((id) => ROUTES.find((r) => r.id === id)).filter((r): r is RouteDef => Boolean(r));
  const system = ROUTES.filter((r) => r.section === "sistema");
  const groups = [
    ...(favorites.length ? [{ id: "favoritos", label: "Favoritos", routes: favorites }] : []),
    ...SECTIONS.map((sec) => ({ id: sec.id, label: sec.label, routes: ROUTES.filter((r) => r.section === sec.id) })),
  ].filter((g) => g.routes.length > 0);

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
      <nav aria-label="Módulos" className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto px-2 pb-3">
        {groups.map((g) => {
          const open = collapsed || !nav.closed.includes(g.id);
          return (
            <div key={g.id} role="group" aria-label={g.label} className="flex flex-col gap-0.5">
              <SectionHeader label={g.label} open={open} onToggle={() => toggleSection(g.id)} collapsed={collapsed} />
              {open &&
                g.routes.map((r) => (
                  <NavItem
                    key={`${g.id}-${r.id}`}
                    route={r}
                    active={page === r.id}
                    collapsed={collapsed}
                    favorite={nav.favorites.includes(r.id)}
                    onFavorite={() => toggleFavorite(r.id)}
                  />
                ))}
            </div>
          );
        })}
      </nav>
      <div role="group" aria-label="Sistema" className="flex flex-col gap-0.5 border-t border-border px-2 py-2">
        {system.map((r) => (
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
