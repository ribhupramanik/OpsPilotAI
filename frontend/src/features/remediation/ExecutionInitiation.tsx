import { useLayoutEffect, useRef, useState } from "react";
import {
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { ApiError } from "../../lib/api/client";
import {
  createRemediationExecution,
  getRemediationExecution,
  getRemediationExecutionForAttempt,
} from "../../lib/api/endpoints";
import {
  executionSchema,
  remediationPlanSchema,
  type RemediationExecution,
  type RemediationReview,
} from "../../lib/api/schemas";
import { Link } from "react-router-dom";

type ExecutionInitiationProps = {
  token: string;
  review: RemediationReview;
  allowConfirmation: boolean;
};

type ExecutionAvailabilityProps = {
  token: string;
  review: RemediationReview;
  approvalId: string;
};

function ExecutionConfirmation({ onExecute }: { onExecute: () => void }) {
  const [confirmed, setConfirmed] = useState(false);

  return (
    <div className="space-y-4">
      <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border bg-background p-4">
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(event) => setConfirmed(event.target.checked)}
          className="mt-1 h-4 w-4 shrink-0 accent-accent"
        />

        <span className="text-sm leading-relaxed">
          I confirm execution of the reviewed remediation plan.
        </span>
      </label>

      <button
        type="button"
        disabled={!confirmed}
        onClick={confirmed ? onExecute : undefined}
        className="rounded-lg bg-accent px-4 py-2.5 text-sm font-semibold text-background transition-opacity disabled:cursor-not-allowed disabled:opacity-40"
      >
        Execute remediation
      </button>
    </div>
  );
}

function ExecutionRecord({ execution }: { execution: RemediationExecution }) {
  return (
    <div className="space-y-4">
      <dl className="space-y-3 rounded-lg border border-border bg-background p-4">
        <div>
          <dt className="text-xs text-muted">Execution identifier</dt>

          <dd className="mt-1 break-all font-mono text-sm">{execution.id}</dd>
        </div>

        <div>
          <dt className="text-xs text-muted">Execution status</dt>

          <dd className="mt-1 text-sm font-medium">{execution.status}</dd>
        </div>
      </dl>

      <Link
        to={`/executions/${execution.id}`}
        className="inline-flex rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium text-accent hover:border-accent"
      >
        View execution results
      </Link>
    </div>
  );
}

