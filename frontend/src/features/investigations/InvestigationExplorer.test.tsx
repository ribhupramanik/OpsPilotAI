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
import { listIncidents, listInvestigations } from "../../lib/api/endpoints";
import type {
  InvestigationListResponse,
  InvestigationSummary,
} from "../../lib/api/schemas";

vi.mock("../../lib/api/endpoints", () => ({
  listIncidents: vi.fn(),
  listInvestigations: vi.fn(),
}));

const listIncidentsMock = vi.mocked(listIncidents);
const listInvestigationsMock = vi.mocked(listInvestigations);

const validToken = "a".repeat(64);

const incidentId = "2dc97bf6-a65f-47c5-a967-5d51a05a0a11";

const completed: InvestigationSummary = {
  id: "b83dca31-5f1c-4c12-a2c8-712ae2983bcd",
  incident_id: incidentId,
  incident_title: "Elevated HTTP error rate",
  service_name: "demo-api",
  model_name: "openai/gpt-oss-20b",
  status: "completed",
  created_at: "2026-12-08T06:11:00Z",
};

const insufficient: InvestigationSummary = {
  ...completed,
  id: "a83dca31-5f1c-4c12-a2c8-712ae2983bcd",
  incident_title: "High response latency",
  status: "insufficient_evidence",
};

const failed: InvestigationSummary = {
  ...completed,
  id: "c83dca31-5f1c-4c12-a2c8-712ae2983bcd",
  incident_title: "Service unavailable",
  status: "failed",
};

const investigations = [completed, insufficient, failed];

