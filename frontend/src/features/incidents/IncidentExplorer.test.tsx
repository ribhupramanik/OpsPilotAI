import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import App from "../../App";
import { ApiError } from "../../lib/api/client";
import { listIncidents } from "../../lib/api/endpoints";
import type {
  Incident,
  IncidentListResponse,
} from "../../lib/api/schemas";

vi.mock("../../lib/api/endpoints", () => ({
  listIncidents: vi.fn(),
}));

const listIncidentsMock = vi.mocked(listIncidents);

const validToken = "a".repeat(64);

const incidents: Incident[] = [
  {
    id: "a83dca31-5f1c-4c12-a2c8-712ae2983bcd",
    title: "Elevated HTTP error rate",
    description: "Application requests are failing",
    service_name: "demo-api",
    severity: "critical",
    status: "open",
    incident_kind: "elevated_error_rate",
    first_observed_at: "2026-12-08T05:00:00Z",
    last_observed_at: "2026-12-08T05:05:00Z",
    created_at: "2026-12-08T05:00:00Z",
  },
  {
    id: "b83dca31-5f1c-4c12-a2c8-712ae2983bcd",
    title: "Elevated request latency",
    description: "Response times exceeded the threshold",
    service_name: "demo-api",
    severity: "high",
    status: "investigating",
    incident_kind: "high_latency",
    first_observed_at: "2026-12-08T04:00:00Z",
    last_observed_at: "2026-12-08T04:05:00Z",
    created_at: "2026-12-08T04:00:00Z",
  },
  {
    id: "c83dca31-5f1c-4c12-a2c8-712ae2983bcd",
    title: "Service availability failure",
    description: "Service availability has recovered",
    service_name: "demo-api",
    severity: "medium",
    status: "resolved",
    incident_kind: "service_unavailable",
    first_observed_at: "2026-12-07T08:00:00Z",
    last_observed_at: "2026-12-07T08:05:00Z",
    created_at: "2026-12-07T08:00:00Z",
  },
];

function renderExplorer() {
  return render(
    <MemoryRouter initialEntries={["/incidents"]}>
      <App />
    </MemoryRouter>,
  );
}

async function connectOperator() {
  const user = userEvent.setup();

  await user.type(
    screen.getByLabelText("Operator token"),
    validToken,
  );

  await user.click(
    screen.getByRole("button", {
      name: "Connect",
    }),
  );

  await screen.findByText("Connected");

  return user;
}

function mockIncidentPage(items: Incident[]) {
  listIncidentsMock.mockImplementation(
    async (_token, filters = {}) => ({
      items: filters.limit === 1 ? [] : items,
      limit: filters.limit ?? 20,
      offset: filters.offset ?? 0,
    }),
  );
}

beforeEach(() => {
  listIncidentsMock.mockReset();

  mockIncidentPage(incidents);
});

afterEach(cleanup);

