import "@testing-library/jest-dom/vitest";
import type { ReactNode } from "react";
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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../../App";
import { ApiError } from "../../lib/api/client";
import {
  getDashboardSummary,
  getIncident,
  getReadiness,
  listIncidents,
} from "../../lib/api/endpoints";
import type {
  DashboardSummaryResponse,
  Incident,
  IncidentListResponse,
  ReadinessResponse,
} from "../../lib/api/schemas";

vi.mock("recharts", async (importOriginal) => {
  const actual = await importOriginal<typeof import("recharts")>();

  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: ReactNode }) => (
      <actual.ResponsiveContainer width={640} height={256}>
        {children}
      </actual.ResponsiveContainer>
    ),
  };
});

vi.mock("../../lib/api/endpoints", () => ({
  getDashboardSummary: vi.fn(),
  getIncident: vi.fn(),
  getReadiness: vi.fn(),
  listIncidents: vi.fn(),
}));

const readinessMock = vi.mocked(getReadiness);

const listIncidentsMock = vi.mocked(listIncidents);

const dashboardSummaryMock = vi.mocked(getDashboardSummary);

const getIncidentMock = vi.mocked(getIncident);

const dashboardSummary: DashboardSummaryResponse = {
  active_incidents: 4,
  pending_approvals: 2,
  active_recoveries: 1,
  incident_activity: [
    { date: "2026-12-01", count: 1 },
    { date: "2026-12-02", count: 2 },
    { date: "2026-12-03", count: 0 },
    { date: "2026-12-04", count: 3 },
    { date: "2026-12-05", count: 0 },
    { date: "2026-12-06", count: 1 },
    { date: "2026-12-07", count: 2 },
  ],
  generated_at: "2026-12-07T08:30:00Z",
};

const validToken = "a".repeat(64);

const incident: Incident = {
  id: "a83dca31-5f1c-4c12-a2c8-712ae2983bcd",
  title: "Elevated HTTP error rate",
  description: "Application requests are failing",
  service_name: "demo-api",
  severity: "critical",
  status: "open",
  incident_kind: "elevated_error_rate",
  first_observed_at: "2026-12-07T05:00:00Z",
  last_observed_at: "2026-12-07T05:05:00Z",
  created_at: "2026-12-07T05:00:00Z",
};

function renderDashboard() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <App />
    </MemoryRouter>,
  );
}

async function connectOperator() {
  const user = userEvent.setup();

  await user.type(screen.getByLabelText("Operator token"), validToken);

  await user.click(screen.getByRole("button", { name: "Connect" }));

  await screen.findByText("Connected");

  return user;
}

function mockIncidentPage(items: Incident[]) {
  listIncidentsMock.mockImplementation(
    async (_token, filters = {}): Promise<IncidentListResponse> => ({
      items: filters.limit === 1 ? [] : items,
      limit: filters.limit ?? 20,
      offset: filters.offset ?? 0,
    }),
  );
}

beforeEach(() => {
  readinessMock.mockReset();
  listIncidentsMock.mockReset();
  dashboardSummaryMock.mockReset();
  getIncidentMock.mockReset();

  getIncidentMock.mockResolvedValue(incident);

  readinessMock.mockResolvedValue({
    status: "ready",
    service: "opspilot-api",
    database: "available",
  });

  dashboardSummaryMock.mockResolvedValue(dashboardSummary);

  mockIncidentPage([incident]);
});

afterEach(cleanup);

