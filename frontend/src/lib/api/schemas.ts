import { z } from "zod";

export const healthSchema = z.object({
  status: z.literal("healthy"),
  service: z.literal("opspilot-api"),
});

export const readinessSchema = z.object({
  status: z.literal("ready"),
  service: z.literal("opspilot-api"),
  database: z.literal("available"),
  redis: z.literal("available").optional(),
});

export const incidentStatusSchema = z.enum([
  "open",
  "investigating",
  "resolved",
]);

const timestampSchema = z.iso.datetime({
  offset: true,
});

export const incidentSchema = z.object({
  id: z.uuid(),
  title: z.string(),
  description: z.string(),
  service_name: z.string(),
  severity: z.string(),
  status: incidentStatusSchema,
  incident_kind: z.string().nullable(),
  first_observed_at: timestampSchema.nullable(),
  last_observed_at: timestampSchema.nullable(),
  created_at: timestampSchema,
});

export const incidentListSchema = z.object({
  items: z.array(incidentSchema),
  limit: z.number().int().min(1).max(100),
  offset: z.number().int().nonnegative(),
});

export const incidentFiltersSchema = z.object({
  status: incidentStatusSchema.optional(),
  limit: z.number().int().min(1).max(100).default(20),
  offset: z.number().int().nonnegative().default(0),
});

export type HealthResponse = z.infer<typeof healthSchema>;

export type ReadinessResponse = z.infer<typeof readinessSchema>;

export type IncidentStatus = z.infer<typeof incidentStatusSchema>;

export type Incident = z.infer<typeof incidentSchema>;

export type IncidentListResponse = z.infer<typeof incidentListSchema>;

export type IncidentFilters = z.input<typeof incidentFiltersSchema>;