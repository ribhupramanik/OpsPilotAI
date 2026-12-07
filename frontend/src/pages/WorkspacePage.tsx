import { Layers } from "lucide-react";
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
    </div>
  );
}
