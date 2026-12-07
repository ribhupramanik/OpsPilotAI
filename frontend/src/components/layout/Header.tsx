import { ShieldCheck } from "lucide-react";
import OperatorConnection from "../../features/auth/OperatorConnection";

export default function Header() {
  return (
    <header className="flex min-h-16 flex-wrap items-start justify-between gap-x-6 gap-y-3 border-b border-border bg-surface/60 px-5 py-3 lg:px-8">
      <div className="flex min-h-9 flex-wrap items-center gap-3">
        <div className="flex items-center gap-2 text-sm text-muted">
          <ShieldCheck className="h-4 w-4 text-accent" />

          <span className="whitespace-nowrap">
            Operator console
          </span>
        </div>

        <span className="hidden h-5 w-px bg-border sm:block" />

        <span className="inline-flex h-8 items-center gap-2 whitespace-nowrap rounded-md border border-border bg-background px-3 text-xs font-medium text-muted">
          <span className="h-1.5 w-1.5 rounded-full bg-accent" />

          Local environment
        </span>
      </div>

      <OperatorConnection />
    </header>
  );
}