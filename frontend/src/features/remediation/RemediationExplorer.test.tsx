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
import {
  listIncidents,
  listRemediationAttempts,
} from "../../lib/api/endpoints";
import type {
  RemediationListResponse,
  RemediationSummary,
} from "../../lib/api/schemas";

vi.mock("../../lib/api/endpoints", () => ({
  listIncidents: vi.fn(),
  listRemediationAttempts: vi.fn(),
}));

const listIncidentsMock = vi.mocked(listIncidents);

const listRemediationAttemptsMock = vi.mocked(listRemediationAttempts);

const validToken = "a".repeat(64);

const planned = {
  id: "7c83da31-5f1c-4c12-a2c8-712ae2983bcd",
  investigation_id: "4a57e644-73de-40d4-9946-d3be5d7af6f0",
  incident_id: "2dc97bf6-a65f-47c5-a967-5d51a05a0a11",
  incident_title: "Elevated HTTP error rate",
  service_name: "demo-api",
  model_name: "openai/gpt-oss-20b",
  status: "planned",
  risk_level: "medium",
  changes_state: true,
  requires_approval: true,
  created_at: "2026-12-09T04:55:00Z",
} satisfies RemediationSummary;

const diagnostic = {
  ...planned,
  id: "8c83da31-5f1c-4c12-a2c8-712ae2983bcd",
  incident_title: "High response latency",
  risk_level: "low",
  changes_state: false,
  requires_approval: false,
} satisfies RemediationSummary;

const abstained = {
  ...planned,
  id: "9c83da31-5f1c-4c12-a2c8-712ae2983bcd",
  incident_title: "Insufficient telemetry",
  status: "abstained",
  risk_level: null,
  changes_state: null,
  requires_approval: null,
} satisfies RemediationSummary;

const failed = {
  ...abstained,
  id: "ac83da31-5f1c-4c12-a2c8-712ae2983bcd",
  incident_title: "Service unavailable",
  status: "failed",
} satisfies RemediationSummary;

const attempts: RemediationSummary[] = [planned, diagnostic, abstained, failed];