function ExecutionAvailability({
  token,
  review,
  approvalId,
}: ExecutionAvailabilityProps) {
  const attemptId = review.attempt.id;

  const queryClient = useQueryClient();

  const submissionController = useRef<AbortController | null>(null);

  const [recoveryRequested, setRecoveryRequested] = useState(false);

  const mutationKey = [
    "remediation",
    "execution-submission",
    attemptId.toLowerCase(),
  ];

  const [submission] = useMutationState({
    filters: {
      mutationKey,
      exact: true,
    },
    select: (entry) => entry.state,
  });

  useLayoutEffect(() => {
    return () => {
      submissionController.current?.abort();
      submissionController.current = null;
    };
  }, [token, attemptId]);

  const result = useQuery({
    queryKey: [
      "remediation",
      "execution-availability",
      attemptId.toLowerCase(),
      review.review_fingerprint,
      review.fingerprint_version,
      approvalId,
    ],
    queryFn: async ({ signal }) => {
      try {
        const execution = await getRemediationExecutionForAttempt(
          token,
          attemptId,
          signal,
        );

        const validation = executionSchema.safeParse(execution);

        if (
          !validation.success ||
          validation.data.remediation_attempt_id.toLowerCase() !==
            attemptId.toLowerCase()
        ) {
          throw new ApiError("invalid_response");
        }

        return validation.data;
      } catch (error) {
        if (
          error instanceof ApiError &&
          error.code === "http_error" &&
          error.status === 404
        ) {
          return null;
        }

        throw error;
      }
    },
    meta: {
      requiresOperator: true,
    },
    staleTime: 0,
    retry: false,
    networkMode: "always",
    refetchOnMount: "always",
  });

  const mutation = useMutation({
    mutationKey,
    mutationFn: async ({ signal }: { signal: AbortSignal }) => {
      signal.throwIfAborted();

      const acknowledgement = await createRemediationExecution(
        token,
        attemptId,
        {
          review_fingerprint: review.review_fingerprint,
        },
        signal,
      );

      signal.throwIfAborted();

      const persistedExecution = await getRemediationExecution(
        token,
        acknowledgement.execution_id,
        signal,
      );

      signal.throwIfAborted();

      const validation = executionSchema.safeParse(persistedExecution);

      const reviewedPlan = remediationPlanSchema.safeParse(review.attempt.plan);

      if (!validation.success || !reviewedPlan.success) {
        throw new ApiError("invalid_response");
      }

      const execution = validation.data;

      if (
        execution.id.toLowerCase() !==
          acknowledgement.execution_id.toLowerCase() ||
        execution.remediation_attempt_id.toLowerCase() !==
          attemptId.toLowerCase() ||
        execution.approval_id?.toLowerCase() !== approvalId.toLowerCase() ||
        execution.changes_state !== review.attempt.changes_state ||
        execution.requires_approval !== review.attempt.requires_approval ||
        JSON.stringify(execution.plan_snapshot) !==
          JSON.stringify(reviewedPlan.data)
      ) {
        throw new ApiError("invalid_response");
      }

      return execution;
    },
    meta: {
      requiresOperator: true,
    },
    retry: false,
    networkMode: "always",
    gcTime: Infinity,
  });

  function submitExecution() {
    const existingSubmission = queryClient.getMutationCache().find({
      mutationKey,
      exact: true,
    });

    if (
      existingSubmission !== undefined ||
      !result.isSuccess ||
      result.isFetching ||
      result.data !== null
    ) {
      return;
    }

    const controller = new AbortController();

    submissionController.current = controller;

    mutation.mutate({
      signal: controller.signal,
    });
  }

  if (submission?.status === "pending") {
    return (
      <p role="status" className="text-sm text-muted">
        Submitting and verifying execution...
      </p>
    );
  }

  if (submission?.status === "success") {
    const verifiedExecution = executionSchema.parse(submission.data);

    return (
      <div className="space-y-4">
        <p className="rounded-lg border border-success/20 bg-success/5 p-4 text-sm font-medium text-success">
          Persisted execution verified.
        </p>

        <ExecutionRecord execution={verifiedExecution} />

        <p className="text-xs leading-relaxed text-muted">
          Verification confirms the persisted execution record, not successful
          remediation.
        </p>
      </div>
    );
  }

  if (submission !== undefined) {
    return (
      <div className="space-y-4">
        <div className="rounded-lg border border-warning/20 bg-warning/5 p-4">
          <p role="alert" className="text-sm font-medium text-warning">
            Unable to verify the execution submission.
          </p>

          <p className="mt-2 text-xs leading-relaxed text-muted">
            The execution may already have been recorded. Do not submit another
            execution. Refresh the persisted execution record instead.
          </p>
        </div>

        {recoveryRequested && (
          <>
            {result.isFetching ? (
              <p role="status" className="text-sm text-muted">
                Checking persisted execution...
              </p>
            ) : result.isError ? (
              <p role="alert" className="text-sm text-danger">
                Unable to retrieve the persisted execution.
              </p>
            ) : result.data ? (
              <>
                <p className="text-sm text-warning">
                  A persisted execution was retrieved. The original submission
                  outcome remains unconfirmed.
                </p>

                <ExecutionRecord execution={result.data} />
              </>
            ) : (
              <p className="text-sm text-warning">
                No persisted execution could be confirmed.
              </p>
            )}
          </>
        )}

        <button
          type="button"
          disabled={result.isFetching}
          onClick={() => {
            setRecoveryRequested(true);
            void result.refetch();
          }}
          className="rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium text-accent hover:border-accent disabled:cursor-not-allowed disabled:opacity-40"
        >
          Refresh execution record
        </button>
      </div>
    );
  }

  if (result.isPending || result.isFetching) {
    return (
      <p role="status" className="text-sm text-muted">
        Checking existing execution...
      </p>
    );
  }

  if (result.isError) {
    return (
      <p
        role="alert"
        className="rounded-lg border border-danger/20 bg-danger/5 p-4 text-sm text-danger"
      >
        Unable to verify existing execution records.
      </p>
    );
  }

  if (result.data !== null) {
    return (
      <div className="space-y-3 rounded-lg border border-warning/20 bg-warning/5 p-4">
        <p className="text-sm font-medium text-warning">
          An execution already exists for this remediation attempt.
        </p>

        <ExecutionRecord execution={result.data} />
      </div>
    );
  }

  return (
    <>
      <p className="rounded-lg border border-success/20 bg-success/5 p-4 text-sm font-medium text-success">
        No existing execution found.
      </p>

      <p className="text-xs leading-relaxed text-muted">
        Final execution eligibility is determined by the backend.
      </p>

      <ExecutionConfirmation onExecute={submitExecution} />
    </>
  );
}

export default function ExecutionInitiation({
  token,
  review,
  allowConfirmation,
}: ExecutionInitiationProps) {
  const approval = review.approval;

  const eligible =
    allowConfirmation &&
    approval !== null &&
    approval.decision === "approved" &&
    review.approval_matches_current_review === true &&
    review.investigation.incident_context.fault_state !== undefined;

  return (
    <section
      aria-label="Execution initiation"
      className="rounded-xl border border-border bg-surface p-6"
    >
      <h2 className="text-base font-semibold">Execution initiation</h2>

      <div className="mt-5 space-y-4">
        {eligible ? (
          <ExecutionAvailability
            key={`${review.attempt.id}:${review.review_fingerprint}:${review.fingerprint_version}:${approval.id}`}
            token={token}
            review={review}
            approvalId={approval.id}
          />
        ) : (
          <div className="rounded-lg border border-warning/20 bg-warning/5 p-4">
            <p className="text-sm font-medium text-warning">
              Execution confirmation is unavailable.
            </p>

            <p className="mt-2 text-xs leading-relaxed text-muted">
              Execution requires a verified current approval and recorded
              fault-state binding.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
