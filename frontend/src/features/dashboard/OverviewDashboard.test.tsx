import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  render,
  screen,
  waitFor,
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
import { getReadiness, listIncidents } from "../../lib/api/endpoints";
import type {
  Incident,
  IncidentListResponse,
  ReadinessResponse,
} from "../../lib/api/schemas";

vi.mock("../../lib/api/endpoints", () => ({
  getReadiness: vi.fn(),
  listIncidents: vi.fn(),
}));

const readinessMock = vi.mocked(getReadiness);

const listIncidentsMock = vi.mocked(listIncidents);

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

  readinessMock.mockResolvedValue({
    status: "ready",
    service: "opspilot-api",
    database: "available",
  });

  mockIncidentPage([incident]);
});

afterEach(cleanup);

describe("Live operational dashboard", () => {
  it("does not request protected dashboard data while disconnected", () => {
    renderDashboard();

    expect(listIncidentsMock).not.toHaveBeenCalled();

    expect(readinessMock).not.toHaveBeenCalled();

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

    const pendingReadiness = new Promise<ReadinessResponse>(
      (resolve) => {
        resolveReadiness = resolve;
      },
    );

    const pendingIncidents = new Promise<IncidentListResponse>(
      (resolve) => {
        resolveIncidents = resolve;
      },
    );

    readinessMock.mockReturnValue(pendingReadiness);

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

    renderDashboard();

    await connectOperator();

    expect(
      screen.getByText("Checking API readiness..."),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Loading recent incidents..."),
    ).toBeInTheDocument();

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

    expect(
      await screen.findByText("Ready"),
    ).toBeInTheDocument();

    expect(
      await screen.findByText(incident.title),
    ).toBeInTheDocument();
  });
});
