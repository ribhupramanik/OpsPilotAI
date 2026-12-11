import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  BrainCircuit,
  Inbox,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";
import { Link } from "react-router-dom";
import PageHeading from "../../components/ui/PageHeading";
import RemediationInitiation from "../remediation/RemediationInitiation";
import { ApiError } from "../../lib/api/client";
import { getInvestigation } from "../../lib/api/endpoints";

type InvestigationResultProps = {
  token: string;
  investigationId: string;
};

type ResultSectionProps = {
  title: string;
  children: ReactNode;
};

const statusLabels = {
  completed: "Completed",
  insufficient_evidence: "Insufficient evidence",
  failed: "Failed",
};

const confidenceLabels = {
  low: "Low confidence",
  medium: "Medium confidence",
  high: "High confidence",
};

const sourceLabels = {
  prometheus: "Prometheus",
  loki: "Loki",
};

function getInvestigationFailureDetails(errorCode: string) {
  switch (errorCode) {
    case "provider_error":
      return {
        category: "Provider error",
        guidance:
          "Review the API service logs for the provider error before running another investigation.",
      };

    case "invalid_report":
      return {
        category: "Invalid AI response",
        guidance:
          "Review the investigation validation diagnostics before running another investigation.",
      };

    case "deadline_exceeded":
      return {
        category: "Investigation deadline exceeded",
        guidance:
          "Review provider and observability service responsiveness before running another investigation.",
      };

    default:
      return {
        category: "Unknown investigation failure",
        guidance:
          "Review the operational service logs before attempting another investigation.",
      };
  }
}

function getInvestigationStageLabel(errorStage: string): string {
  switch (errorStage) {
    case "reason":
      return "Agent reasoning";

    case "execute_tools":
      return "Evidence collection";

    case "finalize":
      return "Report generation";

    default:
      return "Unknown stage";
  }
}

