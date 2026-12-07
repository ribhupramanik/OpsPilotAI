import {
  Activity,
  AlertTriangle,
  BrainCircuit,
  LayoutDashboard,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { NavLink } from "react-router-dom";
import { cn } from "../../lib/utils";

const navigation = [
  {
    label: "Overview",
    path: "/",
    icon: LayoutDashboard,
  },
  {
    label: "Incidents",
    path: "/incidents",
    icon: AlertTriangle,
  },
  {
    label: "Investigations",
    path: "/investigations",
    icon: BrainCircuit,
  },
  {
    label: "Remediation",
    path: "/remediation",
    icon: ShieldCheck,
  },
  {
    label: "Recovery",
    path: "/recovery",
    icon: RefreshCw,
  },
];

export default function Sidebar() {
  return (
    <aside className="flex w-full flex-col border-b border-border bg-surface md:min-h-screen md:w-64 md:shrink-0 md:border-r md:border-b-0">
      <div className="flex items-center gap-3 px-6 py-6">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-accent/20 bg-accent/10">
          <Activity className="h-6 w-6 text-accent" />
        </div>

        <div>
          <p className="text-lg font-semibold tracking-tight">OpsPilotAI</p>
          <p className="text-xs text-muted">SRE Intelligence</p>
        </div>
      </div>

      <div className="px-4 py-3">
        <p className="mb-3 px-3 text-[10px] font-semibold tracking-[0.18em] text-muted uppercase">
          Workspace
        </p>

        <nav
          aria-label="Main navigation"
          className="flex flex-wrap gap-1 md:flex-col"
        >
          {navigation.map(({ label, path, icon: Icon }) => (
            <NavLink
              key={path}
              to={path}
              end={path === "/"}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-lg border border-transparent px-3 py-3 text-sm font-medium transition-colors",
                  isActive
                    ? "border-accent/15 bg-accent/10 text-accent"
                    : "text-muted hover:bg-surface-raised hover:text-foreground",
                )
              }
            >
              <Icon className="h-[18px] w-[18px]" aria-hidden="true" />
              {label}
            </NavLink>
          ))}
        </nav>
      </div>

      <div className="mt-auto hidden p-4 md:block">
        <div className="rounded-xl border border-border bg-background p-4">
          <div className="mb-2 flex items-center gap-2">
            <span className="h-2 w-2 rounded-full bg-muted" />
            <span className="text-xs font-medium">Local sandbox</span>
          </div>

          <p className="text-xs leading-relaxed text-muted">
            Controlled operational environment
          </p>
        </div>

        <p className="mt-4 text-center text-[11px] text-muted">
          OpsPilotAI · Operator workspace
        </p>
      </div>
    </aside>
  );
}
