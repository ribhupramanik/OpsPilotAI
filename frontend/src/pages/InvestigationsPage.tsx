import { useMutationState } from "@tanstack/react-query";
import { AlertTriangle, Filter } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { z } from "zod";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import InvestigationExplorer from "../features/investigations/InvestigationExplorer";
import {
  investigationCreationKey,
  isInvestigationEligibilityRejection,
} from "../features/investigations/investigationSubmission";
import WorkspacePage from "./WorkspacePage";

function UnconfirmedInvestigationSubmission({
  incidentId,
}: {
  incidentId: string;
}) {
  const attempts = useMutationState({
    filters: {
      mutationKey: investigationCreationKey(incidentId),
      exact: true,
    },
    select: (entry) => entry.state,
  });

  const attempt = attempts.at(-1);

  if (
    attempt?.status !== "error" ||
    isInvestigationEligibilityRejection(attempt.error)
  ) {
    return null;
  }

  return (
    <section
      aria-label="Unconfirmed investigation submission"
      className="mb-6 rounded-xl border border-warning/30 bg-warning/5 p-5"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-warning" />

        <div className="space-y-3">
          <h2 className="text-sm font-semibold text-warning">
            Unconfirmed investigation submission
          </h2>

          <p className="text-sm leading-relaxed text-foreground">
            The outcome of the previous investigation request
            is uncertain.
          </p>

          <p className="text-sm leading-relaxed text-muted">
            History does not establish whether that request
            completed.
          </p>

          <p className="text-sm leading-relaxed text-muted">
            Do not submit another investigation until the
            original request has been verified.
          </p>
        </div>
      </div>
    </section>
  );
}

export default function InvestigationsPage() {
  const { token } = useOperatorSessionContext();
  const [searchParams] = useSearchParams();

  const description =
    "Review AI-generated hypotheses, operational evidence and investigation limitations.";

  if (token === null) {
    return (
      <WorkspacePage
        title="Investigations"
        description={description}
      />
    );
  }

  const incidentIdentifiers =
    searchParams.getAll("incident_id");

  const identifier = z
    .uuid()
    .optional()
    .safeParse(incidentIdentifiers[0]);

  if (
    incidentIdentifiers.length > 1 ||
    !identifier.success
  ) {
    return (
      <div className="mx-auto max-w-400">
        <PageHeading
          title="Investigations"
          description={description}
        />

        <section className="flex min-h-72 flex-col items-center justify-center gap-4 rounded-xl border border-border bg-surface p-6 text-center">
          <AlertTriangle className="h-8 w-8 text-danger" />

          <p
            role="alert"
            className="text-sm font-medium text-danger"
          >
            Invalid incident history filter.
          </p>

          <p className="text-xs text-muted">
            A valid incident identifier is required.
          </p>

          <Link
            to="/investigations"
            className="text-sm font-medium text-accent transition-colors hover:text-foreground"
          >
            Clear incident filter
          </Link>
        </section>
      </div>
    );
  }

  const incidentId =
    identifier.data?.toLowerCase();

  return (
    <div className="mx-auto max-w-400">
      <PageHeading
        title="Investigations"
        description={description}
      />

      {incidentId !== undefined && (
        <section className="mb-6 rounded-xl border border-accent/20 bg-surface p-5">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="flex items-start gap-3">
              <Filter className="mt-0.5 h-5 w-5 shrink-0 text-accent" />

              <div>
                <h2 className="text-sm font-semibold">
                  Incident-specific history
                </h2>

                <p className="mt-2 text-xs leading-relaxed text-muted">
                  Showing investigations associated
                  with the selected incident.
                </p>

                <p className="mt-2 break-all font-mono text-xs text-muted">
                  {incidentId}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-4">
              <Link
                to={`/incidents/${incidentId}`}
                className="text-xs font-medium text-accent transition-colors hover:text-foreground"
              >
                Back to incident
              </Link>

              <Link
                to="/investigations"
                className="text-xs font-medium text-accent transition-colors hover:text-foreground"
              >
                Clear incident filter
              </Link>
            </div>
          </div>
        </section>
      )}

      {incidentId !== undefined && (
        <UnconfirmedInvestigationSubmission
          incidentId={incidentId}
        />
      )}

      <InvestigationExplorer
        key={incidentId ?? "all"}
        token={token}
        incidentId={incidentId}
      />
    </div>
  );
}
