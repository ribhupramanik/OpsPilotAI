import type { LucideIcon } from "lucide-react";
import { cn } from "../../lib/utils";

type MetricCardProps = {
  title: string;
  icon: LucideIcon;
  value?: string;
  description?: string;
  valueClassName?: string;
};

export default function MetricCard({
  title,
  icon: Icon,
  value = "—",
  description = "Awaiting data",
  valueClassName = "",
}: MetricCardProps) {
  return (
    <section
      aria-label={title}
      className="rounded-xl border border-border bg-surface p-5"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-muted">
          {title}
        </h2>

        <div className="rounded-lg border border-border bg-background p-2">
          <Icon className="h-4 w-4 text-muted" />
        </div>
      </div>

      <p
        className={cn(
          "mt-5 text-3xl font-semibold tracking-tight",
          valueClassName,
        )}
      >
        {value}
      </p>

      <p className="mt-2 text-xs text-muted">
        {description}
      </p>
    </section>
  );
}