describe("Incident Explorer", () => {
  it("protects incident data while disconnected", () => {
    renderExplorer();

    expect(
      screen.getByRole("heading", {
        name: "Incidents",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByText(
        "Connect an operator session to access this workspace.",
      ),
    ).toBeInTheDocument();

    expect(listIncidentsMock).not.toHaveBeenCalled();

    expect(
      screen.queryByRole("table", {
        name: "Operational incidents",
      }),
    ).not.toBeInTheDocument();
  });

  it("retrieves and displays persisted incidents after authentication", async () => {
    renderExplorer();

    await connectOperator();

    const table = await screen.findByRole("table", {
      name: "Operational incidents",
    });

    for (const incident of incidents) {
      expect(
        within(table).getByText(incident.title),
      ).toBeInTheDocument();
    }

    expect(
      within(table).getAllByText("demo-api"),
    ).toHaveLength(3);

    expect(
      within(table).getByText("Critical"),
    ).toBeInTheDocument();

    expect(
      within(table).getByText("High"),
    ).toBeInTheDocument();

    expect(
      within(table).getByText("Medium"),
    ).toBeInTheDocument();

    expect(
      within(table).getByText("Open"),
    ).toBeInTheDocument();

    expect(
      within(table).getByText("Investigating"),
    ).toBeInTheDocument();

    expect(
      within(table).getByText("Resolved"),
    ).toBeInTheDocument();

    expect(listIncidentsMock).toHaveBeenCalledWith(
      validToken,
      {
        limit: 20,
        offset: 0,
      },
      expect.any(AbortSignal),
    );
  });

  it("displays an empty state when no incidents exist", async () => {
    mockIncidentPage([]);

    renderExplorer();

    await connectOperator();

    expect(
      await screen.findByText("No incidents found."),
    ).toBeInTheDocument();

    expect(
      screen.queryByText(incidents[0].title),
    ).not.toBeInTheDocument();
  });

  it("displays a loading state while incident retrieval is pending", async () => {
    let resolveIncidents!: (
      value: IncidentListResponse,
    ) => void;

    const pendingIncidents =
      new Promise<IncidentListResponse>((resolve) => {
        resolveIncidents = resolve;
      });

    listIncidentsMock.mockImplementation(
      async (_token, filters = {}) => {
        if (filters.limit === 1) {
          return {
            items: [],
            limit: 1,
            offset: 0,
          };
        }

        return pendingIncidents;
      },
    );

    renderExplorer();

    await connectOperator();

    expect(
      await screen.findByText("Loading incidents..."),
    ).toBeInTheDocument();

    expect(
      screen.queryByText(incidents[0].title),
    ).not.toBeInTheDocument();

    await act(async () => {
      resolveIncidents({
        items: incidents,
        limit: 20,
        offset: 0,
      });
    });

    expect(
      await screen.findByText(incidents[0].title),
    ).toBeInTheDocument();
  });

  it("displays sanitized retrieval failures and supports retrying", async () => {
    listIncidentsMock
      .mockResolvedValueOnce({
        items: [],
        limit: 1,
        offset: 0,
      })
      .mockRejectedValueOnce(
        new ApiError("http_error", 503),
      );

    renderExplorer();

    const user = await connectOperator();

    expect(
      await screen.findByRole("alert"),
    ).toHaveTextContent("Unable to load incidents.");

    expect(
      screen.getByText("Connected"),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Retry",
      }),
    );

    expect(
      await screen.findByText(incidents[0].title),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("alert"),
    ).not.toBeInTheDocument();
  });

  it("removes incident records after disconnection", async () => {
    renderExplorer();

    const user = await connectOperator();

    expect(
      await screen.findByText(incidents[0].title),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(
      screen.getByText("Not connected"),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("table", {
        name: "Operational incidents",
      }),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByText(incidents[0].title),
    ).not.toBeInTheDocument();
  });

  it("invalidates authentication when incident retrieval returns 401", async () => {
    listIncidentsMock
      .mockResolvedValueOnce({
        items: [],
        limit: 1,
        offset: 0,
      })
      .mockRejectedValueOnce(
        new ApiError("http_error", 401),
      );

    renderExplorer();

    const user = userEvent.setup();

    await user.type(
      screen.getByLabelText("Operator token"),
      validToken,
    );

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(listIncidentsMock).toHaveBeenCalledTimes(2);
    });

    expect(
      await screen.findByText("Not connected"),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("table", {
        name: "Operational incidents",
      }),
    ).not.toBeInTheDocument();
  });

  it("cancels pending incident retrieval on disconnection", async () => {
    let resolveIncidents!: (
      value: IncidentListResponse,
    ) => void;

    const pendingIncidents =
      new Promise<IncidentListResponse>((resolve) => {
        resolveIncidents = resolve;
      });

    listIncidentsMock.mockImplementation(
      async (_token, filters = {}) => {
        if (filters.limit === 1) {
          return {
            items: [],
            limit: 1,
            offset: 0,
          };
        }

        return pendingIncidents;
      },
    );

    renderExplorer();

    const user = await connectOperator();

    await waitFor(() => {
      expect(listIncidentsMock).toHaveBeenCalledTimes(2);
    });

    const signal = listIncidentsMock.mock.calls[1][2];

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolveIncidents({
        items: incidents,
        limit: 20,
        offset: 0,
      });

      await pendingIncidents;
    });

    expect(
      screen.queryByText(incidents[0].title),
    ).not.toBeInTheDocument();

    expect(
      screen.getByText("Not connected"),
    ).toBeInTheDocument();
  });
});