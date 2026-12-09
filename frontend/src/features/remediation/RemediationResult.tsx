import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  Inbox,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { Link } from "react-router-dom";
import PageHeading from "../../components/ui/PageHeading";
import { ApiError } from "../../lib/api/client";
import { getRemediationAttempt } from "../../lib/api/endpoints";
import RemediationEvidenceVerification from "./RemediationEvidenceVerification";

type RemediationResultProps = {
  token: string;
  attemptId: string;
};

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

const actionLabels = {
  check_service_health: "Check service health",
  inspect_service_metrics: "Inspect service metrics",
  inspect_service_logs: "Inspect service logs",
  reset_demo_fault: "Reset demo fault",
};

function formatTimestamp(value: string): string {
  return new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

function ResultSection({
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

      <div className="mt-5">{children}</div>
    </section>
  );
}

function ClassificationCard({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone: "neutral" | "success" | "warning" | "danger";
}) {
  return (
    <section
      aria-label={label}
      className="rounded-xl border border-border bg-surface p-5"
    >
      <p className="text-xs font-medium text-muted">{label}</p>

      <p
        data-tone={tone}
        className="mt-4 text-lg font-semibold data-[tone=neutral]:text-muted data-[tone=success]:text-success data-[tone=warning]:text-warning data-[tone=danger]:text-danger"
      >
        {value}
      </p>
    </section>
  );
}

function Limitations({ entries }: { entries: string[] }) {
  return (
    <ResultSection title="Remediation limitations">
      {entries.length === 0 ? (
        <p className="text-sm text-muted">No limitations reported.</p>
      ) : (
        <ul className="list-disc space-y-3 pl-5 text-sm leading-relaxed text-foreground">
          {entries.map((entry, index) => (
            <li
              key={`${index}-${entry}`}
              className="whitespace-pre-wrap break-words"
            >
              {entry}
            </li>
          ))}
        </ul>
      )}
    </ResultSection>
  );
}

export default function RemediationResult({
  token,
  attemptId,
}: RemediationResultProps) {
  const result = useQuery({
    queryKey: ["remediation", "detail", attemptId],
    queryFn: ({ signal }) => getRemediationAttempt(token, attemptId, signal),
    meta: {
      requiresOperator: true,
    },
  });

  if (result.isPending) {
    return (
      <>
        <PageHeading
          title="Remediation attempt"
          description="Retrieve the persisted remediation planning outcome."
        />

        <section
          role="status"
          className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface"
        >
          <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

          <p className="text-sm text-muted">Loading remediation results...</p>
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
          title="Remediation attempt"
          description="Retrieve the persisted remediation planning outcome."
        />

        <section className="flex min-h-80 flex-col items-center justify-center gap-4 rounded-xl border border-border bg-surface p-6 text-center">
          {notFound ? (
            <>
              <Inbox className="h-9 w-9 text-muted" />

              <p className="text-sm font-medium">
                Remediation attempt not found.
              </p>

              <p className="text-xs text-muted">
                The requested remediation record could not be located.
              </p>
            </>
          ) : (
            <>
              <AlertTriangle className="h-9 w-9 text-danger" />

              <p role="alert" className="text-sm font-medium text-danger">
                Unable to load remediation results.
              </p>

              <button
                type="button"
                onClick={() => void result.refetch()}
                className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium transition-colors hover:border-accent hover:text-accent"
              >
                <RefreshCw className="h-4 w-4" />
                Retry
              </button>
            </>
          )}

          <Link
            to="/investigations"
            className="text-xs font-medium text-accent hover:text-foreground"
          >
            Return to investigations
          </Link>
        </section>
      </>
    );
  }

  const attempt = result.data;

  const outcomeTones = {
    planned: "success",
    abstained: "warning",
    failed: "danger",
  } as const;

  return (
    <>
      <Link
        to={`/investigations/${attempt.investigation_id}`}
        className="mb-6 inline-flex items-center gap-2 text-sm font-medium text-accent transition-colors hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to investigation
      </Link>

      <PageHeading
        title="Remediation attempt"
        description="Persisted, policy-controlled remediation planning outcome."
      />

      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <ClassificationCard
          label="Planning outcome"
          value={outcomeLabels[attempt.status]}
          tone={outcomeTones[attempt.status]}
        />

        <ClassificationCard
          label="Risk classification"
          value={
            attempt.risk_level === null
              ? "Unavailable"
              : riskLabels[attempt.risk_level]
          }
          tone={
            attempt.risk_level === null
              ? "neutral"
              : attempt.risk_level === "low"
                ? "success"
                : "warning"
          }
        />

        <ClassificationCard
          label="State change"
          value={
            attempt.changes_state === null
              ? "Unavailable"
              : attempt.changes_state
                ? "Yes"
                : "No"
          }
          tone={
            attempt.changes_state === null
              ? "neutral"
              : attempt.changes_state
                ? "warning"
                : "success"
          }
        />

        <ClassificationCard
          label="Approval requirement"
          value={
            attempt.requires_approval === null
              ? "Unavailable"
              : attempt.requires_approval
                ? "Required"
                : "Not required"
          }
          tone={
            attempt.requires_approval === null
              ? "neutral"
              : attempt.requires_approval
                ? "warning"
                : "success"
          }
        />
      </div>

      <div className="space-y-6">
        {attempt.status === "planned" ? (
          <>
            <ResultSection title="Remediation summary">
              <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
                {attempt.plan.summary}
              </p>
            </ResultSection>

            <ResultSection title="Proposed actions">
              <p className="mb-5 text-xs leading-relaxed text-muted">
                Actions are displayed in their persisted execution order. This
                is a proposal, not an execution record.
              </p>

              <div className="space-y-4">
                {attempt.plan.actions.map((action, index) => {
                  const changesState = action.action === "reset_demo_fault";

                  return (
                    <article
                      key={action.action}
                      className="rounded-lg border border-border bg-background p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-3">
                          <span className="flex h-8 w-8 items-center justify-center rounded-md border border-accent/20 bg-accent/10 text-sm font-semibold text-accent">
                            {index + 1}
                          </span>

                          <h3 className="text-sm font-semibold">
                            {actionLabels[action.action]}
                          </h3>
                        </div>

                        <span
                          data-state-changing={changesState}
                          className="rounded-md border border-border px-2.5 py-1 text-xs font-medium text-muted data-[state-changing=true]:border-warning/20 data-[state-changing=true]:bg-warning/10 data-[state-changing=true]:text-warning"
                        >
                          {changesState ? "State-changing" : "Read-only"}
                        </span>
                      </div>

                      <div className="mt-4 flex items-center gap-2">
                        <span className="text-xs text-muted">Target:</span>

                        <span className="font-mono text-xs text-foreground">
                          {action.target_service}
                        </span>
                      </div>

                      <p className="mt-4 whitespace-pre-wrap break-words text-sm leading-relaxed">
                        {action.reason}
                      </p>

                      <div className="mt-4 flex flex-wrap items-center gap-2">
                        <span className="text-xs text-muted">
                          Supporting evidence:
                        </span>

                        {action.evidence_ids.map((identifier) => (
                          <Link
                            key={identifier}
                            to={`/investigations/${attempt.investigation_id}#evidence-${identifier}`}
                            className="rounded-md border border-accent/20 bg-accent/10 px-2.5 py-1 font-mono text-xs text-accent transition-colors hover:bg-accent/20"
                          >
                            {identifier}
                          </Link>
                        ))}
                      </div>
                    </article>
                  );
                })}
              </div>
            </ResultSection>

            <Limitations entries={attempt.plan.limitations} />

            <RemediationEvidenceVerification
              token={token}
              attempt={attempt}
            />

            {attempt.requires_approval && (
              <section
                aria-label="Human authorization review"
                className="rounded-xl border border-accent/20 bg-surface p-6"
              >
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <h2 className="text-base font-semibold">
                      Human authorization review
                    </h2>

                    <p className="mt-2 text-xs leading-relaxed text-muted">
                      Inspect the current fingerprint-bound
                      proposal and any recorded decision.
                    </p>
                  </div>

                  <Link
                    to={`/remediation/${attempt.id}/review`}
                    className="inline-flex items-center gap-2 rounded-lg border border-accent/30 bg-accent/10 px-4 py-2.5 text-sm font-medium text-accent transition-colors hover:bg-accent/20"
                  >
                    <ShieldCheck className="h-4 w-4" />
                    Review remediation proposal
                  </Link>
                </div>
              </section>
            )}

            <section
              aria-label="Authorization boundary"
              className="rounded-xl border border-warning/20 bg-surface p-6"
            >
              <div className="flex items-start gap-3">
                <ShieldCheck className="h-6 w-6 shrink-0 text-warning" />

                <div>
                  <h2 className="text-base font-semibold">
                    Authorization boundary
                  </h2>

                  <p className="mt-3 text-sm leading-relaxed text-foreground">
                    This proposal does not authorize or execute remediation.
                  </p>

                  <p className="mt-3 text-xs leading-relaxed text-muted">
                    Planning classifications do not establish current execution
                    eligibility. Authorization and execution require separate
                    verification.
                  </p>
                </div>
              </div>
            </section>
          </>
        ) : attempt.status === "abstained" ? (
          <>
            <ResultSection title="Remediation abstention">
              <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
                {attempt.abstention.summary}
              </p>

              <p className="mt-4 text-xs leading-relaxed text-muted">
                The planner did not produce a remediation action sequence.
              </p>
            </ResultSection>

            <Limitations entries={attempt.abstention.limitations} />
          </>
        ) : (
          <section
            aria-label="Remediation planning failure"
            className="rounded-xl border border-danger/20 bg-surface p-6"
          >
            <div className="flex items-start gap-3">
              <AlertTriangle className="h-6 w-6 shrink-0 text-danger" />

              <div>
                <h2 className="text-base font-semibold text-danger">
                  Remediation planning failed.
                </h2>

                <p className="mt-3 text-sm leading-relaxed text-muted">
                  The planning attempt was recorded, but no validated
                  remediation plan was produced.
                </p>

                <p className="mt-3 text-xs leading-relaxed text-muted">
                  Review the operational service logs before initiating another
                  planning attempt.
                </p>
              </div>
            </div>
          </section>
        )}

        <ResultSection title="Remediation metadata">
          <dl className="grid gap-6 sm:grid-cols-2">
            <div>
              <dt className="text-xs text-muted">Model</dt>

              <dd className="mt-2 break-words text-sm font-medium">
                {attempt.model_name}
              </dd>
            </div>

            <div>
              <dt className="text-xs text-muted">Created at</dt>

              <dd className="mt-2 text-sm font-medium tabular-nums">
                <time dateTime={attempt.created_at}>
                  {formatTimestamp(attempt.created_at)}
                </time>
              </dd>
            </div>

            <div>
              <dt className="text-xs text-muted">
                Remediation attempt identifier
              </dt>

              <dd className="mt-2 break-all font-mono text-xs">{attempt.id}</dd>
            </div>

            <div>
              <dt className="text-xs text-muted">Originating investigation</dt>

              <dd className="mt-2 break-all font-mono text-xs">
                {attempt.investigation_id}
              </dd>
            </div>
          </dl>
        </ResultSection>
      </div>
    </>
  );
}
