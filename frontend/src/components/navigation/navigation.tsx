import { Activity, BarChart3, ClipboardList, Users } from "lucide-react"
import { NavLink } from "react-router-dom"

import { DashboardBrand } from "@/components/brand/dashboard-brand"
import { cn } from "@/lib/utils"

const items = [
  { to: "/", label: "Visão Geral", icon: BarChart3 },
  { to: "/diagnostics", label: "Diagnóstico", icon: Activity },
  { to: "/audit", label: "Auditoria", icon: ClipboardList },
]

const adminItem = { to: "/admin/users", label: "Usuários", icon: Users }

export function SidebarNavigation({ isAdmin }: { isAdmin: boolean }) {
  const visibleItems = isAdmin ? [...items, adminItem] : items
  return (
    <aside className="dashboard-brand-surface hidden w-52 shrink-0 lg:block">
      <div className="sticky top-0">
        <DashboardBrand className="min-h-16 border-b border-white/20 px-4 py-3" />
        <nav aria-label="Navegação do painel" className="space-y-1 px-3 py-4">
          {visibleItems.map((item) => (
            <NavLink
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-md border-l-2 border-transparent px-3 py-2.5 text-sm font-medium text-white/85 transition-colors hover:bg-white/10 hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-white",
                  isActive && "border-l-[#00c1d5] bg-white/15 text-white",
                )
              }
              end={item.to === "/"}
              key={item.to}
              to={item.to}
            >
              <item.icon className="h-4 w-4" aria-hidden="true" />
              {item.label}
            </NavLink>
          ))}
        </nav>
      </div>
    </aside>
  )
}

export function MobileNavigation({ isAdmin }: { isAdmin: boolean }) {
  const visibleItems = isAdmin ? [...items, adminItem] : items
  return (
    <nav
      aria-label="Navegação do painel"
      className="fixed inset-x-0 bottom-0 z-40 grid border-t border-border bg-card/95 backdrop-blur lg:hidden"
      style={{ gridTemplateColumns: `repeat(${visibleItems.length}, minmax(0, 1fr))` }}
    >
      {visibleItems.map((item) => (
        <NavLink
          className={({ isActive }) =>
            cn(
              "flex flex-col items-center gap-1 border-t-2 border-transparent px-2 pb-2 pt-1.5 text-xs text-muted-foreground",
              isActive && "border-t-primary bg-primary/5 font-semibold text-primary",
            )
          }
          end={item.to === "/"}
          key={item.to}
          to={item.to}
        >
          <item.icon className="h-4 w-4" aria-hidden="true" />
          {item.label}
        </NavLink>
      ))}
    </nav>
  )
}
