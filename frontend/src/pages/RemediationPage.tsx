import { lazy, Suspense } from "react";
import { useMutationState } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, LoaderCircle, X } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { z } from "zod";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import {
  remediationCreationKey,
  isRemediationEligibilityRejection,
} from "../features/remediation/remediationSubmission";
import WorkspacePage from "./WorkspacePage";

const RemediationExplorer = lazy(
  () => import("../features/remediation/RemediationExplorer"),
);

const description =
  "Explore persisted remediation proposals, risk classifications and approval requirements.";

function UnconfirmedRemediationSubmission({
  investigationId,
}: {
  investigationId: string;
}) {
  const [attempt] = useMutationState({
    filters: {
      mutationKey: remediationCreationKey(investigationId),
      exact: true,
    },
    select: (entry) => entry.state,
  });

  if (
    attempt?.status !== "error" ||
    isRemediationEligibilityRejection(attempt.error)
  ) {
    return null;
  }

  return (
    <section
      aria-label="Unconfirmed remediation submission"
      className="mb-6 rounded-xl border border-warning/30 bg-warning/5 p-5"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-warning" />

        <div className="space-y-3">
          <h2 className="text-sm font-semibold text-warning">
            The outcome of the previous remediation request is uncertain.
          </h2>

          <p className="text-sm leading-relaxed text-muted">
            History does not establish whether that request completed.
          </p>

          <p className="text-xs leading-relaxed text-warning">
            Do not submit another remediation proposal until the original
            request has been verified.
          </p>
        </div>
      </div>
    </section>
  );
}

export default function RemediationPage() {
  const { token } = useOperatorSessionContext();

  const [searchParams] = useSearchParams();

  const identifiers = searchParams.getAll("investigation_id");

  const identifier = z.uuid().optional().safeParse(identifiers[0]);

  if (token === null) {
    return <WorkspacePage title="Remediation" description={description} />;
  }

  if (identifiers.length > 1 || !identifier.success) {
    return (
      <div className="mx-auto max-w-400">
        <PageHeading title="Remediation" description={description} />

        <section className="flex min-h-72 flex-col items-center justify-center gap-4 rounded-xl border border-border bg-surface p-6 text-center">
          <AlertTriangle className="h-9 w-9 text-danger" />

          <p role="alert" className="text-sm font-medium text-danger">
            Invalid investigation history filter.
          </p>

          <p className="max-w-sm text-xs leading-relaxed text-muted">
            Select a valid investigation identifier or clear the filter to
            retrieve global remediation history.
          </p>

          <Link
            to="/remediation"
            className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium text-accent transition-colors hover:border-accent hover:text-foreground"
          >
            <X className="h-4 w-4" />
            Clear investigation filter
          </Link>
        </section>
      </div>
    );
  }

  const investigationId = identifier.data?.toLowerCase();

  return (
    <div className="mx-auto max-w-400">
      <PageHeading title="Remediation" description={description} />

      <div className="mb-6 rounded-xl border border-border bg-surface p-4">
        <p className="text-xs leading-relaxed text-muted">
          Planning outcomes and approval requirements do not establish
          authorization or current execution eligibility.
        </p>
      </div>

      {investigationId !== undefined && (
        <>
          <section
            aria-label="Investigation-specific history"
            className="mb-6 rounded-xl border border-accent/20 bg-surface p-5"
          >
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <h2 className="text-sm font-semibold text-accent">
                  Investigation-specific history
                </h2>

                <p className="mt-2 text-xs leading-relaxed text-muted">
                  Showing remediation attempts associated with the selected
                  investigation.
                </p>

                <p className="mt-3 break-all font-mono text-xs text-foreground">
                  {investigationId}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <Link
                  to={`/investigations/${investigationId}`}
                  className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium text-accent transition-colors hover:border-accent hover:text-foreground"
                >
                  <ArrowLeft className="h-4 w-4" />
                  Back to investigation
                </Link>

                <Link
                  to="/remediation"
                  className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium text-muted transition-colors hover:border-accent hover:text-foreground"
                >
                  <X className="h-4 w-4" />
                  Clear investigation filter
                </Link>
              </div>
            </div>
          </section>

          <UnconfirmedRemediationSubmission investigationId={investigationId} />
        </>
      )}

      <Suspense
        fallback={
          <section
            role="status"
            className="flex min-h-72 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface"
          >
            <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

            <p className="text-sm text-muted">Loading remediation history...</p>
          </section>
        }
      >
        <RemediationExplorer
          key={investigationId ?? "all"}
          token={token}
          investigationId={investigationId}
        />
      </Suspense>
    </div>
  );
}
