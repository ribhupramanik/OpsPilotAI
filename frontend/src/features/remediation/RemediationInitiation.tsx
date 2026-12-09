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
  LoaderCircle,
  ShieldCheck,
} from "lucide-react";
import { Link } from "react-router-dom";
import { ApiError } from "../../lib/api/client";
import { createRemediationAttempt } from "../../lib/api/endpoints";
import type {
  Investigation,
  RemediationCreatedResponse,
} from "../../lib/api/schemas";

type RemediationInitiationProps = {
  token: string;
  investigation: Investigation;
};

const safetyGuarantees = [
  "Validated action catalogue",
  "Deterministic risk classification",
  "Human approval for state-changing actions",
  "No automatic execution",
];

export default function RemediationInitiation({
  token,
  investigation,
}: RemediationInitiationProps) {
  const queryClient = useQueryClient();

  const mutationKey = ["remediation", "create", investigation.id.toLowerCase()];

  const hasSupportingEvidence =
    investigation.status === "completed" && investigation.evidence.length > 0;

  const supportedService =
    investigation.incident_context.service_name === "demo-api";

  const eligible = hasSupportingEvidence && supportedService;

  const [attempt] = useMutationState({
    filters: {
      mutationKey,
      exact: true,
    },
    select: (entry) => entry.state as MutationState<RemediationCreatedResponse>,
  });

  const mutation = useMutation({
    mutationKey,
    mutationFn: () => createRemediationAttempt(token, investigation.id),
    meta: {
      requiresOperator: true,
    },
    retry: false,
    gcTime: Infinity,
  });

  function generatePlan() {
    const existingAttempt = queryClient.getMutationCache().find({
      mutationKey,
      exact: true,
    });

    if (existingAttempt === undefined) {
      mutation.mutate();
    }
  }

  return (
    <section
      aria-label="Remediation planning"
      className="rounded-xl border border-border bg-surface p-6"
    >
      <div className="flex items-center gap-3">
        <div className="rounded-lg border border-accent/20 bg-accent/10 p-2.5">
          <ShieldCheck className="h-5 w-5 text-accent" />
        </div>

        <div>
          <h2 className="text-base font-semibold">Remediation planning</h2>

          <p className="mt-1 text-xs text-muted">
            Policy-controlled operational recommendations
          </p>
        </div>
      </div>

      <div className="mt-5 space-y-4">
        <p className="text-sm leading-relaxed text-muted">
          Generate a remediation proposal using the persisted investigation
          report and its supporting evidence.
        </p>

        <div className="grid gap-3 rounded-lg border border-border bg-background p-4 sm:grid-cols-2">
          {safetyGuarantees.map((guarantee) => (
            <div key={guarantee} className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 shrink-0 text-accent" />

              <span className="text-xs text-muted">{guarantee}</span>
            </div>
          ))}
        </div>

        {!hasSupportingEvidence && (
          <p className="rounded-lg border border-warning/20 bg-warning/10 p-3 text-sm leading-relaxed text-warning">
            Remediation planning requires a completed investigation with
            supporting evidence.
          </p>
        )}

        {!supportedService && (
          <p className="rounded-lg border border-warning/20 bg-warning/10 p-3 text-sm leading-relaxed text-warning">
            Remediation planning is restricted to the demo-api sandbox service.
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
                Remediation planning in progress...
              </p>

              <p className="mt-1 text-xs leading-relaxed text-muted">
                The planner is generating and validating a proposed action
                sequence. Navigating away will not cancel this request.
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

            {attempt.error instanceof ApiError &&
            attempt.error.code === "http_error" &&
            attempt.error.status === 409 ? (
              <div>
                <p className="text-sm font-medium text-danger">
                  Investigation is not eligible for remediation planning.
                </p>

                <p className="mt-1 text-xs leading-relaxed text-muted">
                  Review the investigation outcome and supporting evidence.
                </p>
              </div>
            ) : (
              <div>
                <p className="text-sm font-medium text-danger">
                  Remediation attempt creation could not be confirmed.
                </p>

                <p className="mt-1 text-xs leading-relaxed text-muted">
                  The backend may already have processed this request. Verify
                  the original request before submitting another proposal.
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
                  Remediation attempt recorded.
                </p>

                <p className="mt-1 text-xs leading-relaxed text-muted">
                  Inspect the persisted planning outcome before taking further
                  operational action.
                </p>
              </div>
            </div>

            <Link
              to={`/remediation/${attempt.data.attempt_id}`}
              className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium text-accent transition-colors hover:border-accent hover:text-foreground"
            >
              View remediation attempt
              <ArrowUpRight className="h-4 w-4" />
            </Link>
          </div>
        )}

        <div className="flex justify-end">
          <button
            type="button"
            disabled={!eligible || attempt !== undefined}
            onClick={generatePlan}
            className="inline-flex items-center gap-2 rounded-lg border border-accent/30 bg-accent/10 px-4 py-2.5 text-sm font-medium text-accent transition-colors hover:bg-accent/20 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <ShieldCheck className="h-4 w-4" />
            Generate remediation plan
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-background p-4">
          <div>
            <p className="text-sm font-medium">
              Persisted remediation history
            </p>

            <p className="mt-1 text-xs leading-relaxed text-muted">
              Review previously recorded remediation
              attempts for this investigation.
            </p>
          </div>

          <Link
            to={`/remediation?investigation_id=${investigation.id.toLowerCase()}`}
            className="inline-flex items-center gap-2 text-xs font-medium text-accent transition-colors hover:text-foreground"
          >
            View investigation remediation history
            <ArrowUpRight className="h-4 w-4" />
          </Link>
        </div>

        <p className="border-t border-border pt-4 text-xs leading-relaxed text-muted">
          Generating a proposal does not authorize or execute remediation.
        </p>
      </div>
    </section>
  );
}
