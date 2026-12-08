import { AlertTriangle, ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import { z } from "zod";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import IncidentDetail from "../features/incidents/IncidentDetail";
import WorkspacePage from "./WorkspacePage";

export default function IncidentDetailPage() {
  const { incidentId } = useParams<"incidentId">();

  const { token } = useOperatorSessionContext();

  if (token === null) {
    return (
      <WorkspacePage
        title="Incident details"
        description="Inspect the selected operational incident."
      />
    );
  }

  const identifier = z.uuid().safeParse(incidentId);

  return (
    <div className="mx-auto max-w-400">
      <Link
        to="/incidents"
        className="mb-6 inline-flex items-center gap-2 text-sm font-medium text-accent transition-colors hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to incidents
      </Link>

      {identifier.success ? (
        <IncidentDetail token={token} incidentId={identifier.data} />
      ) : (
        <>
          <PageHeading
            title="Incident details"
            description="Inspect the selected operational incident."
          />

          <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface p-6 text-center">
            <AlertTriangle className="h-9 w-9 text-danger" />

            <p role="alert" className="text-sm text-danger">
              Invalid incident identifier.
            </p>

            <p className="text-xs text-muted">
              Select a valid incident from the Incident Explorer.
            </p>
          </section>
        </>
      )}
    </div>
  );
}