describe("Live operational dashboard", () => {
  it("does not request protected dashboard data while disconnected", () => {
    renderDashboard();

    expect(listIncidentsMock).not.toHaveBeenCalled();

    expect(readinessMock).not.toHaveBeenCalled();

    expect(dashboardSummaryMock).not.toHaveBeenCalled();

    expect(screen.queryByText(incident.title)).not.toBeInTheDocument();
  });

  it("displays verified API readiness after authentication", async () => {
    renderDashboard();

    await connectOperator();

    expect(
      await screen.findByRole("heading", {
        name: "API readiness",
      }),
    ).toBeInTheDocument();

    expect(await screen.findByText("Ready")).toBeInTheDocument();

    expect(screen.getByText("Database available")).toBeInTheDocument();

    expect(readinessMock).toHaveBeenCalledWith(expect.any(AbortSignal));
  });

  it("displays recent incidents returned by the backend", async () => {
    renderDashboard();

    await connectOperator();

    expect(
      await screen.findByRole("heading", {
        name: "Recent incidents",
      }),
    ).toBeInTheDocument();

    expect(await screen.findByText(incident.title)).toBeInTheDocument();

    expect(screen.getByText("demo-api")).toBeInTheDocument();

    expect(screen.getByText("Critical")).toBeInTheDocument();

    expect(screen.getByText("Open")).toBeInTheDocument();

    expect(listIncidentsMock).toHaveBeenCalledWith(
      validToken,
      {
        limit: 5,
        offset: 0,
      },
      expect.any(AbortSignal),
    );
  });

  it("displays an empty state when no recent incidents exist", async () => {
    mockIncidentPage([]);

    renderDashboard();

    await connectOperator();

    expect(
      await screen.findByText("No incidents recorded."),
    ).toBeInTheDocument();
  });

  it("displays unavailable readiness without terminating authentication", async () => {
    readinessMock.mockRejectedValue(new ApiError("http_error", 503));

    renderDashboard();

    await connectOperator();

    expect(await screen.findByText("Unavailable")).toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("displays a sanitized incident retrieval failure", async () => {
    listIncidentsMock.mockImplementation(async (_token, filters = {}) => {
      if (filters.limit === 1) {
        return {
          items: [],
          limit: 1,
          offset: 0,
        };
      }

      throw new ApiError("http_error", 503);
    });

    renderDashboard();

    await connectOperator();

    expect(
      await screen.findByText("Unable to load recent incidents."),
    ).toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("removes operational incident data after disconnection", async () => {
    renderDashboard();

    const user = await connectOperator();

    expect(await screen.findByText(incident.title)).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(incident.title)).not.toBeInTheDocument();
  });

  it("invalidates authentication when incident retrieval returns 401", async () => {
    listIncidentsMock.mockImplementation(async (_token, filters = {}) => {
      if (filters.limit === 1) {
        return {
          items: [],
          limit: 1,
          offset: 0,
        };
      }

      throw new ApiError("http_error", 401);
    });

    renderDashboard();

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(screen.getByRole("button", { name: "Connect" }));

    await waitFor(() => {
      expect(listIncidentsMock).toHaveBeenCalledTimes(2);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(incident.title)).not.toBeInTheDocument();
  });

  it("displays loading states while operational requests are pending", async () => {
    let resolveReadiness!: (value: ReadinessResponse) => void;

    let resolveIncidents!: (value: IncidentListResponse) => void;

    const pendingReadiness = new Promise<ReadinessResponse>((resolve) => {
      resolveReadiness = resolve;
    });

    const pendingIncidents = new Promise<IncidentListResponse>((resolve) => {
      resolveIncidents = resolve;
    });

    readinessMock.mockReturnValue(pendingReadiness);

    listIncidentsMock.mockImplementation(async (_token, filters = {}) => {
      if (filters.limit === 1) {
        return {
          items: [],
          limit: 1,
          offset: 0,
        };
      }

      return pendingIncidents;
    });

    renderDashboard();

    await connectOperator();

    expect(screen.getByText("Checking API readiness...")).toBeInTheDocument();

    expect(screen.getByText("Loading recent incidents...")).toBeInTheDocument();

    await act(async () => {
      resolveReadiness({
        status: "ready",
        service: "opspilot-api",
        database: "available",
      });

      resolveIncidents({
        items: [incident],
        limit: 5,
        offset: 0,
      });
    });

    expect(await screen.findByText("Ready")).toBeInTheDocument();

    expect(await screen.findByText(incident.title)).toBeInTheDocument();
  });

  it("displays aggregate operational statistics from a single authenticated request", async () => {
    renderDashboard();

    await connectOperator();

    const activeIncidents = await screen.findByRole("region", {
      name: "Active incidents",
    });

    const pendingApprovals = screen.getByRole("region", {
      name: "Pending approvals",
    });

    const activeRecoveries = screen.getByRole("region", {
      name: "Active recoveries",
    });

    expect(await within(activeIncidents).findByText("4")).toBeInTheDocument();

    expect(within(pendingApprovals).getByText("2")).toBeInTheDocument();

    expect(within(activeRecoveries).getByText("1")).toBeInTheDocument();

    expect(dashboardSummaryMock).toHaveBeenCalledTimes(1);

    expect(dashboardSummaryMock).toHaveBeenCalledWith(
      validToken,
      expect.any(AbortSignal),
    );
  });

  it("displays genuine zero counts instead of placeholders", async () => {
    dashboardSummaryMock.mockResolvedValue({
      ...dashboardSummary,
      active_incidents: 0,
      pending_approvals: 0,
      active_recoveries: 0,
      incident_activity: dashboardSummary.incident_activity.map((point) => ({
        ...point,
        count: 0,
      })),
    });

    renderDashboard();

    await connectOperator();

    for (const name of [
      "Active incidents",
      "Pending approvals",
      "Active recoveries",
    ]) {
      const metric = await screen.findByRole("region", {
        name,
      });

      expect(await within(metric).findByText("0")).toBeInTheDocument();
    }
  });

  it("displays all seven UTC incident activity points", async () => {
    renderDashboard();

    await connectOperator();

    const activity = await screen.findByRole("region", {
      name: "Incident activity",
    });

    const table = await within(activity).findByRole("table", {
      name: "Daily incident counts (UTC)",
    });

    for (const point of dashboardSummary.incident_activity) {
      expect(
        within(table).getByRole("row", {
          name: `${point.date} ${point.count}`,
        }),
      ).toBeInTheDocument();
    }

    expect(
      within(activity).getByText("Last updated: 2026-12-07 08:30:00 UTC"),
    ).toBeInTheDocument();

    const chart = await within(activity).findByRole("group", {
      name: "Incident activity line chart",
    });

    await waitFor(() => {
      expect(chart.querySelector("svg")).toBeInTheDocument();
    });
  });

  it("displays loading statistics without presenting fabricated counts", async () => {
    let resolveSummary!: (value: DashboardSummaryResponse) => void;

    const pendingSummary = new Promise<DashboardSummaryResponse>((resolve) => {
      resolveSummary = resolve;
    });

    dashboardSummaryMock.mockReturnValue(pendingSummary);

    renderDashboard();

    await connectOperator();

    expect(
      await screen.findByText("Loading operational statistics..."),
    ).toBeInTheDocument();

    for (const name of [
      "Active incidents",
      "Pending approvals",
      "Active recoveries",
    ]) {
      const metric = screen.getByRole("region", {
        name,
      });

      expect(within(metric).getByText("—")).toBeInTheDocument();
    }

    await act(async () => {
      resolveSummary(dashboardSummary);
    });

    expect(
      await within(
        screen.getByRole("region", {
          name: "Active incidents",
        }),
      ).findByText("4"),
    ).toBeInTheDocument();
  });

  it("handles unavailable statistics without hiding other dashboard data", async () => {
    dashboardSummaryMock.mockRejectedValue(new ApiError("http_error", 503));

    renderDashboard();

    await connectOperator();

    expect(
      await screen.findByText("Unable to load dashboard statistics."),
    ).toBeInTheDocument();

    for (const name of [
      "Active incidents",
      "Pending approvals",
      "Active recoveries",
    ]) {
      const metric = screen.getByRole("region", {
        name,
      });

      expect(within(metric).getByText("—")).toBeInTheDocument();
    }

    expect(await screen.findByText(incident.title)).toBeInTheDocument();

    expect(await screen.findByText("Ready")).toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("removes aggregate statistics after operator disconnection", async () => {
    renderDashboard();

    const user = await connectOperator();

    expect(
      await within(
        screen.getByRole("region", {
          name: "Active incidents",
        }),
      ).findByText("4"),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(
      within(
        screen.getByRole("region", {
          name: "Active incidents",
        }),
      ).queryByText("4"),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("table", {
        name: "Daily incident counts (UTC)",
      }),
    ).not.toBeInTheDocument();
  });

  it("invalidates the operator session when dashboard statistics return 401", async () => {
    dashboardSummaryMock.mockRejectedValue(new ApiError("http_error", 401));

    renderDashboard();

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(dashboardSummaryMock).toHaveBeenCalledTimes(1);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByRole("table", {
        name: "Daily incident counts (UTC)",
      }),
    ).not.toBeInTheDocument();
  });

  it("opens recent incident details without reconnecting the operator", async () => {
    renderDashboard();

    const user = await connectOperator();

    const incidentLink = await screen.findByRole("link", {
      name: incident.title,
    });

    expect(incidentLink).toHaveAttribute("href", `/incidents/${incident.id}`);

    await user.click(incidentLink);

    expect(
      await screen.findByRole("heading", {
        name: incident.title,
      }),
    ).toBeInTheDocument();

    expect(screen.getByText(incident.description)).toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();

    expect(screen.queryByLabelText("Operator token")).not.toBeInTheDocument();

    expect(getIncidentMock).toHaveBeenCalledTimes(1);

    expect(getIncidentMock).toHaveBeenCalledWith(
      validToken,
      incident.id,
      expect.any(AbortSignal),
    );
  });
});
