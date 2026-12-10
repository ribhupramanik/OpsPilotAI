import { useLayoutEffect, useRef } from "react";
import {
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { ApiError } from "../../lib/api/client";
import {
  getRemediationRecoveryAttempts,
  reconcileRemediationRecovery,
} from "../../lib/api/endpoints";
import type { RemediationExecution } from "../../lib/api/schemas";

type ExecutionRecoveryProps = {
  token: string;
  execution: RemediationExecution;
};

type RecoveryAttempt = Awaited<
  ReturnType<typeof getRemediationRecoveryAttempts>
>[number];

type ReconciliationResult = Awaited<
  ReturnType<typeof reconcileRemediationRecovery>
>["result"];

const recoveryStatusLabels: Record<RecoveryAttempt["status"], string> = {
  running: "Running",
  succeeded: "Succeeded",
  retry: "Retry",
  indeterminate: "Indeterminate",
  manual_review: "Manual review required",
  interrupted: "Interrupted",
};

const recoveryStatusStyles: Record<RecoveryAttempt["status"], string> = {
  running: "text-accent",
  succeeded: "text-success",
  retry: "text-warning",
  indeterminate: "text-warning",
  manual_review: "text-danger",
  interrupted: "text-warning",
};

const reconciliationLabels: Record<ReconciliationResult, string> = {
  waiting_for_window: "Waiting for verification window",
  waiting_for_retry: "Waiting for retry interval",
  in_progress: "Recovery verification in progress",
  interrupted: "Recovery attempt interrupted",
  retry: "Another recovery attempt is required",
  succeeded: "Reconciliation reported success",
  indeterminate: "Recovery outcome is indeterminate",
  manual_review: "Manual review required",
};

function formatTimestamp(value: string | null): string {
  if (value === null) {
    return "Not recorded";
  }

  return new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

function RecoveryAttemptRecord({ attempt }: { attempt: RecoveryAttempt }) {
  return (
    <article className="space-y-4 rounded-lg border border-border bg-background p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-semibold">
          Attempt #{attempt.attempt_number}
        </h3>

        <span
          className={`rounded-md border border-border px-2.5 py-1 text-xs font-medium ${recoveryStatusStyles[attempt.status]}`}
        >
          {recoveryStatusLabels[attempt.status]}
        </span>
      </div>

      <dl className="grid gap-4 sm:grid-cols-3">
        <div>
          <dt className="text-xs text-muted">Started</dt>

          <dd className="mt-1 text-sm">
            {formatTimestamp(attempt.started_at)}
          </dd>
        </div>

        <div>
          <dt className="text-xs text-muted">Lease expires</dt>

          <dd className="mt-1 text-sm">
            {formatTimestamp(attempt.lease_expires_at)}
          </dd>
        </div>

        <div>
          <dt className="text-xs text-muted">Finished</dt>

          <dd className="mt-1 text-sm">
            {formatTimestamp(attempt.finished_at)}
          </dd>
        </div>
      </dl>

      {attempt.error_code !== null && (
        <p className="break-all font-mono text-xs text-warning">
          Error code: {attempt.error_code}
        </p>
      )}
    </article>
  );
}

export default function ExecutionRecovery({
  token,
  execution,
}: ExecutionRecoveryProps) {
  const queryClient = useQueryClient();

  const executionId = execution.id;

  const normalizedId = executionId.toLowerCase();

  const submissionController = useRef<AbortController | null>(null);

  const historyKey = ["remediation", "recovery-attempts", normalizedId];

  const executionKey = ["remediation", "execution-result", normalizedId];

  const mutationKey = ["remediation", "recovery-reconciliation", normalizedId];

  const submissions = useMutationState({
    filters: {
      mutationKey,
      exact: true,
    },
    select: (entry) => entry.state,
  });

  const submission = submissions[submissions.length - 1];

  const isReconciling = submission?.status === "pending";

  const isUncertain = submission?.status === "error";

  useLayoutEffect(
    () => () => {
      submissionController.current?.abort();
      submissionController.current = null;
    },
    [token, normalizedId],
  );

  const history = useQuery({
    queryKey: historyKey,
    queryFn: async ({ signal }) => {
      const attempts = await getRemediationRecoveryAttempts(
        token,
        executionId,
        signal,
      );

      signal.throwIfAborted();

      if (
        attempts.some(
          (attempt) => attempt.execution_id.toLowerCase() !== normalizedId,
        )
      ) {
        throw new ApiError("invalid_response");
      }

      return attempts;
    },
    meta: {
      requiresOperator: true,
    },
    retry: false,
    staleTime: 0,
    networkMode: "always",
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
  });

  const mutation = useMutation({
    mutationKey,
    mutationFn: async ({ signal }: { signal: AbortSignal }) => {
      signal.throwIfAborted();

      const receipt = await reconcileRemediationRecovery(
        token,
        executionId,
        signal,
      );

      signal.throwIfAborted();

      if (
        receipt.execution_id.toLowerCase() !== normalizedId ||
        !Object.prototype.hasOwnProperty.call(
          reconciliationLabels,
          receipt.result,
        )
      ) {
        throw new ApiError("invalid_response");
      }

      await queryClient.invalidateQueries({
        queryKey: historyKey,
        exact: true,
        refetchType: "active",
      });

      signal.throwIfAborted();

      await queryClient.invalidateQueries({
        queryKey: executionKey,
        exact: true,
      });

      return reconciliationLabels[receipt.result];
    },
    meta: {
      requiresOperator: true,
    },
    retry: false,
    networkMode: "always",
    gcTime: Infinity,
  });

  const latestAttempt = history.data?.at(-1);

  const hasTerminalRecoveryAttempt =
    latestAttempt?.status === "succeeded" ||
    latestAttempt?.status === "indeterminate" ||
    latestAttempt?.status === "manual_review";

  const eligible =
    execution.status === "pending_recovery" &&
    execution.changes_state &&
    execution.acknowledgement_received_at !== null &&
    history.isSuccess &&
    !history.isFetching &&
    !hasTerminalRecoveryAttempt;

  function submitReconciliation() {
    const blockedSubmission = queryClient
      .getMutationCache()
      .findAll({
        mutationKey,
        exact: true,
      })
      .some(
        (entry) =>
          entry.state.status === "pending" || entry.state.status === "error",
      );

    if (!eligible || blockedSubmission) {
      return;
    }

    const controller = new AbortController();

    submissionController.current = controller;

    mutation.mutate({
      signal: controller.signal,
    });
  }

  return (
    <section
      aria-label="Recovery attempt history"
      className="rounded-xl border border-border bg-surface p-6"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold">Recovery attempt history</h2>

          <p className="mt-2 text-xs leading-relaxed text-muted">
            Review persisted independent recovery attempts, retry outcomes and
            verification leases.
          </p>
        </div>

        <button
          type="button"
          disabled={history.isFetching || isReconciling}
          onClick={() => void history.refetch()}
          className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium text-accent hover:border-accent disabled:cursor-not-allowed disabled:opacity-40"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh recovery history
        </button>
      </div>

      <div className="mt-5 space-y-4">
        {history.isPending || history.isFetching ? (
          <p role="status" className="text-sm text-muted">
            Loading recovery attempts...
          </p>
        ) : history.isError ? (
          <p
            role="alert"
            className="rounded-lg border border-danger/20 bg-danger/5 p-4 text-sm text-danger"
          >
            Unable to load recovery attempts.
          </p>
        ) : history.data.length === 0 ? (
          <p className="rounded-lg border border-border bg-background p-4 text-sm text-muted">
            No recovery attempts recorded.
          </p>
        ) : (
          history.data.map((attempt) => (
            <RecoveryAttemptRecord
              key={attempt.attempt_number}
              attempt={attempt}
            />
          ))
        )}

        {hasTerminalRecoveryAttempt &&
          execution.status === "pending_recovery" && (
            <p className="rounded-lg border border-warning/20 bg-warning/5 p-4 text-sm text-warning">
              A terminal recovery attempt is recorded. Refresh the execution
              record before taking further action.
            </p>
          )}

        {isReconciling && (
          <p role="status" className="text-sm text-muted">
            Reconciling recovery...
          </p>
        )}

        {isUncertain && (
          <div className="space-y-2 rounded-lg border border-warning/20 bg-warning/5 p-4">
            <p role="alert" className="text-sm font-medium text-warning">
              Unable to confirm recovery reconciliation.
            </p>

            <p className="text-xs leading-relaxed text-muted">
              The reconciliation request may already have reached the backend.
              Refresh the persisted execution and recovery records. Another
              reconciliation request is disabled for this operator session.
            </p>
          </div>
        )}

        {submission?.status === "success" &&
          typeof submission.data === "string" && (
            <div className="space-y-2 rounded-lg border border-border bg-background p-4">
              <p className="text-sm font-medium">
                Last reconciliation response
              </p>

              <p className="text-sm text-accent">{submission.data}</p>

              <p className="text-xs leading-relaxed text-muted">
                This response alone does not establish verified recovery.
                Consult the persisted execution status and verification
                evidence.
              </p>
            </div>
          )}

        {eligible && (
          <div className="space-y-4 rounded-lg border border-border bg-background p-4">
            <div className="space-y-2">
              <h3 className="text-sm font-semibold">Manual reconciliation</h3>

              <p className="text-xs leading-relaxed text-muted">
                Request independent recovery verification. This operation does
                not repeat the fault reset. Recovery eligibility, verification
                windows, retries and leases are enforced by the backend.
              </p>
            </div>

            <button
              type="button"
              disabled={isReconciling || isUncertain}
              onClick={submitReconciliation}
              className="rounded-lg bg-accent px-4 py-2.5 text-sm font-semibold text-background disabled:cursor-not-allowed disabled:opacity-40"
            >
              Reconcile recovery
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
