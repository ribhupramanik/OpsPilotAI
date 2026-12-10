import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";
import { Link } from "react-router-dom";
import PageHeading from "../../components/ui/PageHeading";
import { ApiError } from "../../lib/api/client";
import { getRemediationExecution } from "../../lib/api/endpoints";
import {
  executionSchema,
  type RemediationExecution,
} from "../../lib/api/schemas";
import ExecutionRecovery from "./ExecutionRecovery";

type ExecutionResultProps = {
  token: string;
  executionId: string;
};

const statusLabels = {
  pending: "Pending",
  running: "Running",
  pending_recovery: "Pending recovery",
  succeeded: "Succeeded",
  failed: "Failed",
  blocked: "Blocked",
  indeterminate: "Indeterminate",
};

const statusStyles = {
  pending: "text-muted",
  running: "text-accent",
  pending_recovery: "text-warning",
  succeeded: "text-success",
  failed: "text-danger",
  blocked: "text-warning",
  indeterminate: "text-warning",
};

const actionLabels = {
  check_service_health: "Check service health",
  inspect_service_metrics: "Inspect service metrics",
  inspect_service_logs: "Inspect service logs",
  reset_demo_fault: "Reset demo fault",
};

function formatTimestamp(value: string | null): string {
  if (value === null) {
    return "Not recorded";
  }

  return new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

function ExecutionSection({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={title}
      className="rounded-xl border border-border bg-surface p-6"
    >
      <h2 className="text-base font-semibold">{title}</h2>

      <div className="mt-5 space-y-4">{children}</div>
    </section>
  );
}

function ExecutionMetadata({
  entries,
}: {
  entries: { label: string; value: string }[];
}) {
  return (
    <dl className="grid gap-5 sm:grid-cols-2">
      {entries.map(({ label, value }) => (
        <div key={label}>
          <dt className="text-xs text-muted">{label}</dt>

          <dd className="mt-2 whitespace-pre-wrap break-all text-sm font-medium">
            {value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function StructuredDetails({ value }: { value: unknown }) {
  return (
    <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-lg border border-border bg-background p-4 font-mono text-xs leading-relaxed text-muted">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

function OrderedActionResults({
  execution,
}: {
  execution: RemediationExecution;
}) {
  return (
    <ExecutionSection title="Ordered action results">
      <p className="text-sm leading-relaxed text-muted">
        Actions are presented in their persisted plan order. Missing results do
        not establish whether an interrupted action reached its target.
      </p>

      {execution.plan_snapshot.actions.map((action, index) => {
        const result = execution.action_results[index];

        return (
          <article
            key={`${index}:${action.action}`}
            className="space-y-4 rounded-lg border border-border bg-background p-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="text-sm font-semibold">
                {index + 1}. {actionLabels[action.action]}
              </h3>

              <span
                className={`rounded-md border border-border px-2.5 py-1 text-xs font-medium ${
                  result ? statusStyles[result.status] : "text-muted"
                }`}
              >
                {result ? statusLabels[result.status] : "Not executed"}
              </span>
            </div>

            <ExecutionMetadata
              entries={[
                {
                  label: "Target service",
                  value: action.target_service,
                },
                {
                  label: "Action classification",
                  value:
                    action.action === "reset_demo_fault"
                      ? "State-changing"
                      : "Read-only",
                },
              ]}
            />

            <p className="text-sm leading-relaxed text-muted">
              {action.reason}
            </p>

            <div className="flex flex-wrap gap-2">
              {action.evidence_ids.map((identifier) => (
                <span
                  key={identifier}
                  className="rounded-md border border-border px-2 py-1 font-mono text-xs text-muted"
                >
                  {identifier}
                </span>
              ))}
            </div>

            {result && (
              <div className="space-y-3">
                <h4 className="text-xs font-medium text-muted">
                  Recorded action details
                </h4>

                <StructuredDetails value={result.details} />

                {result.error_code && (
                  <p className="text-xs text-warning">
                    Error code: {result.error_code}
                  </p>
                )}
              </div>
            )}
          </article>
        );
      })}
    </ExecutionSection>
  );
}

function RecoveryVerification({
  execution,
}: {
  execution: RemediationExecution;
}) {
  const verification = execution.verification_result;

  const acknowledged = execution.acknowledgement_received_at !== null;

  const verified =
    execution.changes_state &&
    execution.status === "succeeded" &&
    verification?.status === "verified";

  return (
    <ExecutionSection title="Recovery verification">
      {!execution.changes_state ? (
        <p className="text-sm text-muted">
          State-changing recovery verification is not required for this
          diagnostic-only execution.
        </p>
      ) : (
        <>
          <p
            className={`text-sm font-medium ${
              acknowledged ? "text-accent" : "text-muted"
            }`}
          >
            {acknowledged
              ? "Reset acknowledged."
              : "No reset acknowledgement recorded."}
          </p>

          {verified ? (
            <p className="text-sm font-medium text-success">
              Recovery verified.
            </p>
          ) : execution.status === "pending_recovery" ? (
            <p className="text-sm font-medium text-warning">
              Independent recovery verification is pending.
            </p>
          ) : (
            <p className="text-sm text-muted">
              Independent recovery has not been verified.
            </p>
          )}

          <p className="text-xs leading-relaxed text-muted">
            Reset acknowledgement alone does not establish successful service
            recovery.
          </p>
        </>
      )}

      {verification !== null && (
        <div className="space-y-3">
          <h3 className="text-sm font-medium">
            Persisted verification evidence
          </h3>

          <StructuredDetails value={verification} />
        </div>
      )}
    </ExecutionSection>
  );
}

export default function ExecutionResult({
  token,
  executionId,
}: ExecutionResultProps) {
  const result = useQuery({
    queryKey: ["remediation", "execution-result", executionId.toLowerCase()],
    queryFn: async ({ signal }) => {
      const execution = await getRemediationExecution(
        token,
        executionId,
        signal,
      );

      const validation = executionSchema.safeParse(execution);

      if (
        !validation.success ||
        validation.data.id.toLowerCase() !== executionId.toLowerCase()
      ) {
        throw new ApiError("invalid_response");
      }

      return validation.data;
    },
    meta: {
      requiresOperator: true,
    },
    staleTime: 0,
    retry: false,
    networkMode: "always",
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
  });

  if (result.isPending || result.isFetching) {
    return (
      <>
        <PageHeading
          title="Remediation execution"
          description="Review persisted execution outcomes and independent recovery evidence."
        />

        <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface">
          <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

          <p role="status" className="text-sm text-muted">
            Loading execution results...
          </p>
        </section>
      </>
    );
  }

  if (result.isError) {
    const notFound =
      result.error instanceof ApiError && result.error.status === 404;

    return (
      <>
        <PageHeading
          title="Remediation execution"
          description="Review persisted execution outcomes and independent recovery evidence."
        />

        <section className="flex min-h-80 flex-col items-center justify-center gap-4 rounded-xl border border-border bg-surface p-6 text-center">
          <AlertTriangle className="h-9 w-9 text-danger" />

          <p role="alert" className="text-sm text-danger">
            {notFound
              ? "Execution not found."
              : "Unable to load execution results."}
          </p>

          {notFound ? (
            <Link
              to="/remediation"
              className="text-sm font-medium text-accent hover:text-foreground"
            >
              Return to remediation
            </Link>
          ) : (
            <button
              type="button"
              onClick={() => void result.refetch()}
              className="rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium text-accent hover:border-accent"
            >
              Retry
            </button>
          )}
        </section>
      </>
    );
  }

  const execution = result.data;

  const completedActions = execution.action_results.filter(
    (action) => action.status === "succeeded",
  ).length;

  return (
    <div className="space-y-6">
      <Link
        to={`/remediation/${execution.remediation_attempt_id}`}
        className="inline-flex items-center gap-2 text-sm font-medium text-muted hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to remediation attempt
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-4">
        <PageHeading
          title="Remediation execution"
          description="Review persisted execution outcomes and independent recovery evidence."
        />

        <button
          type="button"
          onClick={() => void result.refetch()}
          className="inline-flex items-center gap-2 rounded-lg border border-border bg-surface px-4 py-2 text-sm font-medium text-accent hover:border-accent"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh execution
        </button>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <ExecutionSection title="Execution status">
          <p
            className={`text-xl font-semibold ${statusStyles[execution.status]}`}
          >
            {statusLabels[execution.status]}
          </p>
        </ExecutionSection>

        <ExecutionSection title="Actions succeeded">
          <p className="text-xl font-semibold">
            {completedActions} / {execution.plan_snapshot.actions.length}
          </p>
        </ExecutionSection>

        <ExecutionSection title="State change">
          <p className="text-xl font-semibold">
            {execution.changes_state ? "Yes" : "No"}
          </p>
        </ExecutionSection>

        <ExecutionSection title="Approval requirement">
          <p className="text-xl font-semibold">
            {execution.requires_approval ? "Required" : "Not required"}
          </p>
        </ExecutionSection>
      </div>

      {execution.error_code !== null && (
        <section
          aria-label="Execution error"
          className="rounded-xl border border-warning/20 bg-warning/5 p-5"
        >
          <h2 className="text-sm font-semibold text-warning">
            Execution error
          </h2>

          <p className="mt-2 break-all font-mono text-xs text-muted">
            {execution.error_code}
          </p>
        </section>
      )}

      <ExecutionSection title="Execution metadata">
        <ExecutionMetadata
          entries={[
            {
              label: "Execution identifier",
              value: execution.id,
            },
            {
              label: "Remediation attempt identifier",
              value: execution.remediation_attempt_id,
            },
            {
              label: "Approval identifier",
              value: execution.approval_id ?? "Not required",
            },
            {
              label: "Operator identifier",
              value: execution.operator_id,
            },
          ]}
        />
      </ExecutionSection>

      <ExecutionSection title="Execution timeline">
        <ExecutionMetadata
          entries={[
            {
              label: "Created",
              value: formatTimestamp(execution.created_at),
            },
            {
              label: "Started",
              value: formatTimestamp(execution.started_at),
            },
            {
              label: "Reset acknowledgement received",
              value: formatTimestamp(execution.acknowledgement_received_at),
            },
            {
              label: "Finished",
              value: formatTimestamp(execution.finished_at),
            },
          ]}
        />
      </ExecutionSection>

      <ExecutionSection title="Executed plan snapshot">
        <p className="text-sm leading-relaxed">
          {execution.plan_snapshot.summary}
        </p>

        {execution.plan_snapshot.limitations.length > 0 ? (
          <ul className="list-disc space-y-2 pl-5 text-sm text-muted">
            {execution.plan_snapshot.limitations.map((limitation, index) => (
              <li key={index}>{limitation}</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted">No limitations reported.</p>
        )}

        <p className="text-xs leading-relaxed text-muted">
          This is the persisted execution plan snapshot, not a newly generated
          remediation proposal.
        </p>
      </ExecutionSection>

      <OrderedActionResults execution={execution} />

      <RecoveryVerification execution={execution} />

      <ExecutionRecovery token={token} execution={execution} />

      <p className="text-xs leading-relaxed text-muted">
        Refreshing execution results and recovery history does not submit or
        repeat remediation. Recovery reconciliation requires explicit operator
        interaction.
      </p>
    </div>
  );
}