function renderExplorer(path = "/investigations") {
  return render(
    <MemoryRouter initialEntries={[path]}>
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

function createFullPage(): InvestigationSummary[] {
  return Array.from({ length: 20 }, (_, index) => ({
    ...completed,
    id: `10000000-0000-4000-8000-${String(index + 1).padStart(12, "0")}`,
    incident_title: `Investigation ${index + 1}`,
  }));
}

beforeEach(() => {
  listIncidentsMock.mockReset();
  listInvestigationsMock.mockReset();

  listIncidentsMock.mockResolvedValue({
    items: [],
    limit: 1,
    offset: 0,
  });

  listInvestigationsMock.mockImplementation(async (_token, filters = {}) => ({
    items: investigations.filter(
      (investigation) =>
        filters.status === undefined || investigation.status === filters.status,
    ),
    limit: filters.limit ?? 20,
    offset: filters.offset ?? 0,
  }));
});

afterEach(cleanup);

describe("Investigation Explorer", () => {
  it("protects investigation history while disconnected", () => {
    renderExplorer();

    expect(
      screen.getByRole("heading", {
        name: "Investigations",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Connect an operator session to access this workspace."),
    ).toBeInTheDocument();

    expect(listInvestigationsMock).not.toHaveBeenCalled();

    expect(
      screen.queryByText(completed.incident_title),
    ).not.toBeInTheDocument();
  });

  it("retrieves persisted investigation history after authentication", async () => {
    renderExplorer();

    await connectOperator();

    expect(
      await screen.findByRole("table", {
        name: "Investigation history",
      }),
    ).toBeInTheDocument();

    expect(listInvestigationsMock).toHaveBeenCalledWith(
      validToken,
      {
        limit: 20,
        offset: 0,
      },
      expect.any(AbortSignal),
    );

    expect(screen.getByText("Showing 1–3")).toBeInTheDocument();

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

  it("displays investigation summaries and links to persisted results", async () => {
    renderExplorer();

    await connectOperator();

    const table = await screen.findByRole("table", {
      name: "Investigation history",
    });

    for (const investigation of investigations) {
      const row = within(table).getByRole("row", {
        name: new RegExp(investigation.incident_title),
      });

      expect(
        within(row).getByText(investigation.incident_title),
      ).toBeInTheDocument();

      expect(
        within(row).getByText(investigation.service_name),
      ).toBeInTheDocument();

      expect(
        within(row).getByText(investigation.model_name),
      ).toBeInTheDocument();

      expect(
        within(row).getByText("2026-12-08 06:11:00 UTC"),
      ).toBeInTheDocument();

      expect(
        within(row).getByRole("link", {
          name: "View investigation",
        }),
      ).toHaveAttribute("href", `/investigations/${investigation.id}`);
    }

    expect(within(table).getByText("Completed")).toBeInTheDocument();

    expect(
      within(table).getByText("Insufficient evidence"),
    ).toBeInTheDocument();

    expect(within(table).getByText("Failed")).toBeInTheDocument();
  });

  it.each([
    ["completed", completed],
    ["insufficient_evidence", insufficient],
    ["failed", failed],
  ] as const)(
    "filters investigation outcomes by %s",
    async (status, expected) => {
      renderExplorer();

      const user = await connectOperator();

      await screen.findByRole("table", {
        name: "Investigation history",
      });

      await user.selectOptions(screen.getByLabelText("Outcome"), status);

      await waitFor(() => {
        expect(listInvestigationsMock).toHaveBeenLastCalledWith(
          validToken,
          {
            limit: 20,
            offset: 0,
            status,
          },
          expect.any(AbortSignal),
        );
      });

      const table = await screen.findByRole("table", {
        name: "Investigation history",
      });

      expect(
        within(table).getByText(expected.incident_title),
      ).toBeInTheDocument();

      for (const investigation of investigations) {
        if (investigation.id !== expected.id) {
          expect(
            within(table).queryByText(investigation.incident_title),
          ).not.toBeInTheDocument();
        }
      }
    },
  );

  it("restores all investigations after clearing the outcome filter", async () => {
    renderExplorer();

    const user = await connectOperator();

    await screen.findByRole("table", {
      name: "Investigation history",
    });

    const outcome = screen.getByLabelText("Outcome");

    await user.selectOptions(outcome, "failed");

    await screen.findByText("Showing 1–1");

    await user.selectOptions(outcome, "all");

    await screen.findByText("Showing 1–3");

    expect(listInvestigationsMock).toHaveBeenLastCalledWith(
      validToken,
      {
        limit: 20,
        offset: 0,
      },
      expect.any(AbortSignal),
    );
  });

  it("displays an empty investigation history", async () => {
    listInvestigationsMock.mockResolvedValue({
      items: [],
      limit: 20,
      offset: 0,
    });

    renderExplorer();

    await connectOperator();

    expect(
      await screen.findByText("No investigations found."),
    ).toBeInTheDocument();

    expect(screen.getByText("Showing 0")).toBeInTheDocument();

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

  it("displays a loading state while retrieving investigation history", async () => {
    let resolveHistory!: (value: InvestigationListResponse) => void;

    const pendingHistory = new Promise<InvestigationListResponse>((resolve) => {
      resolveHistory = resolve;
    });

    listInvestigationsMock.mockReturnValue(pendingHistory);

    renderExplorer();

    await connectOperator();

    expect(
      await screen.findByText("Loading investigation history..."),
    ).toBeInTheDocument();

    expect(
      screen.queryByText(completed.incident_title),
    ).not.toBeInTheDocument();

    await act(async () => {
      resolveHistory({
        items: investigations,
        limit: 20,
        offset: 0,
      });
    });

    expect(
      await screen.findByRole("table", {
        name: "Investigation history",
      }),
    ).toBeInTheDocument();
  });

  it.each([
    new ApiError("http_error", 503),
    new Error("Sensitive internal information"),
  ])("sanitizes retrieval failures and allows retrying: %s", async (error) => {
    listInvestigationsMock.mockRejectedValueOnce(error);

    renderExplorer();

    const user = await connectOperator();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unable to load investigation history.",
    );

    expect(
      screen.queryByText("Sensitive internal information"),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("button", {
        name: "Retry",
      }),
    );

    expect(
      await screen.findByRole("table", {
        name: "Investigation history",
      }),
    ).toBeInTheDocument();

    expect(listInvestigationsMock).toHaveBeenCalledTimes(2);
  });

  it("refreshes persisted investigation history", async () => {
    renderExplorer();

    const user = await connectOperator();

    await screen.findByRole("table", {
      name: "Investigation history",
    });

    listInvestigationsMock.mockResolvedValueOnce({
      items: [completed],
      limit: 20,
      offset: 0,
    });

    await user.click(
      screen.getByRole("button", {
        name: "Refresh",
      }),
    );

    expect(await screen.findByText("Showing 1–1")).toBeInTheDocument();

    expect(screen.queryByText(failed.incident_title)).not.toBeInTheDocument();

    expect(listInvestigationsMock).toHaveBeenCalledTimes(2);
  });

  it("retrieves subsequent pages and returns to previous pages", async () => {
    const fullPage = createFullPage();

    listInvestigationsMock.mockImplementation(async (_token, filters = {}) => ({
      items: filters.offset === 20 ? [failed] : fullPage,
      limit: filters.limit ?? 20,
      offset: filters.offset ?? 0,
    }));

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Showing 1–20");

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    expect(await screen.findByText("Showing 21–21")).toBeInTheDocument();

    expect(listInvestigationsMock).toHaveBeenLastCalledWith(
      validToken,
      {
        limit: 20,
        offset: 20,
      },
      expect.any(AbortSignal),
    );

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

    expect(await screen.findByText("Showing 1–20")).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Previous page",
      }),
    ).toBeDisabled();
  });

  it("resets pagination when the outcome filter changes", async () => {
    listInvestigationsMock.mockImplementation(async (_token, filters = {}) => ({
      items: filters.status === "failed" ? [failed] : createFullPage(),
      limit: filters.limit ?? 20,
      offset: filters.offset ?? 0,
    }));

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Showing 1–20");

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    await screen.findByText("Showing 21–40");

    await user.selectOptions(screen.getByLabelText("Outcome"), "failed");

    expect(await screen.findByText("Showing 1–1")).toBeInTheDocument();

    expect(listInvestigationsMock).toHaveBeenLastCalledWith(
      validToken,
      {
        status: "failed",
        limit: 20,
        offset: 0,
      },
      expect.any(AbortSignal),
    );
  });

  it("allows returning from an exhausted page", async () => {
    listInvestigationsMock.mockImplementation(async (_token, filters = {}) => ({
      items: filters.offset === 20 ? [] : createFullPage(),
      limit: filters.limit ?? 20,
      offset: filters.offset ?? 0,
    }));

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Showing 1–20");

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    expect(
      await screen.findByText("No investigations found."),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Previous page",
      }),
    ).toBeEnabled();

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

    expect(await screen.findByText("Showing 1–20")).toBeInTheDocument();
  });

  it("invalidates the operator session after an unauthorized history request", async () => {
    listInvestigationsMock.mockRejectedValue(new ApiError("http_error", 401));

    renderExplorer();

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(listInvestigationsMock).toHaveBeenCalledTimes(1);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByRole("table", {
        name: "Investigation history",
      }),
    ).not.toBeInTheDocument();
  });

  it("removes investigation history on operator disconnection", async () => {
    renderExplorer();

    const user = await connectOperator();

    await screen.findByRole("table", {
      name: "Investigation history",
    });

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByText(completed.incident_title),
    ).not.toBeInTheDocument();
  });

  it("cancels pending investigation history retrieval on disconnection", async () => {
    let resolveHistory!: (value: InvestigationListResponse) => void;

    const pendingHistory = new Promise<InvestigationListResponse>((resolve) => {
      resolveHistory = resolve;
    });

    listInvestigationsMock.mockReturnValue(pendingHistory);

    renderExplorer();

    const user = await connectOperator();

    await waitFor(() => {
      expect(listInvestigationsMock).toHaveBeenCalledTimes(1);
    });

    const signal = listInvestigationsMock.mock.calls[0][2];

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolveHistory({
        items: investigations,
        limit: 20,
        offset: 0,
      });

      await pendingHistory;
    });

    expect(
      screen.queryByText(completed.incident_title),
    ).not.toBeInTheDocument();
  });

  it("disables refresh and pagination while refreshing persisted records", async () => {
    const fullPage = createFullPage();

    listInvestigationsMock.mockResolvedValue({
      items: fullPage,
      limit: 20,
      offset: 0,
    });

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Showing 1–20");

    let resolveHistory!: (value: InvestigationListResponse) => void;

    const pendingHistory = new Promise<InvestigationListResponse>((resolve) => {
      resolveHistory = resolve;
    });

    listInvestigationsMock.mockReturnValueOnce(pendingHistory);

    const refreshButton = screen.getByRole("button", {
      name: "Refresh",
    });

    await user.click(refreshButton);

    await waitFor(() => {
      expect(refreshButton).toBeDisabled();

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

    await user.click(refreshButton);

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    expect(listInvestigationsMock).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveHistory({
        items: fullPage,
        limit: 20,
        offset: 0,
      });
    });

    await waitFor(() => {
      expect(refreshButton).toBeEnabled();

      expect(
        screen.getByRole("button", {
          name: "Next page",
        }),
      ).toBeEnabled();
    });

    expect(screen.getByText("Showing 1–20")).toBeInTheDocument();
  });

  describe("Incident-specific investigation history", () => {
    it("retrieves investigation history for the incident specified in the URL", async () => {
      renderExplorer(`/investigations?incident_id=${incidentId}`);

      await connectOperator();

      expect(
        await screen.findByText("Incident-specific history"),
      ).toBeInTheDocument();

      expect(
        await screen.findByRole("table", {
          name: "Investigation history",
        }),
      ).toBeInTheDocument();

      expect(listInvestigationsMock).toHaveBeenCalledWith(
        validToken,
        {
          incident_id: incidentId,
          limit: 20,
          offset: 0,
        },
        expect.any(AbortSignal),
      );

      expect(
        screen.getByRole("link", {
          name: "Clear incident filter",
        }),
      ).toHaveAttribute("href", "/investigations");
    });

    it("preserves the incident filter when filtering investigation outcomes", async () => {
      renderExplorer(`/investigations?incident_id=${incidentId}`);

      const user = await connectOperator();

      await screen.findByRole("table", {
        name: "Investigation history",
      });

      await user.selectOptions(screen.getByLabelText("Outcome"), "failed");

      await screen.findByText("Showing 1–1");

      expect(listInvestigationsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          incident_id: incidentId,
          status: "failed",
          limit: 20,
          offset: 0,
        },
        expect.any(AbortSignal),
      );

      const table = screen.getByRole("table", {
        name: "Investigation history",
      });

      expect(
        within(table).getByText(failed.incident_title),
      ).toBeInTheDocument();

      expect(
        within(table).queryByText(completed.incident_title),
      ).not.toBeInTheDocument();
    });

    it("clears the incident filter and resets pagination and outcome filtering", async () => {
      listInvestigationsMock.mockImplementation(
        async (_token, filters = {}) => ({
          items:
            filters.incident_id === undefined
              ? investigations
              : createFullPage(),
          limit: filters.limit ?? 20,
          offset: filters.offset ?? 0,
        }),
      );

      renderExplorer(`/investigations?incident_id=${incidentId}`);

      const user = await connectOperator();

      await screen.findByText("Showing 1–20");

      await user.selectOptions(screen.getByLabelText("Outcome"), "completed");

      await waitFor(() => {
        expect(listInvestigationsMock).toHaveBeenLastCalledWith(
          validToken,
          {
            incident_id: incidentId,
            status: "completed",
            limit: 20,
            offset: 0,
          },
          expect.any(AbortSignal),
        );
      });

      await user.click(
        screen.getByRole("button", {
          name: "Next page",
        }),
      );

      await screen.findByText("Showing 21–40");

      await user.click(
        screen.getByRole("link", {
          name: "Clear incident filter",
        }),
      );

      expect(await screen.findByText("Showing 1–3")).toBeInTheDocument();

      expect(listInvestigationsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          limit: 20,
          offset: 0,
        },
        expect.any(AbortSignal),
      );

      expect(screen.getByLabelText("Outcome")).toHaveValue("all");

      expect(
        screen.queryByText("Incident-specific history"),
      ).not.toBeInTheDocument();
    });

    it.each(["invalid-uuid", ""])(
      "rejects an invalid incident history filter: %s",
      async (identifier) => {
        renderExplorer(`/investigations?incident_id=${identifier}`);

        await connectOperator();

        expect(await screen.findByRole("alert")).toHaveTextContent(
          "Invalid incident history filter.",
        );

        expect(listInvestigationsMock).not.toHaveBeenCalled();

        expect(
          screen.queryByRole("table", {
            name: "Investigation history",
          }),
        ).not.toBeInTheDocument();

        expect(
          screen.getByRole("link", {
            name: "Clear incident filter",
          }),
        ).toHaveAttribute("href", "/investigations");
      },
    );

    it("preserves incident-specific filtering across pagination", async () => {
      listInvestigationsMock.mockImplementation(
        async (_token, filters = {}) => ({
          items: filters.offset === 20 ? [failed] : createFullPage(),
          limit: filters.limit ?? 20,
          offset: filters.offset ?? 0,
        }),
      );

      renderExplorer(`/investigations?incident_id=${incidentId}`);

      const user = await connectOperator();

      await screen.findByText("Showing 1–20");

      await user.click(
        screen.getByRole("button", {
          name: "Next page",
        }),
      );

      await screen.findByText("Showing 21–21");

      expect(listInvestigationsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          incident_id: incidentId,
          limit: 20,
          offset: 20,
        },
        expect.any(AbortSignal),
      );

      expect(screen.getByText("Incident-specific history")).toBeInTheDocument();
    });
  });

  it("rejects ambiguous incident history filters", async () => {
    renderExplorer(
      `/investigations?incident_id=${incidentId}&incident_id=${failed.id}`,
    );

    await connectOperator();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Invalid incident history filter.",
    );

    expect(listInvestigationsMock).not.toHaveBeenCalled();
  });

  it("normalizes uppercase incident identifiers", async () => {
    renderExplorer(`/investigations?incident_id=${incidentId.toUpperCase()}`);

    await connectOperator();

    await screen.findByRole("table", {
      name: "Investigation history",
    });

    expect(listInvestigationsMock).toHaveBeenCalledWith(
      validToken,
      {
        incident_id: incidentId,
        limit: 20,
        offset: 0,
      },
      expect.any(AbortSignal),
    );

    expect(
      screen.getByRole("link", {
        name: "Back to incident",
      }),
    ).toHaveAttribute("href", `/incidents/${incidentId}`);
  });
});
