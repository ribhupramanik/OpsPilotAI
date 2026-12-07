import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import {
  getHealth,
  getIncident,
  getReadiness,
  listIncidents,
} from "./endpoints";

const fetchMock = vi.fn<typeof fetch>();

const token = "test-operator-token";

const incident = {
  id: "a83dca31-5f1c-4c12-a2c8-712ae2983bcd",
  title: "Elevated error rate",
  description: "Application requests are failing",
  service_name: "demo-api",
  severity: "critical",
  status: "open",
  incident_kind: "elevated_error_rate",
  first_observed_at: "2026-12-07T05:00:00Z",
  last_observed_at: "2026-12-07T05:05:00Z",
  created_at: "2026-12-07T05:00:00Z",
};

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
    },
  });
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Operational endpoints", () => {
  it("retrieves API health without authentication", async () => {
    const payload = {
      status: "healthy",
      service: "opspilot-api",
    };

    fetchMock.mockResolvedValueOnce(jsonResponse(payload));

    await expect(getHealth()).resolves.toEqual(payload);

    expect(fetchMock).toHaveBeenCalledWith("/api/health", expect.any(Object));

    const [, options] = fetchMock.mock.calls[0];

    expect(new Headers(options?.headers).has("Authorization")).toBe(false);
  });

  it("retrieves database readiness", async () => {
    const payload = {
      status: "ready",
      service: "opspilot-api",
      database: "available",
    };

    fetchMock.mockResolvedValueOnce(jsonResponse(payload));

    await expect(getReadiness()).resolves.toEqual(payload);

    expect(fetchMock).toHaveBeenCalledWith("/api/ready", expect.any(Object));
  });

  it("supports readiness with Redis enabled", async () => {
    const payload = {
      status: "ready",
      service: "opspilot-api",
      database: "available",
      redis: "available",
    };

    fetchMock.mockResolvedValueOnce(jsonResponse(payload));

    await expect(getReadiness()).resolves.toEqual(payload);
  });

  it("preserves readiness failures", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        {
          status: "not_ready",
          database: "unavailable",
        },
        503,
      ),
    );

    await expect(getReadiness()).rejects.toMatchObject({
      code: "http_error",
      status: 503,
    });
  });
});

describe("Incident endpoints", () => {
  it("retrieves incidents with default pagination", async () => {
    const payload = {
      items: [incident],
      limit: 20,
      offset: 0,
    };

    fetchMock.mockResolvedValueOnce(jsonResponse(payload));

    await expect(listIncidents(token)).resolves.toEqual(payload);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/incidents?limit=20&offset=0",
      expect.any(Object),
    );

    const [, options] = fetchMock.mock.calls[0];

    expect(new Headers(options?.headers).get("Authorization")).toBe(
      `Bearer ${token}`,
    );
  });

  it("supports status filtering and pagination", async () => {
    const payload = {
      items: [],
      limit: 10,
      offset: 20,
    };

    fetchMock.mockResolvedValueOnce(jsonResponse(payload));

    await expect(
      listIncidents(token, {
        status: "investigating",
        limit: 10,
        offset: 20,
      }),
    ).resolves.toEqual(payload);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/incidents?limit=10&offset=20&status=investigating",
      expect.any(Object),
    );
  });

  it.each([{ limit: 0 }, { limit: 101 }, { limit: 1.5 }, { offset: -1 }])(
    "rejects invalid pagination: %j",
    async (filters) => {
      await expect(listIncidents(token, filters)).rejects.toMatchObject({
        code: "invalid_request",
      });

      expect(fetchMock).not.toHaveBeenCalled();
    },
  );

  it("retrieves an individual incident", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(incident));

    await expect(getIncident(token, incident.id)).resolves.toEqual(incident);

    expect(fetchMock).toHaveBeenCalledWith(
      `/api/incidents/${incident.id}`,
      expect.any(Object),
    );
  });

  it("rejects invalid incident identifiers", async () => {
    await expect(getIncident(token, "invalid-id")).rejects.toMatchObject({
      code: "invalid_request",
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("supports nullable incident observations", async () => {
    const payload = {
      ...incident,
      incident_kind: null,
      first_observed_at: null,
      last_observed_at: null,
    };

    fetchMock.mockResolvedValueOnce(jsonResponse(payload));

    await expect(getIncident(token, incident.id)).resolves.toEqual(payload);
  });

  it("rejects invalid incident response data", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        ...incident,
        status: "unknown",
      }),
    );

    await expect(getIncident(token, incident.id)).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("preserves authentication failures", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ detail: "Unauthorized" }, 401),
    );

    await expect(listIncidents(token)).rejects.toMatchObject({
      code: "http_error",
      status: 401,
    });
  });

  it("forwards cancellation signals", async () => {
    const controller = new AbortController();

    fetchMock.mockResolvedValueOnce(jsonResponse(incident));

    await getIncident(token, incident.id, controller.signal);

    expect(fetchMock).toHaveBeenCalledWith(
      `/api/incidents/${incident.id}`,
      expect.objectContaining({
        signal: controller.signal,
      }),
    );
  });
});
