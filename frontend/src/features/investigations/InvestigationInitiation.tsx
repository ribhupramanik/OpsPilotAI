import {
  useMutation,
  useMutationState,
  useQueryClient,
  type MutationState,
} from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle,
  History,
  LoaderCircle,
  Play,
} from "lucide-react";
import { Link } from "react-router-dom";
import {
  investigationCreationKey,
  isInvestigationEligibilityRejection,
} from "./investigationSubmission";
import { createInvestigation } from "../../lib/api/endpoints";
import {
  investigationContextSchema,
  type Incident,
  type InvestigationCreatedResponse,
} from "../../lib/api/schemas";

type InvestigationInitiationProps = {
  token: string;
  incident: Incident;
};

export default function InvestigationInitiation({
  token,
  incident,
}: InvestigationInitiationProps) {
  const queryClient = useQueryClient();

  const mutationKey = investigationCreationKey(incident.id);

  const eligible = investigationContextSchema.safeParse({
    incident_id: incident.id,
    service_name: incident.service_name,
    incident_kind: incident.incident_kind,
    severity: incident.severity,
    title: incident.title,
    first_observed_at: incident.first_observed_at,
    last_observed_at: incident.last_observed_at,
  }).success;

  const attempts = useMutationState({
    filters: {
      mutationKey,
      exact: true,
    },
    select: (entry) =>
      entry.state as MutationState<InvestigationCreatedResponse>,
  });

  const attempt = attempts.at(-1);

  const canStart =
    eligible && (attempt === undefined || attempt.status === "success");

  const mutation = useMutation({
    mutationKey,
    mutationFn: () => createInvestigation(token, incident.id),
    meta: {
      requiresOperator: true,
    },
    retry: false,
    gcTime: Infinity,
  });

  function startInvestigation() {
    const existingAttempt = queryClient
      .getMutationCache()
      .findAll({
        mutationKey,
        exact: true,
      })
      .at(-1);

    if (
      eligible &&
      (existingAttempt === undefined ||
        existingAttempt.state.status === "success")
    ) {
      mutation.mutate();
    }
  }

  return (
    <div className="mt-5 space-y-4 rounded-lg border border-border bg-background p-4">
      <p className="text-sm leading-relaxed text-muted">
        Analyse operational metrics and application logs to identify potential
        root causes, supporting evidence and recommended actions.
      </p>

      {!eligible && (
        <p className="rounded-lg border border-warning/20 bg-warning/10 p-3 text-sm text-warning">
          Required incident observation metadata is unavailable.
        </p>
      )}

      {attempt?.status === "pending" && (
        <div
          role="status"
          className="flex items-start gap-3 rounded-lg border border-accent/20 bg-accent/5 p-4"
        >
          <LoaderCircle className="mt-0.5 h-5 w-5 shrink-0 animate-spin text-accent" />

          <div>
            <p className="text-sm font-medium text-accent">
              Investigation in progress...
            </p>

            <p className="mt-1 text-xs leading-relaxed text-muted">
              The agent is collecting and analysing operational evidence.
              Navigating away will not cancel this request.
            </p>
          </div>
        </div>
      )}

      {attempt?.status === "error" && (
        <div
          role="alert"
          className="flex items-start gap-3 rounded-lg border border-danger/20 bg-danger/5 p-4"
        >
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-danger" />

          {isInvestigationEligibilityRejection(attempt.error) ? (
            <div>
              <p className="text-sm font-medium text-danger">
                Incident is not eligible for investigation.
              </p>

              <p className="mt-1 text-xs leading-relaxed text-muted">
                Review the incident metadata before attempting another
                investigation.
              </p>
            </div>
          ) : (
            <div>
              <p className="text-sm font-medium text-danger">
                Investigation creation could not be confirmed.
              </p>

              <p className="mt-1 text-xs leading-relaxed text-muted">
                The backend may already have processed this request. Verify
                existing investigation records before submitting another
                request.
              </p>
            </div>
          )}
        </div>
      )}

      {attempt?.data !== undefined && (
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-success/20 bg-success/5 p-4">
          <div className="flex items-start gap-3">
            <CheckCircle className="mt-0.5 h-5 w-5 shrink-0 text-success" />

            <div>
              <p className="text-sm font-medium text-success">
                Investigation recorded.
              </p>

              <p className="mt-1 text-xs leading-relaxed text-muted">
                Retrieve the persisted investigation to inspect its outcome and
                supporting evidence.
              </p>
            </div>
          </div>

          <Link
            to={`/investigations/${attempt.data.investigation_id}`}
            className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium text-accent transition-colors hover:border-accent hover:text-foreground"
          >
            View investigation
            <ArrowUpRight className="h-4 w-4" />
          </Link>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-3">
          <p className="text-xs text-muted">
            LangGraph · Prometheus · Loki · Groq
          </p>

          <Link
            to={`/investigations?incident_id=${incident.id}`}
            className="inline-flex items-center gap-2 text-xs font-medium text-accent transition-colors hover:text-foreground"
          >
            <History className="h-4 w-4" />
            View incident investigation history
          </Link>
        </div>

        <button
          type="button"
          disabled={!canStart}
          onClick={startInvestigation}
          className="inline-flex items-center gap-2 rounded-lg border border-accent/30 bg-accent/10 px-4 py-2.5 text-sm font-medium text-accent transition-colors hover:bg-accent/20 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Play className="h-4 w-4" />
          {attempt?.status === "success"
            ? "Run new investigation"
            : "Start investigation"}
        </button>
      </div>
    </div>
  );
}
