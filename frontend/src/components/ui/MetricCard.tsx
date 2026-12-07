import type { LucideIcon } from "lucide-react";

type MetricCardProps = {
  title: string;
  icon: LucideIcon;
};

export default function MetricCard({ title, icon: Icon }: MetricCardProps) {
  return (
    <section className="rounded-xl border border-border bg-surface p-5">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-muted">{title}</h2>

        <div className="rounded-lg border border-border bg-background p-2">
          <Icon className="h-4 w-4 text-muted" />
        </div>
      </div>

      <p className="mt-5 text-3xl font-semibold tracking-tight">—</p>

      <p className="mt-2 text-xs text-muted">Awaiting data</p>
    </section>
  );
}
