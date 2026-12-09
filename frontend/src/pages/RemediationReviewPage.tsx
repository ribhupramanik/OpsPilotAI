import { lazy, Suspense } from "react";
import { AlertTriangle, LoaderCircle } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { z } from "zod";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import WorkspacePage from "./WorkspacePage";

const RemediationReview = lazy(
  () => import("../features/remediation/RemediationReview"),
);

export default function RemediationReviewPage() {
  const { attemptId } = useParams<"attemptId">();

  const { token } = useOperatorSessionContext();

  if (token === null) {
    return (
      <WorkspacePage
        title="Remediation review"
        description="Review the fingerprint-bound remediation proposal."
      />
    );
  }

  const identifier = z.uuid().safeParse(attemptId);

  return (
    <div className="mx-auto max-w-400">
      {identifier.success ? (
        <Suspense
          fallback={
            <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface">
              <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

              <p className="text-sm text-muted">
                Loading remediation review...
              </p>
            </section>
          }
        >
          <RemediationReview token={token} attemptId={identifier.data} />
        </Suspense>
      ) : (
        <>
          <PageHeading
            title="Remediation review"
            description="Review the fingerprint-bound remediation proposal."
          />

          <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface p-6 text-center">
            <AlertTriangle className="h-9 w-9 text-danger" />

            <p role="alert" className="text-sm text-danger">
              Invalid remediation attempt identifier.
            </p>

            <p className="text-xs text-muted">
              Select a valid remediation record.
            </p>

            <Link
              to="/investigations"
              className="mt-2 text-sm font-medium text-accent hover:text-foreground"
            >
              Return to investigations
            </Link>
          </section>
        </>
      )}
    </div>
  );
}
