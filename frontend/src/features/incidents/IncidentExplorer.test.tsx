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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../../App";
import { ApiError } from "../../lib/api/client";
import { getIncident, listIncidents } from "../../lib/api/endpoints";
import type { Incident, IncidentListResponse } from "../../lib/api/schemas";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import RecentIncidents from "../dashboard/RecentIncidents";

vi.mock("../../lib/api/endpoints", () => ({
  getIncident: vi.fn(),
  listIncidents: vi.fn(),
}));

const listIncidentsMock = vi.mocked(listIncidents);
const getIncidentMock = vi.mocked(getIncident);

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

const paginatedIncidents: Incident[] = Array.from(
  { length: 45 },
  (_, index) => ({
    ...incidents[index % incidents.length],
    id: `a83dca31-5f1c-4c12-a2c8-${String(index + 1).padStart(12, "0")}`,
    title: `Operational incident ${index + 1}`,
  }),
);

function mockPaginatedIncidents(items: Incident[]) {
  listIncidentsMock.mockImplementation(async (_token, filters = {}) => {
    const limit = filters.limit ?? 20;
    const offset = filters.offset ?? 0;

    const filtered = items.filter(
      (incident) =>
        filters.status === undefined || incident.status === filters.status,
    );

    return {
      items: filtered.slice(offset, offset + limit),
      limit,
      offset,
    };
  });
}

function renderExplorer() {
  return render(
    <MemoryRouter initialEntries={["/incidents"]}>
      <App />
    </MemoryRouter>,
  );
}

async function connectOperator() {
  const user = userEvent.setup();

  await user.type(screen.getByLabelText("Operator token"), validToken);

  await user.click(
    screen.getByRole("button", {
      name: "Connect",
    }),
  );

  await screen.findByText("Connected");

  return user;
}

function mockIncidentPage(items: Incident[]) {
  listIncidentsMock.mockImplementation(async (_token, filters = {}) => ({
    items: filters.limit === 1 ? [] : items,
    limit: filters.limit ?? 20,
    offset: filters.offset ?? 0,
  }));
}

