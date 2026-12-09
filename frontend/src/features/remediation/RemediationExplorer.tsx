import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowUpRight,
  ShieldCheck,
  ChevronLeft,
  ChevronRight,
  Inbox,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";
import { Link } from "react-router-dom";
import { listRemediationAttempts } from "../../lib/api/endpoints";
import type {
  RemediationListFilters,
  RemediationStatus,
} from "../../lib/api/schemas";

type RemediationExplorerProps = {
  token: string;
  investigationId?: string;
};

type OutcomeFilter = "all" | RemediationStatus;

const PAGE_SIZE = 20;

const outcomeLabels = {
  planned: "Planned",
  abstained: "Abstained",
  failed: "Failed",
};

const riskLabels = {
  low: "Low",
  medium: "Medium",
  high: "High",
};

function formatTimestamp(value: string): string {
  return new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

export default function RemediationExplorer({
  token,
  investigationId,
}: RemediationExplorerProps) {
  const [outcome, setOutcome] = useState<OutcomeFilter>("all");

  const [offset, setOffset] = useState(0);

  const filters: RemediationListFilters = {
    limit: PAGE_SIZE,
    offset,
    ...(investigationId === undefined
      ? {}
      : { investigation_id: investigationId }),
    ...(outcome === "all" ? {} : { status: outcome }),
  };

  const history = useQuery({
    queryKey: ["remediation", "list", filters],
    queryFn: ({ signal }) => listRemediationAttempts(token, filters, signal),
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
            <ShieldCheck className="h-5 w-5 text-accent" />
          </div>

          <div>
            <h2 className="text-base font-semibold">Remediation history</h2>

            <p className="mt-1 text-xs text-muted">
              Persisted, policy-controlled remediation proposals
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
          htmlFor="remediation-outcome"
          className="text-sm font-medium text-muted"
        >
          Outcome
        </label>

        <select
          id="remediation-outcome"
          value={outcome}
          onChange={(event) => {
            setOutcome(event.target.value as OutcomeFilter);
            setOffset(0);
          }}
          className="min-w-48 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground outline-none transition-colors focus:border-accent"
        >
          <option value="all">All outcomes</option>

          <option value="planned">Planned</option>

          <option value="abstained">Abstained</option>

          <option value="failed">Failed</option>
        </select>
      </div>

      {history.isPending ? (
        <div
          role="status"
          className="flex min-h-72 flex-col items-center justify-center gap-3 p-6"
        >
          <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

          <p className="text-sm text-muted">Loading remediation history...</p>
        </div>
      ) : history.isError ? (
        <div className="flex min-h-72 flex-col items-center justify-center gap-4 p-6 text-center">
          <AlertTriangle className="h-8 w-8 text-danger" />

          <p role="alert" className="text-sm font-medium text-danger">
            Unable to load remediation history.
          </p>

          <p className="text-xs text-muted">
            The remediation records could not be retrieved.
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

              <p className="text-sm font-medium">No remediation attempts found.</p>

              <p className="max-w-sm text-xs leading-relaxed text-muted">
                No persisted remediation attempts match the selected filters
                and page.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table
                aria-label="Remediation history"
                className="w-full min-w-320 text-left"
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
                      Risk
                    </th>

                    <th scope="col" className="px-4 py-4">
                      State change
                    </th>

                    <th scope="col" className="px-4 py-4">
                      Approval requirement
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
                  {history.data.items.map((attempt) => (
                    <tr
                      key={attempt.id}
                      className="transition-colors hover:bg-surface-raised/50"
                    >
                      <td className="max-w-72 px-6 py-5">
                        <p className="break-words text-sm font-medium text-foreground">
                          {attempt.incident_title}
                        </p>
                      </td>

                      <td className="px-4 py-5">
                        <span className="text-xs text-muted">
                          {attempt.service_name}
                        </span>
                      </td>

                      <td className="px-4 py-5">
                        <span
                          data-status={attempt.status}
                          className="inline-flex whitespace-nowrap rounded-md border border-border px-2.5 py-1 text-xs font-medium data-[status=planned]:border-success/20 data-[status=planned]:bg-success/10 data-[status=planned]:text-success data-[status=abstained]:border-warning/20 data-[status=abstained]:bg-warning/10 data-[status=abstained]:text-warning data-[status=failed]:border-danger/20 data-[status=failed]:bg-danger/10 data-[status=failed]:text-danger"
                        >
                          {outcomeLabels[attempt.status]}
                        </span>
                      </td>

                      <td className="px-4 py-5">
                        <span
                          data-risk={attempt.risk_level ?? "unavailable"}
                          className="whitespace-nowrap text-xs font-medium text-muted data-[risk=low]:text-success data-[risk=medium]:text-warning data-[risk=high]:text-danger"
                        >
                          {attempt.risk_level === null
                            ? "Unavailable"
                            : riskLabels[attempt.risk_level]}
                        </span>
                      </td>

                      <td className="px-4 py-5">
                        <span className="whitespace-nowrap text-xs text-muted">
                          {attempt.changes_state === null
                            ? "Unavailable"
                            : attempt.changes_state
                              ? "Yes"
                              : "No"}
                        </span>
                      </td>

                      <td className="px-4 py-5">
                        <span
                          data-required={attempt.requires_approval}
                          className="whitespace-nowrap text-xs font-medium text-muted data-[required=true]:text-warning"
                        >
                          {attempt.requires_approval === null
                            ? "Unavailable"
                            : attempt.requires_approval
                              ? "Required"
                              : "Not required"}
                        </span>
                      </td>

                      <td className="px-4 py-5">
                        <span className="font-mono text-xs text-muted">
                          {attempt.model_name}
                        </span>
                      </td>

                      <td className="px-4 py-5">
                        <time
                          dateTime={attempt.created_at}
                          className="whitespace-nowrap text-xs tabular-nums text-muted"
                        >
                          {formatTimestamp(attempt.created_at)}
                        </time>
                      </td>

                      <td className="px-6 py-5">
                        <Link
                          to={`/remediation/${attempt.id}`}
                          className="inline-flex items-center gap-2 whitespace-nowrap text-xs font-medium text-accent transition-colors hover:text-foreground"
                        >
                          View remediation attempt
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
