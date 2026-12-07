import { ShieldCheck, UserCircle } from "lucide-react";

export default function Header() {
  return (
    <header className="flex min-h-16 flex-wrap items-center justify-between gap-3 border-b border-border bg-surface/60 px-5 py-3 lg:px-8">
      <div className="flex items-center gap-2 text-sm text-muted">
        <ShieldCheck className="h-4 w-4 text-accent" />

        <span>Operator console</span>
      </div>

      <div className="flex items-center gap-4">
        <span className="rounded-md border border-border bg-background px-3 py-1.5 text-xs text-muted">
          Local environment
        </span>

        <div className="flex items-center gap-2">
          <UserCircle className="h-7 w-7 text-muted" />

          <span className="hidden text-sm text-muted sm:inline">
            Not connected
          </span>
        </div>
      </div>
    </header>
  );
}