function formatTimestamp(value: string): string {
  return new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

function ResultSection({ title, children }: ResultSectionProps) {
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

function TextEntries({
  entries,
  emptyMessage,
}: {
  entries: string[];
  emptyMessage: string;
}) {
  if (entries.length === 0) {
    return <p className="text-sm text-muted">{emptyMessage}</p>;
  }

  return (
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
  );
}

export default function InvestigationResult({
  token,
  investigationId,
}: InvestigationResultProps) {
  const result = useQuery({
    queryKey: ["investigations", "detail", investigationId],
    queryFn: ({ signal }) => getInvestigation(token, investigationId, signal),
    meta: {
      requiresOperator: true,
    },
  });

  if (result.isPending) {
    return (
      <>
        <PageHeading
          title="Investigation results"
          description="Retrieve the persisted AI investigation."
        />

        <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface">
          <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

          <p className="text-sm text-muted">Loading investigation results...</p>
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
          title="Investigation results"
          description="Retrieve the persisted AI investigation."
        />

        <section className="flex min-h-80 flex-col items-center justify-center gap-4 rounded-xl border border-border bg-surface p-6 text-center">
          {notFound ? (
            <>
              <Inbox className="h-9 w-9 text-muted" />

              <p className="text-sm font-medium">Investigation not found.</p>

              <p className="text-xs text-muted">
                The requested investigation could not be located.
              </p>
            </>
          ) : (
            <>
              <AlertTriangle className="h-9 w-9 text-danger" />

              <p role="alert" className="text-sm text-danger">
                Unable to load investigation results.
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
            to="/incidents"
            className="text-xs font-medium text-accent hover:text-foreground"
          >
            Return to incidents
          </Link>
        </section>
      </>
    );
  }

  const investigation = result.data;

  return (
    <>
      <Link
        to={`/incidents/${investigation.incident_id}`}
        className="mb-6 inline-flex items-center gap-2 text-sm font-medium text-accent transition-colors hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to incident
      </Link>

      <PageHeading
        title="Investigation results"
        description={investigation.incident_context.title}
      />

      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        <section
          aria-label="Investigation outcome"
          className="rounded-xl border border-border bg-surface p-5"
        >
          <p className="text-xs font-medium text-muted">Outcome</p>

          <p
            data-status={investigation.status}
            className="mt-4 text-lg font-semibold data-[status=completed]:text-success data-[status=insufficient_evidence]:text-warning data-[status=failed]:text-danger"
          >
            {statusLabels[investigation.status]}
          </p>
        </section>

        <section
          aria-label="Evidence record count"
          className="rounded-xl border border-border bg-surface p-5"
        >
          <p className="text-xs font-medium text-muted">Evidence records</p>

          <p className="mt-4 text-2xl font-semibold tabular-nums">
            {investigation.evidence.length}
          </p>
        </section>

        <section
          aria-label="Investigation tool calls"
          className="rounded-xl border border-border bg-surface p-5"
        >
          <p className="text-xs font-medium text-muted">Tool calls</p>

          <p className="mt-4 text-2xl font-semibold tabular-nums">
            {investigation.tool_calls_used === null
              ? "Unavailable"
              : `${investigation.tool_calls_used} / 2`}
          </p>
        </section>
      </div>

      <div className="space-y-6">
        {investigation.status === "failed" ? (
          <section
            aria-label="Investigation failure"
            className="rounded-xl border border-danger/20 bg-surface p-6"
          >
            <div className="flex items-start gap-4">
              <AlertTriangle className="h-6 w-6 shrink-0 text-danger" />

              <div>
                <h2 className="text-base font-semibold text-danger">
                  Investigation failed.
                </h2>

                <p className="mt-2 text-sm leading-relaxed text-muted">
                  The investigation was recorded, but the AI agent did not
                  produce a validated report.
                </p>

                <dl className="mt-4 grid gap-4 rounded-lg border border-border bg-background p-4 sm:grid-cols-2">
                  <div>
                    <dt className="text-xs font-medium text-muted">
                      Failure category
                    </dt>

                    <dd className="mt-1 text-sm font-medium text-foreground">
                      {
                        getInvestigationFailureDetails(investigation.error_code)
                          .category
                      }
                    </dd>
                  </div>

                  <div>
                    <dt className="text-xs font-medium text-muted">
                      Execution stage
                    </dt>

                    <dd className="mt-1 text-sm font-medium text-foreground">
                      {getInvestigationStageLabel(investigation.error_stage)}
                    </dd>
                  </div>
                </dl>

                <p className="mt-4 text-sm leading-relaxed text-muted">
                  {
                    getInvestigationFailureDetails(investigation.error_code)
                      .guidance
                  }
                </p>

                <p className="mt-3 text-xs text-muted">
                  No root-cause analysis or remediation recommendation is
                  available.
                </p>
              </div>
            </div>
          </section>
        ) : (
          <>
            <ResultSection title="Investigation summary">
              <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
                {investigation.report.summary}
              </p>
            </ResultSection>

            <ResultSection title="Root-cause hypotheses">
              <p className="mb-5 text-xs leading-relaxed text-muted">
                AI-generated hypotheses are not confirmed root causes. Evaluate
                their supporting evidence before taking operational action.
              </p>

              {investigation.report.hypotheses.length === 0 ? (
                <p className="text-sm text-muted">No hypotheses generated.</p>
              ) : (
                <div className="space-y-4">
                  {investigation.report.hypotheses.map((hypothesis, index) => (
                    <article
                      key={index}
                      className="rounded-lg border border-border bg-background p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <p className="text-xs font-medium text-muted">
                          Hypothesis {index + 1}
                        </p>

                        <span
                          data-confidence={hypothesis.confidence}
                          className="rounded-md border border-border px-2.5 py-1 text-xs font-medium data-[confidence=high]:border-success/20 data-[confidence=high]:bg-success/10 data-[confidence=high]:text-success data-[confidence=medium]:border-warning/20 data-[confidence=medium]:bg-warning/10 data-[confidence=medium]:text-warning data-[confidence=low]:text-muted"
                        >
                          {confidenceLabels[hypothesis.confidence]}
                        </span>
                      </div>

                      <p className="mt-4 whitespace-pre-wrap break-words text-sm leading-relaxed">
                        {hypothesis.statement}
                      </p>

                      <div className="mt-4 flex flex-wrap items-center gap-2">
                        <span className="text-xs text-muted">
                          Supporting evidence:
                        </span>

                        {hypothesis.evidence_ids.map(
                          (identifier, referenceIndex) => (
                            <a
                              key={`${identifier}-${referenceIndex}`}
                              href={`#evidence-${identifier}`}
                              className="rounded-md border border-accent/20 bg-accent/10 px-2.5 py-1 font-mono text-xs text-accent transition-colors hover:bg-accent/20"
                            >
                              {identifier}
                            </a>
                          ),
                        )}
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </ResultSection>

            <ResultSection title="Supporting evidence">
              {investigation.evidence.length === 0 ? (
                <p className="text-sm text-muted">
                  No evidence records available.
                </p>
              ) : (
                <div className="space-y-4">
                  {investigation.evidence.map((evidence) => (
                    <article
                      key={evidence.evidence_id}
                      id={`evidence-${evidence.evidence_id}`}
                      className="scroll-mt-24 rounded-lg border border-border bg-background p-4 target:border-accent"
                    >
                      <div className="flex flex-wrap items-center gap-3">
                        <span className="rounded-md border border-accent/20 bg-accent/10 px-2.5 py-1 font-mono text-xs text-accent">
                          {evidence.evidence_id}
                        </span>

                        <span className="text-sm font-medium">
                          {sourceLabels[evidence.source]}
                        </span>

                        <time
                          dateTime={evidence.observed_at}
                          className="text-xs tabular-nums text-muted sm:ml-auto"
                        >
                          {formatTimestamp(evidence.observed_at)}
                        </time>
                      </div>

                      <p className="mt-4 whitespace-pre-wrap break-words text-sm leading-relaxed">
                        {evidence.summary}
                      </p>
                    </article>
                  ))}
                </div>
              )}
            </ResultSection>

            <ResultSection title="Recommended actions">
              <TextEntries
                entries={investigation.report.recommended_actions}
                emptyMessage="No recommended actions."
              />

              <p className="mt-5 border-t border-border pt-4 text-xs leading-relaxed text-muted">
                These recommendations are informational. They do not authorize
                or execute remediation.
              </p>
            </ResultSection>

            <ResultSection title="Investigation limitations">
              <TextEntries
                entries={investigation.report.limitations}
                emptyMessage="No limitations reported."
              />
            </ResultSection>
          </>
        )}

        <RemediationInitiation token={token} investigation={investigation} />

        <ResultSection title="Investigation metadata">
          <div className="mb-5 flex items-center gap-3">
            <div className="rounded-lg border border-accent/20 bg-accent/10 p-2.5">
              <BrainCircuit className="h-5 w-5 text-accent" />
            </div>

            <p className="text-sm text-muted">
              Persisted AI investigation record
            </p>
          </div>

          <dl className="grid gap-6 sm:grid-cols-2">
            <div>
              <dt className="text-xs text-muted">Model</dt>

              <dd className="mt-2 break-words text-sm font-medium">
                {investigation.model_name}
              </dd>
            </div>

            <div>
              <dt className="text-xs text-muted">Created at</dt>

              <dd className="mt-2 text-sm font-medium tabular-nums">
                <time dateTime={investigation.created_at}>
                  {formatTimestamp(investigation.created_at)}
                </time>
              </dd>
            </div>

            <div>
              <dt className="text-xs text-muted">Affected service</dt>

              <dd className="mt-2 text-sm font-medium">
                {investigation.incident_context.service_name}
              </dd>
            </div>

            <div>
              <dt className="text-xs text-muted">Investigation identifier</dt>

              <dd className="mt-2 break-all font-mono text-xs">
                {investigation.id}
              </dd>
            </div>
          </dl>
        </ResultSection>
      </div>
    </>
  );
}
