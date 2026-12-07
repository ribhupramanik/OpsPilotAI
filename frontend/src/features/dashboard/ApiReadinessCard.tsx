import { useQuery } from "@tanstack/react-query";
import { Activity } from "lucide-react";
import MetricCard from "../../components/ui/MetricCard";
import { getReadiness } from "../../lib/api/endpoints";

export default function ApiReadinessCard() {
  const readiness = useQuery({
    queryKey: ["dashboard", "readiness"],
    queryFn: ({ signal }) => getReadiness(signal),
    refetchInterval: 15000,
  });

  if (readiness.isPending) {
    return (
      <MetricCard
        title="API readiness"
        icon={Activity}
        value="—"
        description="Checking API readiness..."
      />
    );
  }

  if (readiness.isError) {
    return (
      <MetricCard
        title="API readiness"
        icon={Activity}
        value="Unavailable"
        description="API readiness check failed"
        valueClassName="text-xl text-danger"
      />
    );
  }

  return (
    <MetricCard
      title="API readiness"
      icon={Activity}
      value="Ready"
      description="Database available"
      valueClassName="text-success"
    />
  );
}
