import { ShieldCheck } from "lucide-react";
import PageHeading from "../components/ui/PageHeading";

type WorkspacePageProps = {
  title: string;
  description: string;
};

export default function WorkspacePage({
  title,
  description,
}: WorkspacePageProps) {
  return (
    <div className="mx-auto max-w-400">
      <PageHeading title={title} description={description} />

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
    </div>
  );
}