function renderExplorer(path = "/remediation") {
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

function createFullPage(): RemediationSummary[] {
  return Array.from({ length: 20 }, (_, index) => ({
    ...planned,
    id: `10000000-0000-4000-8000-${String(index + 1).padStart(12, "0")}`,
    incident_title: `Remediation ${index + 1}`,
  }));
}

beforeEach(() => {
  listIncidentsMock.mockReset();
  listRemediationAttemptsMock.mockReset();

  listIncidentsMock.mockResolvedValue({
    items: [],
    limit: 1,
    offset: 0,
  });

  listRemediationAttemptsMock.mockImplementation(
    async (_token, filters = {}) => ({
      items: attempts.filter(
        (attempt) =>
          (filters.status === undefined || attempt.status === filters.status) &&
          (filters.investigation_id === undefined ||
            attempt.investigation_id === filters.investigation_id),
      ),
      limit: filters.limit ?? 20,
      offset: filters.offset ?? 0,
    }),
  );
});

afterEach(cleanup);

describe("Remediation Explorer", () => {
  it("protects remediation history while disconnected", () => {
    renderExplorer();

    expect(
      screen.getByRole("heading", {
        name: "Remediation",
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Connect an operator session to access this workspace."),
    ).toBeInTheDocument();

    expect(listRemediationAttemptsMock).not.toHaveBeenCalled();

    expect(screen.queryByText(planned.incident_title)).not.toBeInTheDocument();
  });

  it("retrieves persisted remediation history after authentication", async () => {
    renderExplorer();

    await connectOperator();

    expect(
      await screen.findByRole("table", {
        name: "Remediation history",
      }),
    ).toBeInTheDocument();

    expect(listRemediationAttemptsMock).toHaveBeenCalledWith(
      validToken,
      {
        limit: 20,
        offset: 0,
      },
      expect.any(AbortSignal),
    );

    expect(screen.getByText("Showing 1–4")).toBeInTheDocument();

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

  it("displays planning outcomes, classifications and persisted result links", async () => {
    renderExplorer();

    await connectOperator();

    const table = await screen.findByRole("table", {
      name: "Remediation history",
    });

    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((heading) => heading.textContent?.trim()),
    ).toEqual([
      "Incident",
      "Outcome",
      "Risk",
      "State change",
      "Approval requirement",
      "Created at",
    ]);

    for (const attempt of attempts) {
      const row = within(table).getByRole("row", {
        name: new RegExp(attempt.incident_title),
      });

      expect(within(row).getByText(attempt.incident_title)).toBeInTheDocument();

      expect(within(row).getByText(attempt.service_name)).toBeInTheDocument();

      expect(within(row).getByText(attempt.model_name)).toBeInTheDocument();

      expect(
        within(row).getByText("2026-12-09 04:55:00 UTC"),
      ).toBeInTheDocument();

      const incidentCell = within(row).getAllByRole("cell")[0];

      expect(
        within(incidentCell).getByText(attempt.service_name),
      ).toBeInTheDocument();

      expect(
        within(incidentCell).getByRole("link", {
          name: "View remediation attempt",
        }),
      ).toHaveAttribute("href", `/remediation/${attempt.id}`);
    }

    const stateChangingRow = within(table).getByRole("row", {
      name: new RegExp(planned.incident_title),
    });

    expect(within(stateChangingRow).getByText("Planned")).toBeInTheDocument();

    expect(within(stateChangingRow).getByText("Medium")).toBeInTheDocument();

    expect(within(stateChangingRow).getByText("Yes")).toBeInTheDocument();

    expect(within(stateChangingRow).getByText("Required")).toBeInTheDocument();

    const diagnosticRow = within(table).getByRole("row", {
      name: new RegExp(diagnostic.incident_title),
    });

    expect(within(diagnosticRow).getByText("Low")).toBeInTheDocument();

    expect(within(diagnosticRow).getByText("No")).toBeInTheDocument();

    expect(within(diagnosticRow).getByText("Not required")).toBeInTheDocument();

    for (const attempt of [abstained, failed]) {
      const row = within(table).getByRole("row", {
        name: new RegExp(attempt.incident_title),
      });

      expect(
        within(row).getByText(
          attempt.status === "abstained" ? "Abstained" : "Failed",
        ),
      ).toBeInTheDocument();

      expect(within(row).getAllByText("Unavailable")).toHaveLength(3);
    }

    expect(within(table).queryByText("Approved")).not.toBeInTheDocument();

    expect(within(table).queryByText("Executed")).not.toBeInTheDocument();

    expect(
      screen.queryByRole("button", {
        name: /approve|reject|execute/i,
      }),
    ).not.toBeInTheDocument();
  });

  it.each(["planned", "abstained", "failed"] as const)(
    "filters remediation outcomes by %s",
    async (status) => {
      renderExplorer();

      const user = await connectOperator();

      await screen.findByRole("table", {
        name: "Remediation history",
      });

      await user.selectOptions(screen.getByLabelText("Outcome"), status);

      await waitFor(() => {
        expect(listRemediationAttemptsMock).toHaveBeenLastCalledWith(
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
        name: "Remediation history",
      });

      for (const attempt of attempts) {
        if (attempt.status === status) {
          expect(
            within(table).getByText(attempt.incident_title),
          ).toBeInTheDocument();
        } else {
          expect(
            within(table).queryByText(attempt.incident_title),
          ).not.toBeInTheDocument();
        }
      }
    },
  );

  it("restores all attempts after clearing the outcome filter", async () => {
    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Showing 1–4");

    const outcome = screen.getByLabelText("Outcome");

    await user.selectOptions(outcome, "failed");

    await screen.findByText("Showing 1–1");

    await user.selectOptions(outcome, "all");

    await screen.findByText("Showing 1–4");

    expect(listRemediationAttemptsMock).toHaveBeenLastCalledWith(
      validToken,
      {
        limit: 20,
        offset: 0,
      },
      expect.any(AbortSignal),
    );
  });

  it("displays an empty remediation history", async () => {
    listRemediationAttemptsMock.mockResolvedValue({
      items: [],
      limit: 20,
      offset: 0,
    });

    renderExplorer();

    await connectOperator();

    expect(
      await screen.findByText("No remediation attempts found."),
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

  it("displays a loading state during history retrieval", async () => {
    let resolveHistory!: (value: RemediationListResponse) => void;

    const pendingHistory = new Promise<RemediationListResponse>((resolve) => {
      resolveHistory = resolve;
    });

    listRemediationAttemptsMock.mockReturnValue(pendingHistory);

    renderExplorer();

    await connectOperator();

    expect(
      await screen.findByText("Loading remediation history..."),
    ).toBeInTheDocument();

    expect(screen.queryByText(planned.incident_title)).not.toBeInTheDocument();

    await act(async () => {
      resolveHistory({
        items: attempts,
        limit: 20,
        offset: 0,
      });

      await pendingHistory;
    });

    expect(
      await screen.findByRole("table", {
        name: "Remediation history",
      }),
    ).toBeInTheDocument();
  });

  it.each([
    new ApiError("http_error", 503),
    new Error("Sensitive internal information"),
  ])(
    "sanitizes retrieval failures and permits read-only retries: %s",
    async (error) => {
      listRemediationAttemptsMock.mockRejectedValueOnce(error);

      renderExplorer();

      const user = await connectOperator();

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Unable to load remediation history.",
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
          name: "Remediation history",
        }),
      ).toBeInTheDocument();

      expect(listRemediationAttemptsMock).toHaveBeenCalledTimes(2);
    },
  );

  it("refreshes persisted remediation history", async () => {
    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Showing 1–4");

    listRemediationAttemptsMock.mockResolvedValueOnce({
      items: [planned],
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

    expect(listRemediationAttemptsMock).toHaveBeenCalledTimes(2);
  });

  it("retrieves subsequent pages and returns to previous pages", async () => {
    const fullPage = createFullPage();

    listRemediationAttemptsMock.mockImplementation(
      async (_token, filters = {}) => ({
        items: filters.offset === 20 ? [failed] : fullPage,
        limit: filters.limit ?? 20,
        offset: filters.offset ?? 0,
      }),
    );

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Showing 1–20");

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    expect(await screen.findByText("Showing 21–21")).toBeInTheDocument();

    expect(listRemediationAttemptsMock).toHaveBeenLastCalledWith(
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
    listRemediationAttemptsMock.mockImplementation(
      async (_token, filters = {}) => ({
        items: filters.status === "failed" ? [failed] : createFullPage(),
        limit: filters.limit ?? 20,
        offset: filters.offset ?? 0,
      }),
    );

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

    expect(listRemediationAttemptsMock).toHaveBeenLastCalledWith(
      validToken,
      {
        limit: 20,
        offset: 0,
        status: "failed",
      },
      expect.any(AbortSignal),
    );
  });

  it("allows returning from an exhausted page", async () => {
    listRemediationAttemptsMock.mockImplementation(
      async (_token, filters = {}) => ({
        items: filters.offset === 20 ? [] : createFullPage(),
        limit: filters.limit ?? 20,
        offset: filters.offset ?? 0,
      }),
    );

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Showing 1–20");

    await user.click(
      screen.getByRole("button", {
        name: "Next page",
      }),
    );

    expect(
      await screen.findByText("No remediation attempts found."),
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

  it("invalidates the session after unauthorized history retrieval", async () => {
    listRemediationAttemptsMock.mockRejectedValue(
      new ApiError("http_error", 401),
    );

    renderExplorer();

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(listRemediationAttemptsMock).toHaveBeenCalledTimes(1);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByRole("table", {
        name: "Remediation history",
      }),
    ).not.toBeInTheDocument();
  });

  it("removes remediation history on operator disconnection", async () => {
    renderExplorer();

    const user = await connectOperator();

    await screen.findByRole("table", {
      name: "Remediation history",
    });

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(planned.incident_title)).not.toBeInTheDocument();
  });

  it("cancels pending history retrieval on disconnection", async () => {
    let resolveHistory!: (value: RemediationListResponse) => void;

    const pendingHistory = new Promise<RemediationListResponse>((resolve) => {
      resolveHistory = resolve;
    });

    listRemediationAttemptsMock.mockReturnValue(pendingHistory);

    renderExplorer();

    const user = await connectOperator();

    await waitFor(() => {
      expect(listRemediationAttemptsMock).toHaveBeenCalledTimes(1);
    });

    const signal = listRemediationAttemptsMock.mock.calls[0][2];

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolveHistory({
        items: attempts,
        limit: 20,
        offset: 0,
      });

      await pendingHistory;
    });

    expect(screen.queryByText(planned.incident_title)).not.toBeInTheDocument();
  });

  it("disables refresh and pagination during an active refresh", async () => {
    const fullPage = createFullPage();

    listRemediationAttemptsMock.mockResolvedValue({
      items: fullPage,
      limit: 20,
      offset: 0,
    });

    renderExplorer();

    const user = await connectOperator();

    await screen.findByText("Showing 1–20");

    let resolveHistory!: (value: RemediationListResponse) => void;

    const pendingHistory = new Promise<RemediationListResponse>((resolve) => {
      resolveHistory = resolve;
    });

    listRemediationAttemptsMock.mockReturnValueOnce(pendingHistory);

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

    expect(listRemediationAttemptsMock).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveHistory({
        items: fullPage,
        limit: 20,
        offset: 0,
      });

      await pendingHistory;
    });

    await waitFor(() => {
      expect(refreshButton).toBeEnabled();

      expect(
        screen.getByRole("button", {
          name: "Next page",
        }),
      ).toBeEnabled();
    });
  });

  describe("Investigation-specific remediation history", () => {
    const investigationId = planned.investigation_id;

    it.each([investigationId, investigationId.toUpperCase()])(
      "retrieves history for a valid investigation identifier: %s",
      async (identifier) => {
        renderExplorer(`/remediation?investigation_id=${identifier}`);

        await connectOperator();

        expect(
          await screen.findByRole("region", {
            name: "Investigation-specific history",
          }),
        ).toBeInTheDocument();

        expect(screen.getByText(investigationId)).toBeInTheDocument();

        expect(
          await screen.findByRole("table", {
            name: "Remediation history",
          }),
        ).toBeInTheDocument();

        expect(listRemediationAttemptsMock).toHaveBeenCalledWith(
          validToken,
          {
            investigation_id: investigationId,
            limit: 20,
            offset: 0,
          },
          expect.any(AbortSignal),
        );

        expect(
          screen.getByRole("link", {
            name: "Back to investigation",
          }),
        ).toHaveAttribute("href", `/investigations/${investigationId}`);

        expect(
          screen.getByRole("link", {
            name: "Clear investigation filter",
          }),
        ).toHaveAttribute("href", "/remediation");

        expect(
          screen.getAllByRole("table", {
            name: "Remediation history",
          }),
        ).toHaveLength(1);
      },
    );

    it.each([
      "investigation_id=invalid-uuid",
      "investigation_id=",
      `investigation_id=${investigationId}&investigation_id=${investigationId}`,
    ])("rejects invalid investigation history filters: %s", async (query) => {
      renderExplorer(`/remediation?${query}`);

      await connectOperator();

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Invalid investigation history filter.",
      );

      expect(listRemediationAttemptsMock).not.toHaveBeenCalled();

      expect(
        screen.queryByRole("table", {
          name: "Remediation history",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.getByRole("link", {
          name: "Clear investigation filter",
        }),
      ).toHaveAttribute("href", "/remediation");
    });

    it("clears the investigation filter and restores global history", async () => {
      renderExplorer(`/remediation?investigation_id=${investigationId}`);

      const user = await connectOperator();

      await screen.findByText("Showing 1–4");

      await user.selectOptions(screen.getByLabelText("Outcome"), "failed");

      await screen.findByText("Showing 1–1");

      expect(listRemediationAttemptsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          investigation_id: investigationId,
          status: "failed",
          limit: 20,
          offset: 0,
        },
        expect.any(AbortSignal),
      );

      await user.click(
        screen.getByRole("link", {
          name: "Clear investigation filter",
        }),
      );

      expect(await screen.findByText("Showing 1–4")).toBeInTheDocument();

      expect(screen.getByLabelText("Outcome")).toHaveValue("all");

      expect(
        screen.queryByRole("region", {
          name: "Investigation-specific history",
        }),
      ).not.toBeInTheDocument();

      expect(listRemediationAttemptsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          limit: 20,
          offset: 0,
        },
        expect.any(AbortSignal),
      );

      expect(screen.getByText("Connected")).toBeInTheDocument();
    });

    it("preserves investigation filtering during pagination and resets pagination when the filter is cleared", async () => {
      const fullPage = createFullPage();

      listRemediationAttemptsMock.mockImplementation(
        async (_token, filters = {}) => ({
          items:
            filters.investigation_id === undefined
              ? attempts
              : filters.offset === 20
                ? [failed]
                : fullPage,
          limit: filters.limit ?? 20,
          offset: filters.offset ?? 0,
        }),
      );

      renderExplorer(`/remediation?investigation_id=${investigationId}`);

      const user = await connectOperator();

      await screen.findByText("Showing 1–20");

      await user.click(
        screen.getByRole("button", {
          name: "Next page",
        }),
      );

      expect(await screen.findByText("Showing 21–21")).toBeInTheDocument();

      expect(listRemediationAttemptsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          investigation_id: investigationId,
          limit: 20,
          offset: 20,
        },
        expect.any(AbortSignal),
      );

      await user.click(
        screen.getByRole("link", {
          name: "Clear investigation filter",
        }),
      );

      expect(await screen.findByText("Showing 1–4")).toBeInTheDocument();

      expect(
        screen.getByRole("button", {
          name: "Previous page",
        }),
      ).toBeDisabled();

      expect(listRemediationAttemptsMock).toHaveBeenLastCalledWith(
        validToken,
        {
          limit: 20,
          offset: 0,
        },
        expect.any(AbortSignal),
      );
    });
  });
});
