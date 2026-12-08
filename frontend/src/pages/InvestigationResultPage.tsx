import { lazy, Suspense } from "react";
import { AlertTriangle, LoaderCircle } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { z } from "zod";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import WorkspacePage from "./WorkspacePage";

const InvestigationResult = lazy(
  () => import("../features/investigations/InvestigationResult"),
);

export default function InvestigationResultPage() {
  const { investigationId } = useParams<"investigationId">();

  const { token } = useOperatorSessionContext();

  if (token === null) {
    return (
      <WorkspacePage
        title="Investigation results"
        description="Review persisted AI investigation results."
      />
    );
  }

  const identifier = z.uuid().safeParse(investigationId);

  return (
    <div className="mx-auto max-w-400">
      {identifier.success ? (
        <Suspense
          fallback={
            <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface">
              <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

              <p className="text-sm text-muted">
                Loading investigation results...
              </p>
            </section>
          }
        >
          <InvestigationResult
            token={token}
            investigationId={identifier.data}
          />
        </Suspense>
      ) : (
        <>
          <PageHeading
            title="Investigation results"
            description="Review persisted AI investigation results."
          />

          <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface p-6 text-center">
            <AlertTriangle className="h-9 w-9 text-danger" />

            <p role="alert" className="text-sm text-danger">
              Invalid investigation identifier.
            </p>

            <p className="text-xs text-muted">
              Select a valid investigation record.
            </p>

            <Link
              to="/incidents"
              className="mt-2 text-sm font-medium text-accent hover:text-foreground"
            >
              Return to incidents
            </Link>
          </section>
        </>
      )}
    </div>
  );
}
