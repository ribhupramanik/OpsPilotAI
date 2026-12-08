import { z } from "zod";
import { ApiError, apiRequest } from "./client";
import {
  healthSchema,
  readinessSchema,
  incidentSchema,
  incidentListSchema,
  incidentFiltersSchema,
  dashboardSummarySchema,
  investigationCreatedSchema,
  investigationSchema,
  type HealthResponse,
  type ReadinessResponse,
  type Incident,
  type IncidentFilters,
  type IncidentListResponse,
  type DashboardSummaryResponse,
  type Investigation,
  type InvestigationCreatedResponse,
} from "./schemas";

export async function getHealth(
  signal?: AbortSignal,
): Promise<HealthResponse> {
  return apiRequest("/health", healthSchema, {
    signal,
  });
}

export async function getReadiness(
  signal?: AbortSignal,
): Promise<ReadinessResponse> {
  return apiRequest("/ready", readinessSchema, {
    signal,
  });
}

export async function listIncidents(
  token: string,
  filters: IncidentFilters = {},
  signal?: AbortSignal,
): Promise<IncidentListResponse> {
  const result = incidentFiltersSchema.safeParse(filters);

  if (!result.success) {
    throw new ApiError("invalid_request");
  }

  const { status, limit, offset } = result.data;

  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });

  if (status !== undefined) {
    params.set("status", status);
  }

  return apiRequest(
    `/incidents?${params.toString()}`,
    incidentListSchema,
    {
      token,
      signal,
    },
  );
}

export async function getIncident(
  token: string,
  incidentId: string,
  signal?: AbortSignal,
): Promise<Incident> {
  const result = z.uuid().safeParse(incidentId);

  if (!result.success) {
    throw new ApiError("invalid_request");
  }

  return apiRequest(
    `/incidents/${result.data}`,
    incidentSchema,
    {
      token,
      signal,
    },
  );
}

export async function getDashboardSummary(
  token: string,
  signal?: AbortSignal,
): Promise<DashboardSummaryResponse> {
  return apiRequest(
    "/dashboard/summary",
    dashboardSummarySchema,
    {
      token,
      signal,
    },
  );
}

export async function createInvestigation(
  token: string,
  incidentId: string,
  signal?: AbortSignal,
): Promise<InvestigationCreatedResponse> {
  const identifier = z.uuid().safeParse(incidentId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  return apiRequest(
    `/incidents/${identifier.data}/investigations`,
    investigationCreatedSchema,
    {
      method: "POST",
      token,
      signal,
    },
  );
}

export async function getInvestigation(
  token: string,
  investigationId: string,
  signal?: AbortSignal,
): Promise<Investigation> {
  const identifier = z.uuid().safeParse(investigationId);

  if (!identifier.success) {
    throw new ApiError("invalid_request");
  }

  const investigation = await apiRequest(
    `/investigations/${identifier.data}`,
    investigationSchema,
    {
      token,
      signal,
    },
  );

  if (
    investigation.id.toLowerCase() !==
    identifier.data.toLowerCase()
  ) {
    throw new ApiError("invalid_response");
  }

  return investigation;
}