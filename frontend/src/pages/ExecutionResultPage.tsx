import { lazy, Suspense } from "react";
import { AlertTriangle, LoaderCircle } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { z } from "zod";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import WorkspacePage from "./WorkspacePage";

const ExecutionResult = lazy(
  () => import("../features/remediation/ExecutionResult"),
);

export default function ExecutionResultPage() {
  const { executionId } = useParams<"executionId">();

  const { token } = useOperatorSessionContext();

  if (token === null) {
    return (
      <WorkspacePage
        title="Remediation execution"
        description="Review persisted execution outcomes and independent recovery evidence."
      />
    );
  }

  const identifier = z.uuid().safeParse(executionId);

  return (
    <div className="mx-auto max-w-400">
      {identifier.success ? (
        <Suspense
          fallback={
            <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface">
              <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

              <p role="status" className="text-sm text-muted">
                Loading execution workspace...
              </p>
            </section>
          }
        >
          <ExecutionResult token={token} executionId={identifier.data} />
        </Suspense>
      ) : (
        <>
          <PageHeading
            title="Remediation execution"
            description="Review persisted execution outcomes and independent recovery evidence."
          />

          <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface p-6 text-center">
            <AlertTriangle className="h-9 w-9 text-danger" />

            <p role="alert" className="text-sm text-danger">
              Invalid execution identifier.
            </p>

            <p className="text-xs text-muted">
              Select a valid execution record.
            </p>

            <Link
              to="/remediation"
              className="mt-2 text-sm font-medium text-accent hover:text-foreground"
            >
              Return to remediation
            </Link>
          </section>
        </>
      )}
    </div>
  );
}
