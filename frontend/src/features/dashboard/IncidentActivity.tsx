import {
  AlertTriangle,
  ChartNoAxesCombined,
  Clock,
  LoaderCircle,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { DashboardSummaryResponse } from "../../lib/api/schemas";

type IncidentActivityProps = {
  state:
    | { status: "disconnected" }
    | { status: "loading" }
    | { status: "unavailable" }
    | {
        status: "ready";
        summary: DashboardSummaryResponse;
      };
};

export default function IncidentActivity({ state }: IncidentActivityProps) {
  return (
    <section
      aria-label="Incident activity"
      className="mt-6 rounded-xl border border-border bg-surface p-6"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Incident activity</h2>

          <p className="mt-1 text-sm text-muted">
            Incidents recorded over the last seven days (UTC)
          </p>
        </div>

        <ChartNoAxesCombined className="h-5 w-5 text-muted" />
      </div>

      {state.status === "disconnected" ? (
        <div className="flex min-h-64 flex-col items-center justify-center gap-3">
          <ChartNoAxesCombined className="h-10 w-10 text-muted/50" />

          <p className="text-sm text-muted">Awaiting operational metrics</p>
        </div>
      ) : state.status === "loading" ? (
        <div className="flex min-h-64 flex-col items-center justify-center gap-3">
          <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

          <p className="text-sm text-muted">
            Loading operational statistics...
          </p>
        </div>
      ) : state.status === "unavailable" ? (
        <div className="flex min-h-64 flex-col items-center justify-center gap-3">
          <AlertTriangle className="h-8 w-8 text-danger" />

          <p role="alert" className="text-sm text-danger">
            Unable to load dashboard statistics.
          </p>
        </div>
      ) : (
        <>
          <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1fr)_220px]">
            <div className="h-64 min-w-0">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={state.summary.incident_activity}
                  margin={{
                    top: 15,
                    right: 15,
                    bottom: 5,
                    left: 0,
                  }}
                >
                  <CartesianGrid
                    stroke="var(--color-border)"
                    strokeDasharray="4 4"
                    vertical={false}
                  />

                  <XAxis
                    dataKey="date"
                    stroke="var(--color-muted)"
                    tickLine={false}
                    axisLine={false}
                    fontSize={11}
                    minTickGap={16}
                  />

                  <YAxis
                    allowDecimals={false}
                    domain={[
                      0,
                      Math.max(
                        1,
                        ...state.summary.incident_activity.map(
                          (point) => point.count,
                        ),
                      ),
                    ]}
                    stroke="var(--color-muted)"
                    axisLine={false}
                    tickLine={false}
                    fontSize={11}
                    width={35}
                  />

                  <Tooltip
                    contentStyle={{
                      backgroundColor: "var(--color-background)",
                      border: "1px solid var(--color-border)",
                      borderRadius: "8px",
                      fontSize: "12px",
                    }}
                    labelStyle={{
                      color: "var(--color-muted)",
                    }}
                  />

                  <Line
                    type="linear"
                    dataKey="count"
                    name="Incidents"
                    stroke="var(--color-accent)"
                    strokeWidth={2.5}
                    dot={{
                      r: 4,
                      strokeWidth: 2,
                      fill: "var(--color-surface)",
                    }}
                    activeDot={{
                      r: 6,
                    }}
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>

            <div className="overflow-x-auto rounded-lg border border-border bg-background">
              <table
                aria-label="Daily incident counts (UTC)"
                className="w-full text-left text-xs"
              >
                <thead className="border-b border-border text-muted">
                  <tr>
                    <th scope="col" className="px-4 py-3 font-medium">
                      Date (UTC)
                    </th>

                    <th
                      scope="col"
                      className="px-4 py-3 text-right font-medium"
                    >
                      Incidents
                    </th>
                  </tr>
                </thead>

                <tbody className="divide-y divide-border">
                  {state.summary.incident_activity.map((point) => (
                    <tr key={point.date}>
                      <td className="whitespace-nowrap px-4 py-2 text-muted">
                        {point.date}
                      </td>

                      <td className="px-4 py-2 text-right font-medium tabular-nums">
                        {point.count}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
            <div className="flex items-center gap-2 text-xs text-muted">
              <Clock className="h-3.5 w-3.5" />

              <span>
                Last updated:{" "}
                {state.summary.generated_at.slice(0, 19).replace("T", " ")} UTC
              </span>
            </div>

            <p className="text-xs text-muted">
              Refreshes every 15 seconds while active
            </p>
          </div>
        </>
      )}
    </section>
  );
}
