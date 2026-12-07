import { Layers, ShieldCheck } from "lucide-react";
import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";

type WorkspacePageProps = {
  title: string;
  description: string;
};

export default function WorkspacePage({
  title,
  description,
}: WorkspacePageProps) {
  const { status } = useOperatorSessionContext();

  return (
    <div className="mx-auto max-w-400">
      <PageHeading title={title} description={description} />

      {status !== "connected" ? (
        <section className="flex min-h-80 flex-col items-center justify-center rounded-xl border border-border bg-surface p-8 text-center">
          <div className="mb-4 rounded-xl border border-accent/20 bg-accent/10 p-4">
            <ShieldCheck className="h-8 w-8 text-accent" />
          </div>

          <h2 className="text-base font-medium">
            Operator authentication required
          </h2>

          <p className="mt-2 max-w-sm text-sm leading-relaxed text-muted">
            Connect an operator session to access this workspace.
          </p>

          <p className="mt-4 text-xs text-muted">
            Use the connection controls in the application header.
          </p>
        </section>
      ) : (
        <section className="flex min-h-80 flex-col items-center justify-center rounded-xl border border-border bg-surface p-8 text-center">
          <div className="mb-4 rounded-xl border border-border bg-background p-4">
            <Layers className="h-8 w-8 text-muted" />
          </div>

          <h2 className="text-base font-medium">
            Workspace awaiting integration
          </h2>

          <p className="mt-2 max-w-sm text-sm leading-relaxed text-muted">
            Operational data will appear here once the corresponding backend
            integration is connected.
          </p>
        </section>
      )}
    </div>
  );
}
