import { ApiError } from "../../lib/api/client";

export function investigationCreationKey(incidentId: string) {
  return ["investigations", "create", incidentId.toLowerCase()] as const;
}

export function isInvestigationEligibilityRejection(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.code === "http_error" &&
    error.status === 409
  );
}
