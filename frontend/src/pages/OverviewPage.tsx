import {
  Activity,
  AlertTriangle,
  BrainCircuit,
  ChartNoAxesCombined,
  RefreshCw,
  ShieldCheck,
  Zap,
} from "lucide-react";
import MetricCard from "../components/ui/MetricCard";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import ApiReadinessCard from "../features/dashboard/ApiReadinessCard";
import RecentIncidents from "../features/dashboard/RecentIncidents";

const metrics = [
  {
    title: "Active incidents",
    icon: AlertTriangle,
  },
  {
    title: "Pending approvals",
    icon: ShieldCheck,
  },
  {
    title: "Active recoveries",
    icon: RefreshCw,
  },
];

const stages = [
  {
    name: "Detect",
    icon: Activity,
    description: "Operational monitoring",
  },
  {
    name: "Investigate",
    icon: BrainCircuit,
    description: "Evidence-grounded analysis",
  },
  {
    name: "Approve",
    icon: ShieldCheck,
    description: "Human authorization",
  },
  {
    name: "Execute",
    icon: Zap,
    description: "Controlled remediation",
  },
  {
    name: "Recover",
    icon: RefreshCw,
    description: "Independent verification",
  },
];

export default function OverviewPage() {
  const { token } = useOperatorSessionContext();

  return (
    <div className="mx-auto max-w-400">
      <PageHeading
        title="Operations overview"
        description="Monitor operational health, investigate incidents and manage safe remediation."
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {metrics.map((metric) => (
          <MetricCard key={metric.title} {...metric} />
        ))}

        {token === null ? (
          <MetricCard title="API readiness" icon={Activity} />
        ) : (
          <ApiReadinessCard />
        )}
      </div>

      {token === null ? (
        <section className="mt-6 rounded-xl border border-border bg-surface p-6">
          <h2 className="text-base font-semibold">Incident activity</h2>

          <p className="mt-1 text-sm text-muted">
            Operational incident activity over time
          </p>

          <div className="flex min-h-64 flex-col items-center justify-center gap-3">
            <ChartNoAxesCombined className="h-10 w-10 text-muted/50" />

            <p className="text-sm text-muted">Awaiting operational metrics</p>
          </div>
        </section>
      ) : (
        <RecentIncidents token={token} />
      )}

      <section className="mt-6 rounded-xl border border-border bg-surface p-6">
        <h2 className="text-base font-semibold">Remediation lifecycle</h2>

        <p className="mt-1 text-sm text-muted">
          Evidence-driven recovery with deterministic safety controls
        </p>

        <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          {stages.map(({ name, icon: Icon, description }) => (
            <div
              key={name}
              className="rounded-lg border border-border bg-background p-4"
            >
              <Icon className="mb-4 h-5 w-5 text-accent" />

              <h3 className="text-sm font-medium">{name}</h3>

              <p className="mt-2 text-xs leading-relaxed text-muted">
                {description}
              </p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
