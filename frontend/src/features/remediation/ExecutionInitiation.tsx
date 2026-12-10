import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError } from "../../lib/api/client";
import { getRemediationExecutionForAttempt } from "../../lib/api/endpoints";
import type { RemediationReview } from "../../lib/api/schemas";

type ExecutionInitiationProps = {
  token: string;
  review: RemediationReview;
  allowConfirmation: boolean;
};

type ExecutionAvailabilityProps = {
  token: string;
  review: RemediationReview;
};

function ExecutionConfirmation() {
  const [confirmed, setConfirmed] = useState(false);

  return (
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
  );
}

function ExecutionAvailability({ token, review }: ExecutionAvailabilityProps) {
  const attemptId = review.attempt.id;

  const result = useQuery({
    queryKey: [
      "remediation",
      "execution-availability",
      attemptId.toLowerCase(),
      review.review_fingerprint,
      review.fingerprint_version,
      review.approval?.id,
    ],
    queryFn: async ({ signal }) => {
      try {
        return await getRemediationExecutionForAttempt(
          token,
          attemptId,
          signal,
        );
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

        <dl className="space-y-3">
          <div>
            <dt className="text-xs text-muted">Execution identifier</dt>

            <dd className="mt-1 break-all font-mono text-sm">
              {result.data.id}
            </dd>
          </div>

          <div>
            <dt className="text-xs text-muted">Execution status</dt>

            <dd className="mt-1 text-sm font-medium">{result.data.status}</dd>
          </div>
        </dl>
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

      <ExecutionConfirmation />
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