beforeEach(() => {
  listIncidentsMock.mockReset();
  getIncidentMock.mockReset();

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
      screen.getByText("Connect an operator session to access this workspace."),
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
      expect(within(table).getByText(incident.title)).toBeInTheDocument();
    }

    expect(within(table).getAllByText("demo-api")).toHaveLength(3);

    expect(within(table).getByText("Critical")).toBeInTheDocument();

    expect(within(table).getByText("High")).toBeInTheDocument();

    expect(within(table).getByText("Medium")).toBeInTheDocument();

    expect(within(table).getByText("Open")).toBeInTheDocument();

    expect(within(table).getByText("Investigating")).toBeInTheDocument();

    expect(within(table).getByText("Resolved")).toBeInTheDocument();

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

    expect(await screen.findByText("No incidents found.")).toBeInTheDocument();

    expect(screen.queryByText(incidents[0].title)).not.toBeInTheDocument();
  });

  it("displays a loading state while incident retrieval is pending", async () => {
    let resolveIncidents!: (value: IncidentListResponse) => void;

    const pendingIncidents = new Promise<IncidentListResponse>((resolve) => {
      resolveIncidents = resolve;
    });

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

    renderExplorer();

    await connectOperator();

    expect(await screen.findByText("Loading incidents...")).toBeInTheDocument();

    expect(screen.queryByText(incidents[0].title)).not.toBeInTheDocument();

    await act(async () => {
      resolveIncidents({
        items: incidents,
        limit: 20,
        offset: 0,
      });
    });

    expect(await screen.findByText(incidents[0].title)).toBeInTheDocument();
  });

  it("displays sanitized retrieval failures and supports retrying", async () => {
    listIncidentsMock
      .mockResolvedValueOnce({
        items: [],
        limit: 1,
        offset: 0,
      })
      .mockRejectedValueOnce(new ApiError("http_error", 503));

    renderExplorer();

    const user = await connectOperator();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unable to load incidents.",
    );

    expect(screen.getByText("Connected")).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Retry",
      }),
    );

    expect(await screen.findByText(incidents[0].title)).toBeInTheDocument();

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("removes incident records after disconnection", async () => {
    renderExplorer();

    const user = await connectOperator();

    expect(await screen.findByText(incidents[0].title)).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByRole("table", {
        name: "Operational incidents",
      }),
    ).not.toBeInTheDocument();

    expect(screen.queryByText(incidents[0].title)).not.toBeInTheDocument();
  });

  it("invalidates authentication when incident retrieval returns 401", async () => {
    listIncidentsMock
      .mockResolvedValueOnce({
        items: [],
        limit: 1,
        offset: 0,
      })
      .mockRejectedValueOnce(new ApiError("http_error", 401));

    renderExplorer();

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(listIncidentsMock).toHaveBeenCalledTimes(2);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByRole("table", {
        name: "Operational incidents",
      }),
    ).not.toBeInTheDocument();
  });

  it("cancels pending incident retrieval on disconnection", async () => {
    let resolveIncidents!: (value: IncidentListResponse) => void;

    const pendingIncidents = new Promise<IncidentListResponse>((resolve) => {
      resolveIncidents = resolve;
    });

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

    expect(screen.queryByText(incidents[0].title)).not.toBeInTheDocument();

    expect(screen.getByText("Not connected")).toBeInTheDocument();
  });

  it("filters incidents by status using the backend", async () => {
    mockPaginatedIncidents(incidents);

    renderExplorer();

    const user = await connectOperator();

    expect(await screen.findByText(incidents[0].title)).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Investigating",
      }),
    );

    await waitFor(() => {
      expect(listIncidentsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          limit: 20,
          offset: 0,
          status: "investigating",
        },
        expect.any(AbortSignal),
      );
    });

    expect(await screen.findByText(incidents[1].title)).toBeInTheDocument();

    expect(screen.queryByText(incidents[0].title)).not.toBeInTheDocument();

    expect(screen.queryByText(incidents[2].title)).not.toBeInTheDocument();
  });

  it("restores all incidents when the status filter is cleared", async () => {
    mockPaginatedIncidents(incidents);

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText(incidents[0].title);

    await user.click(
      screen.getByRole("button", {
        name: "Resolved",
      }),
    );

    await waitFor(() => {
      expect(listIncidentsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          limit: 20,
          offset: 0,
          status: "resolved",
        },
        expect.any(AbortSignal),
      );
    });

    await screen.findByText(incidents[2].title);

    await user.click(
      screen.getByRole("button", {
        name: "All",
      }),
    );

    for (const incident of incidents) {
      expect(await screen.findByText(incident.title)).toBeInTheDocument();
    }

    await waitFor(() => {
      expect(listIncidentsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          limit: 20,
          offset: 0,
        },
        expect.any(AbortSignal),
      );
    });
  });

  it("navigates between server-side pages", async () => {
    mockPaginatedIncidents(paginatedIncidents);

    renderExplorer();

    const user = await connectOperator();

    expect(
      await screen.findByText("Operational incident 1"),
    ).toBeInTheDocument();

    expect(screen.getByText("Showing 1–20 incidents")).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Previous page",
      }),
    ).toBeDisabled();

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    expect(
      await screen.findByText("Operational incident 21"),
    ).toBeInTheDocument();

    expect(screen.getByText("Showing 21–40 incidents")).toBeInTheDocument();

    expect(listIncidentsMock).toHaveBeenLastCalledWith(
      validToken,
      {
        limit: 20,
        offset: 20,
      },
      expect.any(AbortSignal),
    );

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    expect(
      await screen.findByText("Operational incident 41"),
    ).toBeInTheDocument();

    expect(screen.getByText("Showing 41–45 incidents")).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Next page",
      }),
    ).toBeDisabled();

    await user.click(
      screen.getByRole("button", {
        name: "Previous page",
      }),
    );

    expect(
      await screen.findByText("Operational incident 21"),
    ).toBeInTheDocument();
  });

  it("resets pagination when the status filter changes", async () => {
    mockPaginatedIncidents(paginatedIncidents);

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Operational incident 1");

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    await screen.findByText("Operational incident 21");

    await user.click(
      screen.getByRole("button", {
        name: "Open",
      }),
    );

    await waitFor(() => {
      expect(listIncidentsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          limit: 20,
          offset: 0,
          status: "open",
        },
        expect.any(AbortSignal),
      );
    });

    expect(
      await screen.findByText("Operational incident 1"),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Previous page",
      }),
    ).toBeDisabled();
  });

  it("supports returning from an empty subsequent page", async () => {
    mockPaginatedIncidents(paginatedIncidents.slice(0, 20));

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Operational incident 1");

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    expect(await screen.findByText("No incidents found.")).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Next page",
      }),
    ).toBeDisabled();

    expect(
      screen.getByRole("button", {
        name: "Previous page",
      }),
    ).toBeEnabled();

    await user.click(
      screen.getByRole("button", {
        name: "Previous page",
      }),
    );

    expect(
      await screen.findByText("Operational incident 1"),
    ).toBeInTheDocument();
  });

  it("refreshes the current filtered incident page", async () => {
    mockPaginatedIncidents(incidents);

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText(incidents[0].title);

    await user.click(
      screen.getByRole("button", {
        name: "Open",
      }),
    );

    await waitFor(() => {
      expect(listIncidentsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          limit: 20,
          offset: 0,
          status: "open",
        },
        expect.any(AbortSignal),
      );
    });

    await screen.findByText(incidents[0].title);

    mockPaginatedIncidents([
      {
        ...incidents[0],
        title: "Updated operational incident",
      },
      ...incidents.slice(1),
    ]);

    const previousCallCount = listIncidentsMock.mock.calls.length;

    await user.click(
      screen.getByRole("button", {
        name: "Refresh",
      }),
    );

    expect(
      await screen.findByText("Updated operational incident"),
    ).toBeInTheDocument();

    expect(listIncidentsMock).toHaveBeenCalledTimes(previousCallCount + 1);

    expect(listIncidentsMock).toHaveBeenLastCalledWith(
      validToken,
      {
        limit: 20,
        offset: 0,
        status: "open",
      },
      expect.any(AbortSignal),
    );
  });

  it("displays an empty state when no incidents match the selected status", async () => {
    mockPaginatedIncidents([incidents[0]]);

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText(incidents[0].title);

    await user.click(
      screen.getByRole("button", {
        name: "Resolved",
      }),
    );

    expect(await screen.findByText("No incidents found.")).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Resolved",
      }),
    ).toHaveAttribute("aria-pressed", "true");

    expect(
      screen.getByRole("button", {
        name: "Previous page",
      }),
    ).toBeDisabled();

    expect(
      screen.getByRole("button", {
        name: "Next page",
      }),
    ).toBeDisabled();
  });

  it("provides detail navigation for every incident", async () => {
    renderExplorer();

    await connectOperator();

    const table = await screen.findByRole("table", {
      name: "Operational incidents",
    });

    for (const incident of incidents) {
      expect(
        within(table).getByRole("link", {
          name: incident.title,
        }),
      ).toHaveAttribute("href", `/incidents/${incident.id}`);
    }
  });

  it("provides detail navigation for filtered incident records", async () => {
    mockPaginatedIncidents(incidents);

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText(incidents[0].title);

    await user.click(
      screen.getByRole("button", {
        name: "Investigating",
      }),
    );

    expect(
      await screen.findByRole("link", {
        name: incidents[1].title,
      }),
    ).toHaveAttribute("href", `/incidents/${incidents[1].id}`);

    expect(
      screen.queryByRole("link", {
        name: incidents[0].title,
      }),
    ).not.toBeInTheDocument();
  });

  it("uses consistent severity and status indicators in recent incidents", async () => {
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
          gcTime: 0,
        },
      },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <RecentIncidents token={validToken} />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const table = await screen.findByRole("table");

    for (const incident of incidents) {
      const row = within(table).getByRole("row", {
        name: new RegExp(incident.title),
      });

      const severity =
        incident.severity.charAt(0).toUpperCase() + incident.severity.slice(1);

      const status =
        incident.status.charAt(0).toUpperCase() + incident.status.slice(1);

      expect(within(row).getByText(severity)).toHaveAttribute(
        "data-severity",
        incident.severity,
      );

      expect(within(row).getByText(status)).toHaveAttribute(
        "data-status",
        incident.status,
      );
    }
  });
});
