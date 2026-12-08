import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  BrainCircuit,
  Clock,
  Inbox,
  LoaderCircle,
  RefreshCw,
} from "lucide-react";
import PageHeading from "../../components/ui/PageHeading";
import { ApiError } from "../../lib/api/client";
import { getIncident } from "../../lib/api/endpoints";

type IncidentDetailProps = {
  token: string;
  incidentId: string;
};

function formatLabel(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function formatTimestamp(value: string): string {
  return new Date(value).toISOString().slice(0, 19).replace("T", " ") + " UTC";
}

function ObservationTime({ value }: { value: string | null }) {
  if (value === null) {
    return <span className="text-muted">Not recorded</span>;
  }

  return <time dateTime={value}>{formatTimestamp(value)}</time>;
}

export default function IncidentDetail({
  token,
  incidentId,
}: IncidentDetailProps) {
  const detail = useQuery({
    queryKey: ["incidents", "detail", incidentId],
    queryFn: ({ signal }) => getIncident(token, incidentId, signal),
    meta: {
      requiresOperator: true,
    },
  });

  if (detail.isPending) {
    return (
      <>
        <PageHeading
          title="Incident details"
          description="Retrieve the selected operational incident."
        />

        <section className="flex min-h-80 flex-col items-center justify-center gap-3 rounded-xl border border-border bg-surface">
          <LoaderCircle className="h-8 w-8 animate-spin text-accent" />

          <p className="text-sm text-muted">Loading incident details...</p>
        </section>
      </>
    );
  }

  if (detail.isError) {
    const notFound =
      detail.error instanceof ApiError && detail.error.status === 404;

    return (
      <>
        <PageHeading
          title="Incident details"
          description="Retrieve the selected operational incident."
        />

        <section className="flex min-h-80 flex-col items-center justify-center gap-4 rounded-xl border border-border bg-surface p-6 text-center">
          {notFound ? (
            <>
              <Inbox className="h-9 w-9 text-muted" />

              <p className="text-sm font-medium">Incident not found.</p>

              <p className="text-xs text-muted">
                The requested incident could not be located.
              </p>
            </>
          ) : (
            <>
              <AlertTriangle className="h-9 w-9 text-danger" />

              <p role="alert" className="text-sm text-danger">
                Unable to load incident details.
              </p>

              <button
                type="button"
                onClick={() => void detail.refetch()}
                className="inline-flex items-center gap-2 rounded-lg border border-border bg-background px-4 py-2 text-sm font-medium transition-colors hover:border-accent hover:text-accent"
              >
                <RefreshCw className="h-4 w-4" />
                Retry
              </button>
            </>
          )}
        </section>
      </>
    );
  }

  const incident = detail.data;

  return (
    <>
      <PageHeading
        title={incident.title}
        description="Operational incident details and observation history."
      />

      <div className="mb-6 flex flex-wrap items-center gap-3">
        <span
          data-severity={incident.severity}
          className="inline-flex rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground data-[severity=critical]:border-danger/20 data-[severity=critical]:bg-danger/10 data-[severity=critical]:text-danger data-[severity=high]:border-warning/20 data-[severity=high]:bg-warning/10 data-[severity=high]:text-warning data-[severity=medium]:text-muted data-[severity=low]:text-accent"
        >
          {formatLabel(incident.severity)}
        </span>

        <span
          data-status={incident.status}
          className="inline-flex rounded-md border border-border bg-background px-3 py-1.5 text-xs font-medium text-foreground data-[status=open]:border-danger/20 data-[status=open]:bg-danger/10 data-[status=open]:text-danger data-[status=investigating]:border-accent/20 data-[status=investigating]:bg-accent/10 data-[status=investigating]:text-accent data-[status=resolved]:border-success/20 data-[status=resolved]:bg-success/10 data-[status=resolved]:text-success"
        >
          {formatLabel(incident.status)}
        </span>
      </div>

      <section
        aria-label="Incident overview"
        className="rounded-xl border border-border bg-surface p-6"
      >
        <div className="flex items-center gap-3">
          <div className="rounded-lg border border-border bg-background p-2.5">
            <AlertTriangle className="h-5 w-5 text-warning" />
          </div>

          <h2 className="text-base font-semibold">Incident overview</h2>
        </div>

        <p className="mt-5 whitespace-pre-wrap break-words text-sm leading-relaxed text-foreground">
          {incident.description}
        </p>

        <dl className="mt-6 grid gap-6 border-t border-border pt-6 sm:grid-cols-2">
          <div>
            <dt className="text-xs text-muted">Affected service</dt>

            <dd className="mt-2 text-sm font-medium">
              {incident.service_name}
            </dd>
          </div>

          <div>
            <dt className="text-xs text-muted">Incident type</dt>

            <dd className="mt-2 text-sm font-medium">
              {incident.incident_kind === null
                ? "Not classified"
                : formatLabel(incident.incident_kind.replaceAll("_", " "))}
            </dd>
          </div>

          <div className="sm:col-span-2">
            <dt className="text-xs text-muted">Incident identifier</dt>

            <dd className="mt-2 break-all font-mono text-xs text-foreground">
              {incident.id}
            </dd>
          </div>
        </dl>
      </section>

      <section
        aria-label="Observation timeline"
        className="mt-6 rounded-xl border border-border bg-surface p-6"
      >
        <div className="flex items-center gap-3">
          <div className="rounded-lg border border-border bg-background p-2.5">
            <Clock className="h-5 w-5 text-accent" />
          </div>

          <div>
            <h2 className="text-base font-semibold">Observation timeline</h2>

            <p className="mt-1 text-xs text-muted">
              Recorded timestamps in UTC
            </p>
          </div>
        </div>

        <dl className="mt-6 space-y-6 border-l border-border pl-5">
          <div>
            <dt className="text-xs text-muted">First observed</dt>

            <dd className="mt-2 text-sm font-medium tabular-nums">
              <ObservationTime value={incident.first_observed_at} />
            </dd>
          </div>

          <div>
            <dt className="text-xs text-muted">Incident created</dt>

            <dd className="mt-2 text-sm font-medium tabular-nums">
              <ObservationTime value={incident.created_at} />
            </dd>
          </div>

          <div>
            <dt className="text-xs text-muted">Last observed</dt>

            <dd className="mt-2 text-sm font-medium tabular-nums">
              <ObservationTime value={incident.last_observed_at} />
            </dd>
          </div>
        </dl>
      </section>

      <section
        aria-label="AI investigation"
        className="mt-6 rounded-xl border border-border bg-surface p-6"
      >
        <div className="flex items-center gap-3">
          <div className="rounded-lg border border-accent/20 bg-accent/10 p-2.5">
            <BrainCircuit className="h-5 w-5 text-accent" />
          </div>

          <div>
            <h2 className="text-base font-semibold">AI investigation</h2>

            <p className="mt-1 text-xs text-muted">
              Evidence-grounded analysis of the operational incident
            </p>
          </div>
        </div>

        <div className="mt-5 rounded-lg border border-border bg-background p-4">
          <p className="text-sm text-muted">
            Investigation workflow awaiting integration.
          </p>
        </div>
      </section>
    </>
  );
}
