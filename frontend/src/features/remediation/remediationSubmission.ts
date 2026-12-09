import { ApiError } from "../../lib/api/client";

export function remediationCreationKey(
  investigationId: string,
) {
  return [
    "remediation",
    "create",
    investigationId.toLowerCase(),
  ] as const;
}

export function isRemediationEligibilityRejection(
  error: unknown,
): boolean {
  return (
    error instanceof ApiError &&
    error.code === "http_error" &&
    error.status === 409
  );
}