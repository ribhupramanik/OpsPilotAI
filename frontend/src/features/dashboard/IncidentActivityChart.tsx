import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { IncidentActivityPoint } from "../../lib/api/schemas";

type IncidentActivityChartProps = {
  points: IncidentActivityPoint[];
};

export default function IncidentActivityChart({
  points,
}: IncidentActivityChartProps) {
  return (
    <div
      role="group"
      aria-label="Incident activity line chart"
      className="h-64 min-w-0"
    >
      <ResponsiveContainer width="100%" height="100%">
        <LineChart
          data={points}
          margin={{
            top: 15,
            right: 15,
            bottom: 5,
            left: 0,
          }}
        >
          <CartesianGrid
            stroke="var(--color-border)"
            strokeDasharray="4 4"
            vertical={false}
          />

          <XAxis
            dataKey="date"
            stroke="var(--color-muted)"
            tickLine={false}
            axisLine={false}
            fontSize={11}
            minTickGap={16}
          />

          <YAxis
            allowDecimals={false}
            domain={[
              0,
              Math.max(
                1,
                ...points.map((point) => point.count),
              ),
            ]}
            stroke="var(--color-muted)"
            axisLine={false}
            tickLine={false}
            fontSize={11}
            width={35}
          />

          <Tooltip
            contentStyle={{
              backgroundColor: "var(--color-background)",
              border: "1px solid var(--color-border)",
              borderRadius: "8px",
              fontSize: "12px",
            }}
            labelStyle={{
              color: "var(--color-muted)",
            }}
          />

          <Line
            type="linear"
            dataKey="count"
            name="Incidents"
            stroke="var(--color-accent)"
            strokeWidth={2.5}
            dot={{
              r: 4,
              strokeWidth: 2,
              fill: "var(--color-surface)",
            }}
            activeDot={{
              r: 6,
            }}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}