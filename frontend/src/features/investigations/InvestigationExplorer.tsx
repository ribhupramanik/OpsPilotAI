import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowUpRight,
  BrainCircuit,
  ChevronLeft,
  ChevronRight,
  Inbox,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";
import { Link } from "react-router-dom";
import { listInvestigations } from "../../lib/api/endpoints";
import type {
  InvestigationListFilters,
  InvestigationStatus,
} from "../../lib/api/schemas";

type InvestigationExplorerProps = {
  token: string;
  incidentId?: string;
};

type OutcomeFilter = "all" | InvestigationStatus;

const PAGE_SIZE = 20;

const outcomeLabels = {
  completed: "Completed",
  insufficient_evidence: "Insufficient evidence",
  failed: "Failed",
};

function formatTimestamp(value: string): string {
  return new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

export default function InvestigationExplorer({
  token,
  incidentId,
}: InvestigationExplorerProps) {
  const [outcome, setOutcome] = useState<OutcomeFilter>("all");

  const [offset, setOffset] = useState(0);

  const filters: InvestigationListFilters = {
    limit: PAGE_SIZE,
    offset,
    ...(incidentId === undefined ? {} : { incident_id: incidentId }),
    ...(outcome === "all" ? {} : { status: outcome }),
  };

  const history = useQuery({
    queryKey: ["investigations", "list", filters],
    queryFn: ({ signal }) => listInvestigations(token, filters, signal),
    meta: {
      requiresOperator: true,
    },
    staleTime: 0,
  });

  return (
    <section className="overflow-hidden rounded-xl border border-border bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border p-6">
        <div className="flex items-center gap-3">
          <div className="rounded-lg border border-accent/20 bg-accent/10 p-2.5">
            <BrainCircuit className="h-5 w-5 text-accent" />
          </div>

          <div>
            <h2 className="text-base font-semibold">Investigation history</h2>

            <p className="mt-1 text-xs text-muted">
              Persisted AI investigation records
            </p>
          </div>
        </div>

        <button
          type="button"
          disabled={history.isFetching}
          onClick={() => void history.refetch()}
          className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-sm font-medium transition-colors hover:border-accent hover:text-accent disabled:cursor-not-allowed disabled:opacity-40"
        >
          <RefreshCw
            data-fetching={history.isFetching}
            className="h-4 w-4 data-[fetching=true]:animate-spin"
          />
          Refresh
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-4 border-b border-border px-6 py-4">
        <label
          htmlFor="investigation-outcome"
          className="text-sm font-medium text-muted"
        >
          Outcome
        </label>

        <select
          id="investigation-outcome"
          value={outcome}
          onChange={(event) => {
            setOutcome(event.target.value as OutcomeFilter);
            setOffset(0);
          }}
          className="min-w-48 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-accent"
        >
          <option value="all">All outcomes</option>

          <option value="completed">Completed</option>

          <option value="insufficient_evidence">Insufficient evidence</option>

          <option value="failed">Failed</option>
        </select>
      </div>

      {history.isPending ? (
        <div
          role="status"
          className="flex min-h-72 flex-col items-center justify-center gap-3 p-6"
        >
          <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

          <p className="text-sm text-muted">Loading investigation history...</p>
        </div>
      ) : history.isError ? (
        <div className="flex min-h-72 flex-col items-center justify-center gap-4 p-6 text-center">
          <AlertTriangle className="h-8 w-8 text-danger" />

          <p role="alert" className="text-sm font-medium text-danger">
            Unable to load investigation history.
          </p>

          <p className="text-xs text-muted">
            The investigation records could not be retrieved.
          </p>

          <button
            type="button"
            onClick={() => void history.refetch()}
            className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium transition-colors hover:border-accent hover:text-accent"
          >
            <RefreshCw className="h-4 w-4" />
            Retry
          </button>
        </div>
      ) : (
        <>
          {history.data.items.length === 0 ? (
            <div className="flex min-h-72 flex-col items-center justify-center gap-3 p-6 text-center">
              <Inbox className="h-9 w-9 text-muted" />

              <p className="text-sm font-medium">No investigations found.</p>

              <p className="max-w-sm text-xs leading-relaxed text-muted">
                No persisted investigation records match the selected filters
                and page.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table
                aria-label="Investigation history"
                className="w-full min-w-220 text-left"
              >
                <thead className="border-b border-border bg-background/40">
                  <tr className="text-xs font-medium text-muted">
                    <th scope="col" className="px-6 py-4">
                      Incident
                    </th>

                    <th scope="col" className="px-4 py-4">
                      Service
                    </th>

                    <th scope="col" className="px-4 py-4">
                      Outcome
                    </th>

                    <th scope="col" className="px-4 py-4">
                      Model
                    </th>

                    <th scope="col" className="px-4 py-4">
                      Created at
                    </th>

                    <th scope="col" className="px-6 py-4">
                      Result
                    </th>
                  </tr>
                </thead>

                <tbody className="divide-y divide-border">
                  {history.data.items.map((investigation) => (
                    <tr
                      key={investigation.id}
                      className="transition-colors hover:bg-surface-raised/50"
                    >
                      <td className="max-w-72 px-6 py-5">
                        <p className="break-words text-sm font-medium text-foreground">
                          {investigation.incident_title}
                        </p>
                      </td>

                      <td className="px-4 py-5">
                        <span className="text-xs text-muted">
                          {investigation.service_name}
                        </span>
                      </td>

                      <td className="px-4 py-5">
                        <span
                          data-status={investigation.status}
                          className="inline-flex whitespace-nowrap rounded-md border border-border px-2.5 py-1 text-xs font-medium data-[status=completed]:border-success/20 data-[status=completed]:bg-success/10 data-[status=completed]:text-success data-[status=insufficient_evidence]:border-warning/20 data-[status=insufficient_evidence]:bg-warning/10 data-[status=insufficient_evidence]:text-warning data-[status=failed]:border-danger/20 data-[status=failed]:bg-danger/10 data-[status=failed]:text-danger"
                        >
                          {outcomeLabels[investigation.status]}
                        </span>
                      </td>

                      <td className="px-4 py-5">
                        <span className="font-mono text-xs text-muted">
                          {investigation.model_name}
                        </span>
                      </td>

                      <td className="px-4 py-5">
                        <time
                          dateTime={investigation.created_at}
                          className="whitespace-nowrap text-xs tabular-nums text-muted"
                        >
                          {formatTimestamp(investigation.created_at)}
                        </time>
                      </td>

                      <td className="px-6 py-5">
                        <Link
                          to={`/investigations/${investigation.id}`}
                          className="inline-flex items-center gap-2 whitespace-nowrap text-xs font-medium text-accent transition-colors hover:text-foreground"
                        >
                          View investigation
                          <ArrowUpRight className="h-4 w-4" />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-4 border-t border-border px-6 py-4">
            <p className="text-xs tabular-nums text-muted">
              {history.data.items.length === 0
                ? "Showing 0"
                : `Showing ${offset + 1}–${offset + history.data.items.length}`}
            </p>

            <div className="flex items-center gap-3">
              <button
                type="button"
                aria-label="Previous page"
                disabled={history.isFetching || offset === 0}
                onClick={() => setOffset((current) => current - PAGE_SIZE)}
                className="rounded-lg border border-border bg-background p-2 text-muted transition-colors hover:border-accent hover:text-accent disabled:cursor-not-allowed disabled:opacity-40"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>

              <span className="text-xs font-medium tabular-nums text-muted">
                Page {offset / PAGE_SIZE + 1}
              </span>

              <button
                type="button"
                aria-label="Next page"
                disabled={
                  history.isFetching || history.data.items.length !== PAGE_SIZE
                }
                onClick={() => setOffset((current) => current + PAGE_SIZE)}
                className="rounded-lg border border-border bg-background p-2 text-muted transition-colors hover:border-accent hover:text-accent disabled:cursor-not-allowed disabled:opacity-40"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
