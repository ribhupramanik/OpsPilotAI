import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Inbox,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";
import { listIncidents } from "../../lib/api/endpoints";
import type { IncidentStatus } from "../../lib/api/schemas";
import { Link } from "react-router-dom";

type IncidentExplorerProps = {
  token: string;
};

const PAGE_SIZE = 20;

const STATUS_FILTERS = [
  { value: "all", label: "All" },
  { value: "open", label: "Open" },
  { value: "investigating", label: "Investigating" },
  { value: "resolved", label: "Resolved" },
] as const;

function formatLabel(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function formatTimestamp(value: string): string {
  return new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

export default function IncidentExplorer({ token }: IncidentExplorerProps) {
  const [status, setStatus] = useState<IncidentStatus | "all">("all");

  const [offset, setOffset] = useState(0);

  const filters = {
    limit: PAGE_SIZE,
    offset,
    ...(status === "all" ? {} : { status }),
  };

  const incidents = useQuery({
    queryKey: ["incidents", "list", filters],
    queryFn: ({ signal }) => listIncidents(token, filters, signal),
    meta: {
      requiresOperator: true,
    },
    staleTime: 0,
  });

  const itemCount = incidents.isSuccess ? incidents.data.items.length : 0;

  const page = Math.floor(offset / PAGE_SIZE) + 1;

  function changeStatus(nextStatus: IncidentStatus | "all") {
    setStatus(nextStatus);
    setOffset(0);
  }

  return (
    <section
      aria-label="Incident explorer"
      className="rounded-xl border border-border bg-surface"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 p-6">
        <div>
          <h2 className="text-base font-semibold">Operational incidents</h2>

          <p className="mt-1 text-sm text-muted">
            Incidents detected and recorded by the monitoring system
          </p>
        </div>

        <button
          type="button"
          disabled={incidents.isFetching}
          onClick={() => void incidents.refetch()}
          className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-4 py-2 text-xs font-medium transition-colors hover:border-accent hover:text-accent disabled:opacity-50"
        >
          <RefreshCw
            data-fetching={incidents.isFetching}
            className="h-4 w-4 data-[fetching=true]:animate-spin"
          />
          Refresh
        </button>
      </div>

      <div
        role="group"
        aria-label="Filter incidents by status"
        className="flex flex-wrap gap-2 border-t border-border px-6 py-4"
      >
        {STATUS_FILTERS.map((filter) => (
          <button
            key={filter.value}
            type="button"
            aria-pressed={status === filter.value}
            onClick={() => changeStatus(filter.value)}
            className="rounded-lg border border-border bg-background px-4 py-2 text-xs font-medium text-muted transition-colors hover:text-foreground aria-pressed:border-accent/30 aria-pressed:bg-accent/10 aria-pressed:text-accent"
          >
            {filter.label}
          </button>
        ))}
      </div>

      {incidents.isPending ? (
        <div className="flex min-h-80 flex-col items-center justify-center gap-3">
          <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

          <p className="text-sm text-muted">Loading incidents...</p>
        </div>
      ) : incidents.isError ? (
        <div className="flex min-h-80 flex-col items-center justify-center gap-4">
          <AlertTriangle className="h-9 w-9 text-danger" />

          <p role="alert" className="text-sm text-danger">
            Unable to load incidents.
          </p>

          <button
            type="button"
            onClick={() => void incidents.refetch()}
            className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium transition-colors hover:border-accent hover:text-accent"
          >
            <RefreshCw className="h-4 w-4" />
            Retry
          </button>
        </div>
      ) : incidents.data.items.length === 0 ? (
        <div className="flex min-h-80 flex-col items-center justify-center gap-3">
          <Inbox className="h-9 w-9 text-muted" />

          <p className="text-sm font-medium">No incidents found.</p>

          <p className="text-xs text-muted">
            Detected operational incidents will appear here.
          </p>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table
            aria-label="Operational incidents"
            className="w-full min-w-200 text-left text-sm"
          >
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

                <th scope="col" className="px-6 py-3 font-medium">
                  Created at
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

                  <td className="whitespace-nowrap px-6 py-4 text-xs tabular-nums text-muted">
                    <time dateTime={incident.created_at}>
                      {formatTimestamp(incident.created_at)}
                    </time>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border px-6 py-4">
        <p className="text-xs tabular-nums text-muted">
          {itemCount > 0
            ? `Showing ${offset + 1}–${offset + itemCount} incidents`
            : "Showing 0 incidents"}
        </p>

        <nav
          aria-label="Incident pagination"
          className="flex items-center gap-3"
        >
          <button
            type="button"
            aria-label="Previous page"
            disabled={offset === 0}
            onClick={() => setOffset(offset - PAGE_SIZE)}
            className="rounded-lg border border-border bg-background p-2 transition-colors hover:border-accent hover:text-accent disabled:opacity-40"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>

          <span className="text-xs font-medium tabular-nums text-muted">
            Page {page}
          </span>

          <button
            type="button"
            aria-label="Next page"
            disabled={incidents.isFetching ? true : itemCount !== PAGE_SIZE}
            onClick={() => setOffset(offset + PAGE_SIZE)}
            className="rounded-lg border border-border bg-background p-2 transition-colors hover:border-accent hover:text-accent disabled:opacity-40"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
        </nav>
      </div>
    </section>
  );
}
