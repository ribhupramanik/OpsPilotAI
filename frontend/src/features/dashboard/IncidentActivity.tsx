import { lazy, Suspense } from "react";
import {
  AlertTriangle,
  ChartNoAxesCombined,
  Clock,
  LoaderCircle,
} from "lucide-react";
import type { DashboardSummaryResponse } from "../../lib/api/schemas";

const IncidentActivityChart = lazy(
  () => import("./IncidentActivityChart"),
);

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

export default function IncidentActivity({
  state,
}: IncidentActivityProps) {
  return (
    <section
      aria-label="Incident activity"
      className="mt-6 rounded-xl border border-border bg-surface p-6"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">
            Incident activity
          </h2>

          <p className="mt-1 text-sm text-muted">
            Incidents recorded over the last seven days (UTC)
          </p>
        </div>

        <ChartNoAxesCombined className="h-5 w-5 text-muted" />
      </div>

      {state.status === "disconnected" ? (
        <div className="flex min-h-64 flex-col items-center justify-center gap-3">
          <ChartNoAxesCombined className="h-10 w-10 text-muted/50" />

          <p className="text-sm text-muted">
            Awaiting operational metrics
          </p>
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
            <Suspense
              fallback={
                <div className="flex h-64 flex-col items-center justify-center gap-3">
                  <LoaderCircle className="h-7 w-7 animate-spin text-accent" />

                  <p className="text-sm text-muted">
                    Loading activity chart...
                  </p>
                </div>
              }
            >
              <IncidentActivityChart
                points={state.summary.incident_activity}
              />
            </Suspense>

            <div className="overflow-x-auto rounded-lg border border-border bg-background">
              <table
                aria-label="Daily incident counts (UTC)"
                className="w-full text-left text-xs"
              >
                <thead className="border-b border-border text-muted">
                  <tr>
                    <th
                      scope="col"
                      className="px-4 py-3 font-medium"
                    >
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
                  {state.summary.incident_activity.map(
                    (point) => (
                      <tr key={point.date}>
                        <td className="whitespace-nowrap px-4 py-2 text-muted">
                          {point.date}
                        </td>

                        <td className="px-4 py-2 text-right font-medium tabular-nums">
                          {point.count}
                        </td>
                      </tr>
                    ),
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
            <div className="flex items-center gap-2 text-xs text-muted">
              <Clock className="h-3.5 w-3.5" />

              <span>
                Last updated:{" "}
                {state.summary.generated_at
                  .slice(0, 19)
                  .replace("T", " ")}{" "}
                UTC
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