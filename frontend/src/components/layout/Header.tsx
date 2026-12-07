import { ShieldCheck } from "lucide-react";
import OperatorConnection from "../../features/auth/OperatorConnection";

export default function Header() {
  return (
    <header className="flex min-h-16 flex-wrap items-center justify-between gap-4 border-b border-border bg-surface/60 px-5 py-4 lg:px-8">
      <div className="flex items-center gap-2 text-sm text-muted">
        <ShieldCheck className="h-4 w-4 text-accent" />

        <span>Operator console</span>
      </div>

      <div className="flex flex-wrap items-center gap-4">
        <span className="rounded-md border border-border bg-background px-3 py-1.5 text-xs text-muted">
          Local environment
        </span>

        <OperatorConnection />
      </div>
    </header>
  );
}
