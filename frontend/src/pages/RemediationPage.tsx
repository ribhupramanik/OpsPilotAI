import { lazy, Suspense } from "react";
import { LoaderCircle } from "lucide-react";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import WorkspacePage from "./WorkspacePage";

const RemediationExplorer = lazy(
  () => import("../features/remediation/RemediationExplorer"),
);

const description =
  "Explore persisted remediation proposals, risk classifications and approval requirements.";

export default function RemediationPage() {
  const { token } = useOperatorSessionContext();

  if (token === null) {
    return <WorkspacePage title="Remediation" description={description} />;
  }

  return (
    <div className="mx-auto max-w-400">
      <PageHeading title="Remediation" description={description} />

      <div className="mb-6 rounded-xl border border-border bg-surface p-4">
        <p className="text-xs leading-relaxed text-muted">
          Planning outcomes and approval requirements do not establish
          authorization or current execution eligibility.
        </p>
      </div>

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
        <RemediationExplorer token={token} />
      </Suspense>
    </div>
  );
}
