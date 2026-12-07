import { skipToken, useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  BrainCircuit,
  RefreshCw,
  ShieldCheck,
  Zap,
} from "lucide-react";
import MetricCard from "../components/ui/MetricCard";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import ApiReadinessCard from "../features/dashboard/ApiReadinessCard";
import IncidentActivity from "../features/dashboard/IncidentActivity";
import RecentIncidents from "../features/dashboard/RecentIncidents";
import { getDashboardSummary } from "../lib/api/endpoints";
import type { DashboardSummaryResponse } from "../lib/api/schemas";

const metrics = [
  {
    title: "Active incidents",
    icon: AlertTriangle,
    key: "active_incidents",
    description: "Open or investigating",
  },
  {
    title: "Pending approvals",
    icon: ShieldCheck,
    key: "pending_approvals",
    description: "Plans awaiting a decision",
  },
  {
    title: "Active recoveries",
    icon: RefreshCw,
    key: "active_recoveries",
    description: "Awaiting recovery verification",
  },
] as const;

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

  const summary = useQuery<DashboardSummaryResponse>({
    queryKey: ["dashboard", "summary"],
    queryFn:
      token === null
        ? skipToken
        : ({ signal }) => getDashboardSummary(token, signal),
    enabled: token !== null,
    meta: {
      requiresOperator: true,
    },
    refetchInterval: 15000,
  });

  const data = summary.isSuccess ? summary.data : undefined;

  return (
    <div className="mx-auto max-w-400">
      <PageHeading
        title="Operations overview"
        description="Monitor operational health, investigate incidents and manage safe remediation."
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {metrics.map((metric) => (
          <MetricCard
            key={metric.key}
            title={metric.title}
            icon={metric.icon}
            value={data === undefined ? "—" : String(data[metric.key])}
            description={
              token === null
                ? "Awaiting data"
                : summary.isPending
                  ? "Loading statistics"
                  : summary.isError
                    ? "Statistics unavailable"
                    : metric.description
            }
          />
        ))}

        {token === null ? (
          <MetricCard title="API readiness" icon={Activity} />
        ) : (
          <ApiReadinessCard />
        )}
      </div>

      <IncidentActivity
        state={
          token === null
            ? { status: "disconnected" }
            : summary.isPending
              ? { status: "loading" }
              : summary.isError
                ? { status: "unavailable" }
                : {
                    status: "ready",
                    summary: summary.data,
                  }
        }
      />

      {token !== null && <RecentIncidents token={token} />}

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
