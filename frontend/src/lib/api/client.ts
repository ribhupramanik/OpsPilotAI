import type { ZodType } from "zod";

export type ApiRequestOptions = {
  token?: string;
  method?: "GET" | "POST";
  body?: unknown;
  signal?: AbortSignal;
};

export type ApiErrorCode =
  | "invalid_path"
  | "invalid_request"
  | "network_error"
  | "http_error"
  | "invalid_response";

export class ApiError extends Error {
  readonly code: ApiErrorCode;
  readonly status: number | undefined;

  constructor(code: ApiErrorCode, status?: number) {
    super(`API request failed: ${code}`);

    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

const SAFE_API_PATH =
  /^\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_-]+)*(?:\?[A-Za-z0-9_.*~%&=+-]*)?$/;

function isCancellation(
  error: unknown,
  signal?: AbortSignal,
): boolean {
  return (
    signal?.aborted === true ||
    (error instanceof DOMException &&
      error.name === "AbortError")
  );
}

export async function apiRequest<T>(
  path: string,
  schema: ZodType<T>,
  options: ApiRequestOptions = {},
): Promise<T> {
  if (path.match(SAFE_API_PATH)?.[0] !== path) {
    throw new ApiError("invalid_path");
  }

  const method = options.method ?? "GET";

  if (method === "GET" && options.body !== undefined) {
    throw new ApiError("invalid_request");
  }

  const headers = new Headers({
    Accept: "application/json",
  });

  let body: string | undefined;

  try {
    if (options.token !== undefined) {
      headers.set(
        "Authorization",
        `Bearer ${options.token}`,
      );
    }

    if (options.body !== undefined) {
      body = JSON.stringify(options.body);

      if (body === undefined) {
        throw new ApiError("invalid_request");
      }

      headers.set(
        "Content-Type",
        "application/json",
      );
    }
  } catch {
    throw new ApiError("invalid_request");
  }

  let response: Response;

  try {
    response = await fetch(`/api${path}`, {
      method,
      headers,
      body,
      signal: options.signal,
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      mode: "same-origin",
    });
  } catch (error) {
    if (isCancellation(error, options.signal)) {
      throw error;
    }

    throw new ApiError("network_error");
  }

  if (!response.ok) {
    throw new ApiError(
      "http_error",
      response.status,
    );
  }

  let payload: unknown;

  try {
    payload = await response.json();
  } catch (error) {
    if (isCancellation(error, options.signal)) {
      throw error;
    }

    throw new ApiError("invalid_response");
  }

  const result = schema.safeParse(payload);

  if (!result.success) {
    throw new ApiError("invalid_response");
  }

  return result.data;
}