import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowUpRight, Inbox, LoaderCircle } from "lucide-react";
import { Link } from "react-router-dom";
import { listIncidents } from "../../lib/api/endpoints";

type RecentIncidentsProps = {
  token: string;
};

function formatLabel(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

export default function RecentIncidents({ token }: RecentIncidentsProps) {
  const incidents = useQuery({
    queryKey: ["dashboard", "recent-incidents"],
    queryFn: ({ signal }) =>
      listIncidents(
        token,
        {
          limit: 5,
          offset: 0,
        },
        signal,
      ),
    meta: {
      requiresOperator: true,
    },
    refetchInterval: 15000,
  });

  return (
    <section className="mt-6 rounded-xl border border-border bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-3 p-6">
        <div>
          <h2 className="text-base font-semibold">Recent incidents</h2>

          <p className="mt-1 text-sm text-muted">
            Latest operational incidents recorded by the backend
          </p>
        </div>

        <Link
          to="/incidents"
          className="inline-flex items-center gap-2 text-xs font-medium text-accent transition-colors hover:text-foreground"
        >
          View incidents
          <ArrowUpRight className="h-4 w-4" />
        </Link>
      </div>

      {incidents.isPending ? (
        <div className="flex min-h-56 flex-col items-center justify-center gap-3">
          <LoaderCircle className="h-7 w-7 animate-spin text-accent" />

          <p className="text-sm text-muted">Loading recent incidents...</p>
        </div>
      ) : incidents.isError ? (
        <div className="flex min-h-56 flex-col items-center justify-center gap-3">
          <AlertTriangle className="h-8 w-8 text-danger" />

          <p role="alert" className="text-sm text-danger">
            Unable to load recent incidents.
          </p>
        </div>
      ) : incidents.data.items.length === 0 ? (
        <div className="flex min-h-56 flex-col items-center justify-center gap-3">
          <Inbox className="h-8 w-8 text-muted" />

          <p className="text-sm text-muted">No incidents recorded.</p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-140 text-left text-sm">
            <thead className="border-y border-border bg-background/50 text-xs text-muted">
              <tr>
                <th scope="col" className="px-6 py-3 font-medium">
                  Incident
                </th>

                <th scope="col" className="px-6 py-3 font-medium">
                  Severity
                </th>

                <th scope="col" className="px-6 py-3 font-medium">
                  Status
                </th>
              </tr>
            </thead>

            <tbody className="divide-y divide-border">
              {incidents.data.items.map((incident) => (
                <tr
                  key={incident.id}
                  className="transition-colors hover:bg-surface-raised/50"
                >
                  <td className="px-6 py-4">
                    <div className="flex items-center gap-3">
                      <div className="rounded-lg border border-border bg-background p-2">
                        <AlertTriangle className="h-4 w-4 text-muted" />
                      </div>

                      <div>
                        <Link
                          to={`/incidents/${incident.id}`}
                          className="font-medium text-foreground transition-colors hover:text-accent focus-visible:text-accent"
                        >
                          {incident.title}
                        </Link>

                        <p className="mt-1 text-xs text-muted">
                          {incident.service_name}
                        </p>
                      </div>
                    </div>
                  </td>

                  <td className="px-6 py-4">
                    <span
                      data-severity={incident.severity}
                      className="inline-flex rounded-md border border-border bg-background px-2.5 py-1 text-xs text-foreground data-[severity=critical]:border-danger/20 data-[severity=critical]:bg-danger/10 data-[severity=critical]:text-danger data-[severity=high]:border-warning/20 data-[severity=high]:bg-warning/10 data-[severity=high]:text-warning data-[severity=medium]:text-muted data-[severity=low]:text-accent"
                    >
                      {formatLabel(incident.severity)}
                    </span>
                  </td>

                  <td className="px-6 py-4">
                    <span
                      data-status={incident.status}
                      className="inline-flex rounded-md border border-border bg-background px-2.5 py-1 text-xs text-foreground data-[status=open]:border-danger/20 data-[status=open]:bg-danger/10 data-[status=open]:text-danger data-[status=investigating]:border-accent/20 data-[status=investigating]:bg-accent/10 data-[status=investigating]:text-accent data-[status=resolved]:border-success/20 data-[status=resolved]:bg-success/10 data-[status=resolved]:text-success"
                    >
                      {formatLabel(incident.status)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
