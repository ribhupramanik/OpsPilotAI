import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import {
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  Fingerprint,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { Link } from "react-router-dom";
import PageHeading from "../../components/ui/PageHeading";
import { ApiError } from "../../lib/api/client";
import {
  getRemediationReview,
  recordRemediationApproval,
} from "../../lib/api/endpoints";
import {
  approvalRequestSchema,
  remediationReviewSchema,
  type ApprovalDecision,
  type ApprovalRequest,
  type RemediationReview as Review,
} from "../../lib/api/schemas";

import ExecutionInitiation from "./ExecutionInitiation";

type RemediationReviewProps = {
  token: string;
  attemptId: string;
};

class AuthorizationConflict extends Error {
  readonly reviewFingerprint: string;
  readonly fingerprintVersion: Review["fingerprint_version"];

  constructor(
    reviewFingerprint: string,
    fingerprintVersion: Review["fingerprint_version"],
  ) {
    super("Authorization conflict");

    this.name = "AuthorizationConflict";
    this.reviewFingerprint = reviewFingerprint;
    this.fingerprintVersion = fingerprintVersion;
  }
}

const actionLabels = {
  check_service_health: "Check service health",
  inspect_service_metrics: "Inspect service metrics",
  inspect_service_logs: "Inspect service logs",
  reset_demo_fault: "Reset demo fault",
};

const riskLabels = {
  low: "Low",
  medium: "Medium",
  high: "High",
};

function formatTimestamp(value: string): string {
  return new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

function ReviewSection({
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

function ReviewMetadata({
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

function ReviewTextList({
  title,
  entries,
}: {
  title: string;
  entries: string[];
}) {
  return (
    <div className="space-y-3">
      <h3 className="text-sm font-medium text-muted">{title}</h3>

      <ul className="list-disc space-y-2 pl-5 text-sm leading-relaxed">
        {entries.map((entry, index) => (
          <li key={index} className="whitespace-pre-wrap break-words">
            {entry}
          </li>
        ))}
      </ul>
    </div>
  );
}

function AuthorizationForm({
  reviewFingerprint,
  onRecordDecision,
}: {
  reviewFingerprint: string;
  onRecordDecision: (request: ApprovalRequest) => void;
}) {
  const [decision, setDecision] = useState<ApprovalDecision | null>(null);

  const [reason, setReason] = useState("");

  const validation = approvalRequestSchema.safeParse({
    decision,
    reason,
    review_fingerprint: reviewFingerprint,
  });

  return (
    <ReviewSection title="Record authorization decision">
      <p className="text-sm leading-relaxed text-muted">
        Review the proposed actions, investigation and supporting evidence
        before recording your decision.
      </p>

      <fieldset className="space-y-3">
        <legend className="mb-3 text-sm font-medium">
          Authorization decision
        </legend>

        <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border bg-background p-4">
          <input
            type="radio"
            name="authorization-decision"
            value="approved"
            checked={decision === "approved"}
            onChange={() => setDecision("approved")}
            className="mt-1 accent-accent"
            aria-label="Approve"
          />

          <div>
            <span className="text-sm font-semibold text-success">Approve</span>

            <p className="mt-1 text-xs leading-relaxed text-muted">
              Authorize the reviewed remediation proposal subject to
              execution-time safety checks.
            </p>
          </div>
        </label>

        <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-border bg-background p-4">
          <input
            type="radio"
            name="authorization-decision"
            value="rejected"
            checked={decision === "rejected"}
            onChange={() => setDecision("rejected")}
            className="mt-1 accent-accent"
            aria-label="Reject"
          />

          <div>
            <span className="text-sm font-semibold text-danger">Reject</span>

            <p className="mt-1 text-xs leading-relaxed text-muted">
              Decline authorization for the reviewed remediation proposal.
            </p>
          </div>
        </label>
      </fieldset>

      <div className="space-y-2">
        <label htmlFor="authorization-reason" className="text-sm font-medium">
          Decision reason
        </label>

        <textarea
          id="authorization-reason"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          rows={4}
          placeholder="Explain the reasoning behind your decision."
          aria-describedby="authorization-reason-requirements"
          className="w-full resize-y rounded-lg border border-border bg-background p-3 text-sm outline-none transition-colors placeholder:text-muted focus:border-accent"
        />

        <div
          id="authorization-reason-requirements"
          className="flex flex-wrap justify-between gap-2 text-xs text-muted"
        >
          <span>A reason containing 1–500 characters is required.</span>

          <span>{reason.trim().length}/500</span>
        </div>
      </div>

      <div className="rounded-lg border border-warning/20 bg-warning/5 p-4">
        <p className="text-xs leading-relaxed text-warning">
          An authorization decision is final for this remediation attempt and is
          bound to the reviewed fingerprint. Recording a decision does not
          execute remediation.
        </p>
      </div>

      <button
        type="button"
        disabled={!validation.success}
        onClick={
          validation.success
            ? () => onRecordDecision(validation.data)
            : undefined
        }
        className="rounded-lg bg-accent px-4 py-2.5 text-sm font-semibold text-background transition-opacity disabled:cursor-not-allowed disabled:opacity-40"
      >
        Record decision
      </button>
    </ReviewSection>
  );
}

function AuthorizationDecision({ review }: { review: Review }) {
  const { approval } = review;

  return (
    <ReviewSection title="Authorization decision">
      {approval === null ? (
        <div className="rounded-lg border border-warning/20 bg-warning/5 p-4">
          <p className="text-sm font-medium text-warning">
            No final decision recorded.
          </p>

          <p className="mt-2 text-xs leading-relaxed text-muted">
            This proposal is awaiting a human authorization decision.
          </p>
        </div>
      ) : (
        <>
          {review.approval_matches_current_review === true ? (
            <div className="rounded-lg border border-border bg-background p-4">
              <p
                data-decision={approval.decision}
                className="text-sm font-semibold data-[decision=approved]:text-success data-[decision=rejected]:text-danger"
              >
                {approval.decision === "approved" ? "Approved" : "Rejected"}
              </p>

              <p className="mt-2 text-xs text-muted">
                Decision matches the current review.
              </p>
            </div>
          ) : (
            <div className="rounded-lg border border-warning/30 bg-warning/5 p-4">
              <p className="text-sm font-semibold text-warning">
                Historical decision
              </p>

              <p className="mt-2 text-sm font-medium">
                {approval.decision === "approved" ? "Approved" : "Rejected"}
              </p>

              <p className="mt-3 text-xs leading-relaxed text-warning">
                The recorded decision does not match the current review.
              </p>

              <p className="mt-2 text-xs leading-relaxed text-muted">
                This decision must not authorize the current proposal.
              </p>
            </div>
          )}

          <ReviewMetadata
            entries={[
              {
                label: "Approval identifier",
                value: approval.id,
              },
              {
                label: "Reviewer",
                value: approval.reviewer_id,
              },
              {
                label: "Decision timestamp",
                value: formatTimestamp(approval.decided_at),
              },
              {
                label: "Decision reason",
                value: approval.reason,
              },
              {
                label: "Recorded review fingerprint",
                value: approval.review_fingerprint,
              },
              {
                label: "Recorded fingerprint version",
                value: String(approval.fingerprint_version),
              },
            ]}
          />
        </>
      )}

      <p className="border-t border-border pt-4 text-xs leading-relaxed text-muted">
        A recorded approval does not execute remediation.
      </p>
    </ReviewSection>
  );
}

export default function RemediationReview({
  token,
  attemptId,
}: RemediationReviewProps) {
  const result = useQuery({
    queryKey: ["remediation", "review", attemptId.toLowerCase()],
    queryFn: ({ signal }) => getRemediationReview(token, attemptId, signal),
    meta: {
      requiresOperator: true,
    },
    staleTime: 0,
    retry: false,
    refetchOnMount: "always",
  });
  const queryClient = useQueryClient();

  const submissionController = useRef<AbortController | null>(null);

  const [recoveredAuthorization, setRecoveredAuthorization] = useState<{
    error: unknown;
    review: Review;
  } | null>(null);

  const mutationKey = ["remediation", "authorization", attemptId.toLowerCase()];

  const [submission] = useMutationState({
    filters: {
      mutationKey,
      exact: true,
    },
    select: (entry) => entry.state,
  });

  const submissionStatus = submission?.status;

  const conflict =
    submission?.error instanceof AuthorizationConflict
      ? submission.error
      : null;

  useLayoutEffect(() => {
    return () => {
      submissionController.current?.abort();
      submissionController.current = null;
    };
  }, [token, attemptId]);

  const mutation = useMutation({
    mutationKey,
    mutationFn: async ({
      request,
      signal,
      fingerprintVersion,
    }: {
      request: ApprovalRequest;
      signal: AbortSignal;
      fingerprintVersion: Review["fingerprint_version"];
    }) => {
      const acknowledgement = await recordRemediationApproval(
        token,
        attemptId,
        request,
        signal,
      ).catch((error: unknown) => {
        if (
          !signal.aborted &&
          error instanceof ApiError &&
          error.code === "http_error" &&
          error.status === 409
        ) {
          throw new AuthorizationConflict(
            request.review_fingerprint,
            fingerprintVersion,
          );
        }

        throw error;
      });

      signal.throwIfAborted();

      const verification = await result.refetch({
        throwOnError: true,
      });

      signal.throwIfAborted();

      const persistedReview = verification.data;
      const persistedApproval = persistedReview?.approval;

      if (
        persistedReview === undefined ||
        persistedApproval === undefined ||
        persistedApproval === null ||
        persistedReview.attempt.id.toLowerCase() !== attemptId.toLowerCase() ||
        persistedApproval.id.toLowerCase() !==
          acknowledgement.approval_id.toLowerCase() ||
        persistedApproval.remediation_attempt_id.toLowerCase() !==
          attemptId.toLowerCase() ||
        persistedApproval.decision !== request.decision ||
        persistedApproval.reason !== request.reason ||
        persistedApproval.review_fingerprint !== request.review_fingerprint ||
        persistedReview.review_fingerprint !== request.review_fingerprint ||
        persistedApproval.fingerprint_version !==
          persistedReview.fingerprint_version ||
        persistedReview.fingerprint_version !== fingerprintVersion ||
        persistedReview.approval_matches_current_review !== true
      ) {
        throw new ApiError("invalid_response");
      }

      return persistedApproval;
    },
    meta: {
      requiresOperator: true,
    },
    retry: false,
    networkMode: "always",
    gcTime: Infinity,
  });

  function submitDecision(
    request: ApprovalRequest,
    fingerprintVersion: Review["fingerprint_version"],
  ) {
    const existingSubmission = queryClient.getMutationCache().find({
      mutationKey,
      exact: true,
    });

    if (existingSubmission !== undefined) {
      return;
    }

    const controller = new AbortController();

    submissionController.current = controller;

    mutation.mutate({
      request,
      signal: controller.signal,
      fingerprintVersion,
    });
  }

  async function refreshReview() {
    setRecoveredAuthorization(null);

    if (submissionStatus !== "error") {
      await result.refetch();
      return;
    }

    const mutationCache = queryClient.getMutationCache();

    const cachedSubmission = mutationCache.find({
      mutationKey,
      exact: true,
    });

    const submissionError = submission?.error;

    submissionController.current?.abort();

    const controller = new AbortController();

    submissionController.current = controller;

    const refreshed = await result.refetch();

    if (
      controller.signal.aborted ||
      !refreshed.isSuccess ||
      cachedSubmission === undefined ||
      cachedSubmission.state.status !== "error" ||
      cachedSubmission.state.error !== submissionError ||
      mutationCache.find({
        mutationKey,
        exact: true,
      }) !== cachedSubmission
    ) {
      return;
    }

    if (
      conflict !== null &&
      refreshed.data?.fingerprint_version !== conflict.fingerprintVersion
    ) {
      return;
    }

    const validation = remediationReviewSchema.safeParse(refreshed.data);

    if (!validation.success) {
      return;
    }

    const refreshedReview = validation.data;

    if (refreshedReview.attempt.id.toLowerCase() !== attemptId.toLowerCase()) {
      return;
    }

    if (conflict === null) {
      if (refreshedReview.approval !== null) {
        setRecoveredAuthorization({
          error: submissionError,
          review: refreshed.data,
        });
      }

      return;
    }

    const canReconcile =
      refreshedReview.approval !== null ||
      refreshedReview.review_fingerprint !== conflict.reviewFingerprint;

    if (!canReconcile) {
      return;
    }

    mutationCache.remove(cachedSubmission);

    mutation.reset();
  }

  const heading = (
    <PageHeading
      title="Remediation review"
      description="Fingerprint-bound human authorization review."
    />
  );

  const backLink = (
    <Link
      to={`/remediation/${attemptId}`}
      className="mb-6 inline-flex items-center gap-2 text-sm font-medium text-accent transition-colors hover:text-foreground"
    >
      <ArrowLeft className="h-4 w-4" />
      Back to remediation attempt
    </Link>
  );

  if (result.isPending || result.isFetching || submissionStatus === "pending") {
    return (
      <>
        {backLink}
        {heading}

        <section
          role="status"
          className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface"
        >
          <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

          <p className="text-sm text-muted">
            {submissionStatus === "pending"
              ? "Recording and verifying authorization decision..."
              : "Loading remediation review..."}
          </p>
        </section>
      </>
    );
  }

  if (result.isError) {
    const status =
      result.error instanceof ApiError ? result.error.status : undefined;

    const message =
      status === 404
        ? "Remediation attempt not found."
        : status === 409
          ? "Remediation attempt is not eligible for review."
          : "Unable to load remediation review.";

    return (
      <>
        {backLink}
        {heading}

        <section className="flex min-h-80 flex-col items-center justify-center gap-4 rounded-xl border border-border bg-surface p-6 text-center">
          <AlertTriangle className="h-9 w-9 text-danger" />

          <p role="alert" className="text-sm font-medium text-danger">
            {message}
          </p>

          <p className="text-xs text-muted">
            No authorization decision can be made without a valid review
            response.
          </p>

          {status !== 404 && status !== 409 && (
            <button
              type="button"
              onClick={() => void refreshReview()}
              className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium transition-colors hover:border-accent hover:text-accent"
            >
              <RefreshCw className="h-4 w-4" />
              Retry
            </button>
          )}
        </section>
      </>
    );
  }

  const review = result.data;
  const { attempt, investigation } = review;

  const hasRecoveredAuthorization =
    submissionStatus === "error" &&
    conflict === null &&
    recoveredAuthorization !== null &&
    recoveredAuthorization.error === submission?.error &&
    recoveredAuthorization.review === review &&
    review.approval !== null;

  if (attempt.status !== "planned" || investigation.status !== "completed") {
    return (
      <>
        {backLink}
        {heading}

        <section className="rounded-xl border border-danger/20 bg-surface p-6">
          <p role="alert" className="text-sm font-medium text-danger">
            Invalid remediation review response.
          </p>
        </section>
      </>
    );
  }

  const context = investigation.incident_context;

  return (
    <>
      {backLink}
      {heading}

      <div className="space-y-6">
        <ReviewSection title="Review integrity">
          <div className="flex items-start gap-3">
            <ShieldCheck className="h-6 w-6 shrink-0 text-success" />

            <div>
              <p className="text-sm font-medium text-success">
                Validated review response.
              </p>

              <p className="mt-2 text-xs leading-relaxed text-muted">
                The proposal, investigation and supporting evidence were
                returned together by the backend review endpoint.
              </p>
            </div>
          </div>

          <div className="rounded-lg border border-border bg-background p-4">
            <div className="flex items-center gap-2">
              <Fingerprint className="h-5 w-5 text-accent" />

              <h3 className="text-sm font-medium">Review fingerprint</h3>
            </div>

            <p className="mt-3 break-all font-mono text-xs leading-relaxed text-accent">
              {review.review_fingerprint}
            </p>

            <p className="mt-3 text-xs text-muted">
              Fingerprint version {review.fingerprint_version}
            </p>
          </div>

          <p className="text-xs leading-relaxed text-muted">
            This fingerprint identifies the backend review snapshot. It does not
            establish current execution eligibility.
          </p>

          <button
            type="button"
            onClick={() => void refreshReview()}
            className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium text-accent hover:border-accent"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh review
          </button>
        </ReviewSection>

        <ReviewSection title="Reviewed remediation proposal">
          <ReviewMetadata
            entries={[
              {
                label: "Remediation attempt",
                value: attempt.id,
              },
              {
                label: "Planning model",
                value: attempt.model_name,
              },
              {
                label: "Risk classification",
                value: riskLabels[attempt.risk_level],
              },
              {
                label: "Planning outcome",
                value: attempt.status,
              },
              {
                label: "Changes state",
                value: String(attempt.changes_state),
              },
              {
                label: "Requires approval",
                value: String(attempt.requires_approval),
              },
              {
                label: "Created at",
                value: formatTimestamp(attempt.created_at),
              },
            ]}
          />

          <p className="whitespace-pre-wrap break-words border-t border-border pt-4 text-sm leading-relaxed">
            {attempt.plan.summary}
          </p>

          <h3 className="text-sm font-semibold">Ordered actions</h3>

          <div className="space-y-3">
            {attempt.plan.actions.map((action, index) => (
              <article
                key={action.action}
                className="rounded-lg border border-border bg-background p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h4 className="text-sm font-semibold">
                    {index + 1}. {actionLabels[action.action]}
                  </h4>

                  <span className="text-xs text-muted">
                    {action.action === "reset_demo_fault"
                      ? "State-changing"
                      : "Read-only"}
                  </span>
                </div>

                <p className="mt-3 font-mono text-xs text-muted">
                  {action.target_service}
                </p>

                <p className="mt-3 whitespace-pre-wrap break-words text-sm leading-relaxed">
                  {action.reason}
                </p>

                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <span className="text-xs text-muted">
                    Supporting evidence:
                  </span>

                  {action.evidence_ids.map((identifier) => (
                    <span
                      key={identifier}
                      className="rounded-md border border-accent/20 bg-accent/10 px-2 py-1 font-mono text-xs text-accent"
                    >
                      {identifier}
                    </span>
                  ))}
                </div>
              </article>
            ))}
          </div>

          <ReviewTextList
            title="Proposal limitations"
            entries={attempt.plan.limitations}
          />
        </ReviewSection>

        <ReviewSection title="Reviewed investigation">
          <h3 className="text-sm font-semibold">{context.title}</h3>

          <ReviewMetadata
            entries={[
              {
                label: "Investigation identifier",
                value: investigation.id,
              },
              {
                label: "Incident identifier",
                value: investigation.incident_id,
              },
              {
                label: "Investigation model",
                value: investigation.model_name,
              },
              {
                label: "Investigation outcome",
                value: investigation.status,
              },
              {
                label: "Service",
                value: context.service_name,
              },
              {
                label: "Incident kind",
                value: context.incident_kind,
              },
              {
                label: "Severity",
                value: context.severity,
              },
              {
                label: "First observed",
                value: formatTimestamp(context.first_observed_at),
              },
              {
                label: "Last observed",
                value: formatTimestamp(context.last_observed_at),
              },
              {
                label: "Tool calls used",
                value: String(investigation.tool_calls_used),
              },
              {
                label: "Investigation created at",
                value: formatTimestamp(investigation.created_at),
              },
            ]}
          />

          {context.fault_state === undefined ? (
            <p className="rounded-lg border border-border bg-background p-4 text-xs text-muted">
              No fault-state binding recorded.
            </p>
          ) : (
            <div className="space-y-4 rounded-lg border border-border bg-background p-4">
              <h3 className="text-sm font-semibold">
                Recorded fault-state binding
              </h3>

              <ReviewMetadata
                entries={[
                  {
                    label: "Fault instance",
                    value: context.fault_state.instance_id,
                  },
                  {
                    label: "Fault generation",
                    value: String(context.fault_state.generation),
                  },
                  {
                    label: "Recorded fault mode",
                    value: context.fault_state.mode,
                  },
                  {
                    label: "Fault changed at",
                    value: formatTimestamp(context.fault_state.changed_at),
                  },
                ]}
              />

              <p className="text-xs text-muted">
                This is historical investigation context, not a live fault-state
                check.
              </p>
            </div>
          )}

          <p className="whitespace-pre-wrap break-words border-t border-border pt-4 text-sm leading-relaxed">
            {investigation.report.summary}
          </p>

          <h3 className="text-sm font-semibold">Root-cause hypotheses</h3>

          {investigation.report.hypotheses.map((hypothesis, index) => (
            <article
              key={index}
              className="space-y-3 rounded-lg border border-border bg-background p-4"
            >
              <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
                {hypothesis.statement}
              </p>

              <p className="text-xs text-muted">
                Confidence: {hypothesis.confidence}
              </p>

              <p className="text-xs text-accent">
                Evidence: {hypothesis.evidence_ids.join(", ")}
              </p>
            </article>
          ))}

          <ReviewTextList
            title="Investigation recommendations"
            entries={investigation.report.recommended_actions}
          />

          <ReviewTextList
            title="Investigation limitations"
            entries={investigation.report.limitations}
          />
        </ReviewSection>

        <ReviewSection title="Reviewed evidence">
          {investigation.evidence.map((record) => (
            <article
              key={record.evidence_id}
              className="space-y-3 rounded-lg border border-border bg-background p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span className="font-mono text-xs font-semibold text-accent">
                  {record.evidence_id}
                </span>

                <span className="text-xs text-muted">{record.source}</span>
              </div>

              <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
                {record.summary}
              </p>

              <time
                dateTime={record.observed_at}
                className="block text-xs text-muted"
              >
                {formatTimestamp(record.observed_at)}
              </time>
            </article>
          ))}
        </ReviewSection>

        {(submissionStatus !== "error" || hasRecoveredAuthorization) && (
          <AuthorizationDecision review={review} />
        )}

        {submissionStatus === "error" && (
          <ReviewSection title="Authorization submission">
            <p role="alert" className="text-sm font-medium text-warning">
              {conflict !== null
                ? "Authorization conflict. Refresh the review before continuing."
                : hasRecoveredAuthorization
                  ? "A persisted authorization decision was retrieved. The original submission outcome remains unconfirmed."
                  : "Unable to verify the authorization submission."}
            </p>

            <p className="text-xs leading-relaxed text-muted">
              {conflict !== null
                ? "The submitted decision conflicts with the persisted remediation state. Retrieve a fresh review before making another authorization decision."
                : hasRecoveredAuthorization
                  ? "The displayed decision represents the persisted authorization state. No additional authorization submission is permitted."
                  : "The decision may already have been recorded. Do not submit another decision. Refresh the review to inspect the persisted authorization state."}
            </p>
          </ReviewSection>
        )}

        {review.approval === null && submissionStatus === undefined && (
          <AuthorizationForm
            key={`${attempt.id}:${review.review_fingerprint}:${review.fingerprint_version}`}
            reviewFingerprint={review.review_fingerprint}
            onRecordDecision={(request) =>
              submitDecision(request, review.fingerprint_version)
            }
          />
        )}

        <ExecutionInitiation
          token={token}
          review={review}
          allowConfirmation={submissionStatus !== "error"}
        />
      </div>
    </>
  );
}
