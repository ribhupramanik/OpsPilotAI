import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { getInvestigation } from "../../lib/api/endpoints";
import type {
  Investigation,
  RemediationAttempt,
} from "../../lib/api/schemas";

type PlannedRemediation = Extract<
  RemediationAttempt,
  { status: "planned" }
>;

type EvidenceVerificationProps = {
  token: string;
  attempt: PlannedRemediation;
};

type VerificationResult =
  | {
      status: "verified";
      evidenceCount: number;
    }
  | {
      status: "incompatible";
    }
  | {
      status: "missing_evidence";
      missingReferences: string[];
    };

function verifyEvidenceReferences(
  attempt: PlannedRemediation,
  investigation: Investigation,
): VerificationResult {
  if (
    investigation.id.toLowerCase() !==
      attempt.investigation_id.toLowerCase() ||
    investigation.status !== "completed" ||
    attempt.plan.actions.some(
      (action) =>
        action.target_service !==
        investigation.incident_context.service_name,
    )
  ) {
    return {
      status: "incompatible",
    };
  }

  const availableReferences = new Set(
    investigation.evidence.map(
      (evidence) => evidence.evidence_id,
    ),
  );

  const requiredReferences = new Set(
    attempt.plan.actions.flatMap(
      (action) => action.evidence_ids,
    ),
  );

  const missingReferences = [
    ...requiredReferences,
  ].filter(
    (identifier) =>
      !availableReferences.has(identifier),
  );

  if (missingReferences.length > 0) {
    return {
      status: "missing_evidence",
      missingReferences,
    };
  }

  return {
    status: "verified",
    evidenceCount: requiredReferences.size,
  };
}

export default function RemediationEvidenceVerification({
  token,
  attempt,
}: EvidenceVerificationProps) {
  const origin = useQuery({
    queryKey: [
      "remediation",
      "evidence",
      attempt.id.toLowerCase(),
      attempt.investigation_id.toLowerCase(),
    ],
    queryFn: ({ signal }) =>
      getInvestigation(
        token,
        attempt.investigation_id,
        signal,
      ),
    meta: {
      requiresOperator: true,
    },
    staleTime: 0,
    retry: false,
    refetchOnMount: "always",
  });

  return (
    <section
      aria-label="Evidence reference verification"
      className="rounded-xl border border-border bg-surface p-6"
    >
      <h2 className="text-base font-semibold">
        Evidence reference verification
      </h2>

      <p className="mt-2 text-xs leading-relaxed text-muted">
        Compare the proposed action references against
        the persisted originating investigation.
      </p>

      <div className="mt-5">
        {origin.isPending || origin.isFetching ? (
          <div
            role="status"
            className="flex items-start gap-3 rounded-lg border border-accent/20 bg-accent/5 p-4"
          >
            <LoaderCircle className="h-5 w-5 shrink-0 animate-spin text-accent" />

            <div>
              <p className="text-sm font-medium text-accent">
                Verifying remediation evidence...
              </p>

              <p className="mt-2 text-xs leading-relaxed text-muted">
                Retrieving the originating investigation
                and checking supporting evidence
                references.
              </p>
            </div>
          </div>
        ) : origin.isError ? (
          <div className="rounded-lg border border-warning/20 bg-warning/5 p-4">
            <div className="flex items-start gap-3">
              <AlertTriangle className="h-5 w-5 shrink-0 text-warning" />

              <div>
                <p className="text-sm font-medium text-warning">
                  Unable to verify remediation evidence.
                </p>

                <p className="mt-2 text-xs leading-relaxed text-muted">
                  The originating investigation could
                  not be retrieved. Evidence references
                  remain unverified.
                </p>

                <button
                  type="button"
                  onClick={() => void origin.refetch()}
                  className="mt-4 inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium text-accent transition-colors hover:border-accent hover:text-foreground"
                >
                  <RefreshCw className="h-4 w-4" />
                  Retry evidence verification
                </button>
              </div>
            </div>
          </div>
        ) : (
          <VerificationOutcome
            attempt={attempt}
            investigation={origin.data}
          />
        )}
      </div>

      <p className="mt-5 border-t border-border pt-4 text-xs leading-relaxed text-muted">
        Evidence verification does not establish
        authorization or current execution eligibility.
      </p>
    </section>
  );
}

function VerificationOutcome({
  attempt,
  investigation,
}: {
  attempt: PlannedRemediation;
  investigation: Investigation;
}) {
  const verification = verifyEvidenceReferences(
    attempt,
    investigation,
  );

  if (verification.status === "verified") {
    return (
      <div className="flex items-start gap-3 rounded-lg border border-success/20 bg-success/5 p-4">
        <ShieldCheck className="h-6 w-6 shrink-0 text-success" />

        <div>
          <p className="text-sm font-medium text-success">
            Evidence references verified.
          </p>

          <p className="mt-2 text-xs leading-relaxed text-muted">
            {verification.evidenceCount} unique evidence references
            verified across {attempt.plan.actions.length} proposed actions.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-start gap-3 rounded-lg border border-danger/20 bg-danger/5 p-4">
      <AlertTriangle className="h-6 w-6 shrink-0 text-danger" />

      <div>
        <p className="text-sm font-medium text-danger">
          Evidence verification failed.
        </p>

        <p className="mt-2 text-xs leading-relaxed text-muted">
          The remediation proposal could not be validated
          against its originating investigation.
        </p>

        {verification.status === "missing_evidence" && (
          <div className="mt-4">
            <p className="text-xs font-medium text-muted">
              Missing evidence references:
            </p>

            <div className="mt-2 flex flex-wrap gap-2">
              {verification.missingReferences.map(
                (identifier) => (
                  <span
                    key={identifier}
                    className="rounded-md border border-danger/20 bg-danger/10 px-2.5 py-1 font-mono text-xs text-danger"
                  >
                    {identifier}
                  </span>
                ),
              )}
            </div>
          </div>
        )}

        <p className="mt-4 text-xs leading-relaxed text-warning">
          Do not authorize this proposal while its
          evidence references remain unverified.
        </p>
      </div>
    </div>
  );
}
