import "@testing-library/jest-dom/vitest";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../../App";
import { ApiError } from "../../lib/api/client";
import {
  createInvestigation,
  getIncident,
  listIncidents,
  listInvestigations,
} from "../../lib/api/endpoints";
import type { Incident } from "../../lib/api/schemas";

vi.mock("../../lib/api/endpoints", () => ({
  createInvestigation: vi.fn(),
  getIncident: vi.fn(),
  listIncidents: vi.fn(),
  listInvestigations: vi.fn(),
}));

const createInvestigationMock = vi.mocked(createInvestigation);
const listInvestigationsMock = vi.mocked(listInvestigations);

const investigationId = "b83dca31-5f1c-4c12-a2c8-712ae2983bcd";

const getIncidentMock = vi.mocked(getIncident);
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
  first_observed_at: "2026-12-08T05:00:00Z",
  last_observed_at: "2026-12-08T05:05:00Z",
  created_at: "2026-12-08T05:00:00Z",
};

function renderDetail(incidentId = incident.id) {
  return render(
    <MemoryRouter initialEntries={[`/incidents/${incidentId}`]}>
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

beforeEach(() => {
  getIncidentMock.mockReset();
  listIncidentsMock.mockReset();

  getIncidentMock.mockResolvedValue(incident);

  createInvestigationMock.mockReset();

  listInvestigationsMock.mockReset();

  listInvestigationsMock.mockResolvedValue({
    items: [],
    limit: 20,
    offset: 0,
  });

  createInvestigationMock.mockResolvedValue({
    investigation_id: investigationId,
  });

  listIncidentsMock.mockImplementation(async (_token, filters = {}) => ({
    items: filters.limit === 1 ? [] : [incident],
    limit: filters.limit ?? 20,
    offset: filters.offset ?? 0,
  }));
});

afterEach(cleanup);

describe("Incident detail workspace", () => {
  it("protects incident details while disconnected", () => {
    renderDetail();

    expect(
      screen.getByText("Connect an operator session to access this workspace."),
    ).toBeInTheDocument();

    expect(getIncidentMock).not.toHaveBeenCalled();

    expect(screen.queryByText(incident.description)).not.toBeInTheDocument();
  });

  it("retrieves and displays the selected incident", async () => {
    renderDetail();

    await connectOperator();

    expect(
      await screen.findByRole("heading", {
        name: incident.title,
      }),
    ).toBeInTheDocument();

    expect(screen.getByText(incident.description)).toBeInTheDocument();

    expect(screen.getByText(incident.service_name)).toBeInTheDocument();

    expect(screen.getByText("Critical")).toBeInTheDocument();

    expect(screen.getByText("Open")).toBeInTheDocument();

    expect(screen.getByText("Elevated error rate")).toBeInTheDocument();

    expect(screen.getByText(incident.id)).toBeInTheDocument();

    expect(screen.getByText("2026-12-08 05:05:00 UTC")).toBeInTheDocument();

    expect(screen.getAllByText("2026-12-08 05:00:00 UTC")).toHaveLength(2);

    expect(getIncidentMock).toHaveBeenCalledWith(
      validToken,
      incident.id,
      expect.any(AbortSignal),
    );
  });

  it("handles incidents without observation metadata", async () => {
    getIncidentMock.mockResolvedValue({
      ...incident,
      incident_kind: null,
      first_observed_at: null,
      last_observed_at: null,
    });

    renderDetail();

    await connectOperator();

    await screen.findByRole("heading", {
      name: incident.title,
    });

    expect(screen.getByText("Not classified")).toBeInTheDocument();

    expect(screen.getAllByText("Not recorded")).toHaveLength(2);

    expect(screen.getByText("2026-12-08 05:00:00 UTC")).toBeInTheDocument();
  });

  it("rejects malformed incident identifiers without requesting incident data", async () => {
    renderDetail("invalid-incident-id");

    await connectOperator();

    expect(
      await screen.findByText("Invalid incident identifier."),
    ).toBeInTheDocument();

    expect(getIncidentMock).not.toHaveBeenCalled();
  });

  it("displays a loading state until the incident is retrieved", async () => {
    let resolveIncident!: (value: Incident) => void;

    const pendingIncident = new Promise<Incident>((resolve) => {
      resolveIncident = resolve;
    });

    getIncidentMock.mockReturnValue(pendingIncident);

    renderDetail();

    await connectOperator();

    expect(
      await screen.findByText("Loading incident details..."),
    ).toBeInTheDocument();

    expect(screen.queryByText(incident.description)).not.toBeInTheDocument();

    await act(async () => {
      resolveIncident(incident);
    });

    expect(
      await screen.findByRole("heading", {
        name: incident.title,
      }),
    ).toBeInTheDocument();
  });

  it("displays a specific not-found state for missing incidents", async () => {
    getIncidentMock.mockRejectedValue(new ApiError("http_error", 404));

    renderDetail();

    await connectOperator();

    expect(await screen.findByText("Incident not found.")).toBeInTheDocument();

    expect(
      screen.getByRole("link", {
        name: "Back to incidents",
      }),
    ).toHaveAttribute("href", "/incidents");

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("handles retrieval failures and supports retrying", async () => {
    getIncidentMock.mockRejectedValueOnce(new ApiError("http_error", 503));

    renderDetail();

    const user = await connectOperator();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unable to load incident details.",
    );

    await user.click(
      screen.getByRole("button", {
        name: "Retry",
      }),
    );

    expect(
      await screen.findByRole("heading", {
        name: incident.title,
      }),
    ).toBeInTheDocument();

    expect(getIncidentMock).toHaveBeenCalledTimes(2);
  });

  it("invalidates the operator session after a 401 response", async () => {
    getIncidentMock.mockRejectedValue(new ApiError("http_error", 401));

    renderDetail();

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(getIncidentMock).toHaveBeenCalledTimes(1);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(incident.description)).not.toBeInTheDocument();
  });

  it("removes incident details after disconnection", async () => {
    renderDetail();

    const user = await connectOperator();

    await screen.findByText(incident.description);

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(screen.queryByText(incident.description)).not.toBeInTheDocument();

    expect(screen.queryByText(incident.id)).not.toBeInTheDocument();
  });

  it("cancels pending detail requests after disconnection", async () => {
    let resolveIncident!: (value: Incident) => void;

    const pendingIncident = new Promise<Incident>((resolve) => {
      resolveIncident = resolve;
    });

    getIncidentMock.mockReturnValue(pendingIncident);

    renderDetail();

    const user = await connectOperator();

    await waitFor(() => {
      expect(getIncidentMock).toHaveBeenCalledTimes(1);
    });

    const signal = getIncidentMock.mock.calls[0][2];

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolveIncident(incident);
      await pendingIncident;
    });

    expect(screen.queryByText(incident.description)).not.toBeInTheDocument();

    expect(screen.getByText("Not connected")).toBeInTheDocument();
  });

  it("returns to the incident explorer while preserving authentication", async () => {
    renderDetail();

    const user = await connectOperator();

    await screen.findByRole("heading", {
      name: incident.title,
    });

    await user.click(
      screen.getByRole("link", {
        name: "Back to incidents",
      }),
    );

    expect(
      await screen.findByRole("heading", {
        name: "Incidents",
      }),
    ).toBeInTheDocument();

    expect(
      await screen.findByRole("table", {
        name: "Operational incidents",
      }),
    ).toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("sanitizes unexpected incident retrieval errors", async () => {
    getIncidentMock.mockRejectedValue(new Error("Sensitive internal failure"));

    renderDetail();

    await connectOperator();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unable to load incident details.",
    );

    expect(
      screen.queryByText("Sensitive internal failure"),
    ).not.toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Retry",
      }),
    ).toBeEnabled();
  });

  it("opens incident details from the explorer without reconnecting", async () => {
    render(
      <MemoryRouter initialEntries={["/incidents"]}>
        <App />
      </MemoryRouter>,
    );

    const user = await connectOperator();

    await user.click(
      await screen.findByRole("link", {
        name: incident.title,
      }),
    );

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

    expect(listIncidentsMock).toHaveBeenCalledTimes(2);
  });

  describe("AI investigation initiation", () => {
    it("does not initiate an investigation automatically", async () => {
      renderDetail();

      await connectOperator();

      await screen.findByRole("heading", {
        name: incident.title,
      });

      expect(
        screen.getByRole("button", {
          name: "Start investigation",
        }),
      ).toBeEnabled();

      expect(createInvestigationMock).not.toHaveBeenCalled();
    });

    it("creates an investigation after explicit operator initiation", async () => {
      renderDetail();

      const user = await connectOperator();

      await user.click(
        await screen.findByRole("button", {
          name: "Start investigation",
        }),
      );

      expect(
        await screen.findByText("Investigation recorded."),
      ).toBeInTheDocument();

      expect(
        screen.getByRole("link", {
          name: "View investigation",
        }),
      ).toHaveAttribute("href", `/investigations/${investigationId}`);

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);

      expect(createInvestigationMock).toHaveBeenCalledWith(
        validToken,
        incident.id,
      );

      expect(screen.getByText("Connected")).toBeInTheDocument();

      expect(
        screen.queryByText("Investigation completed."),
      ).not.toBeInTheDocument();
    });

    it("prevents duplicate submissions while investigation creation is pending", async () => {
      let resolveInvestigation!: (value: { investigation_id: string }) => void;

      const pendingInvestigation = new Promise<{
        investigation_id: string;
      }>((resolve) => {
        resolveInvestigation = resolve;
      });

      createInvestigationMock.mockReturnValue(pendingInvestigation);

      renderDetail();

      const user = await connectOperator();

      const startButton = await screen.findByRole("button", {
        name: "Start investigation",
      });

      await user.click(startButton);

      expect(
        await screen.findByText("Investigation in progress..."),
      ).toBeInTheDocument();

      expect(startButton).toBeDisabled();

      await user.click(startButton);

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);

      await act(async () => {
        resolveInvestigation({
          investigation_id: investigationId,
        });
      });

      expect(
        await screen.findByText("Investigation recorded."),
      ).toBeInTheDocument();
    });

    it("preserves a pending investigation across workspace navigation", async () => {
      let resolveInvestigation!: (value: { investigation_id: string }) => void;

      const pendingInvestigation = new Promise<{
        investigation_id: string;
      }>((resolve) => {
        resolveInvestigation = resolve;
      });

      createInvestigationMock.mockReturnValue(pendingInvestigation);

      renderDetail();

      const user = await connectOperator();

      await user.click(
        await screen.findByRole("button", {
          name: "Start investigation",
        }),
      );

      await screen.findByText("Investigation in progress...");

      await user.click(
        screen.getByRole("link", {
          name: "Back to incidents",
        }),
      );

      await user.click(
        await screen.findByRole("link", {
          name: incident.title,
        }),
      );

      expect(
        await screen.findByText("Investigation in progress..."),
      ).toBeInTheDocument();

      expect(
        screen.getByRole("button", {
          name: "Start investigation",
        }),
      ).toBeDisabled();

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);

      await act(async () => {
        resolveInvestigation({
          investigation_id: investigationId,
        });
      });

      expect(
        await screen.findByRole("link", {
          name: "View investigation",
        }),
      ).toHaveAttribute("href", `/investigations/${investigationId}`);
    });

    it("does not allow investigation of an incident without required observation metadata", async () => {
      getIncidentMock.mockResolvedValue({
        ...incident,
        incident_kind: null,
        first_observed_at: null,
        last_observed_at: null,
      });

      renderDetail();

      const user = await connectOperator();

      const startButton = await screen.findByRole("button", {
        name: "Start investigation",
      });

      expect(startButton).toBeDisabled();

      expect(
        screen.getByText(
          "Required incident observation metadata is unavailable.",
        ),
      ).toBeInTheDocument();

      await user.click(startButton);

      expect(createInvestigationMock).not.toHaveBeenCalled();
    });

    it.each([
      new ApiError("network_error"),
      new ApiError("invalid_response"),
      new ApiError("http_error", 503),
      new Error("Sensitive internal failure"),
    ])(
      "blocks repeated creation after an uncertain outcome: %s",
      async (error) => {
        createInvestigationMock.mockRejectedValueOnce(error);

        renderDetail();

        const user = await connectOperator();

        await user.click(
          await screen.findByRole("button", {
            name: "Start investigation",
          }),
        );

        expect(await screen.findByRole("alert")).toHaveTextContent(
          "Investigation creation could not be confirmed.",
        );

        const startButton = screen.getByRole("button", {
          name: "Start investigation",
        });

        expect(startButton).toBeDisabled();

        await user.click(startButton);

        expect(createInvestigationMock).toHaveBeenCalledTimes(1);

        expect(
          screen.queryByText("Sensitive internal failure"),
        ).not.toBeInTheDocument();

        expect(screen.getByText("Connected")).toBeInTheDocument();
      },
    );

    it("displays a definitive investigation eligibility rejection", async () => {
      createInvestigationMock.mockRejectedValueOnce(
        new ApiError("http_error", 409),
      );

      renderDetail();

      const user = await connectOperator();

      await user.click(
        await screen.findByRole("button", {
          name: "Start investigation",
        }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Incident is not eligible for investigation.",
      );

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);

      expect(screen.getByText("Connected")).toBeInTheDocument();

      expect(
        screen.queryByRole("link", {
          name: "View investigation",
        }),
      ).not.toBeInTheDocument();
    });

    it("invalidates the operator session when investigation creation returns 401", async () => {
      createInvestigationMock.mockRejectedValueOnce(
        new ApiError("http_error", 401),
      );

      renderDetail();

      const user = await connectOperator();

      await user.click(
        await screen.findByRole("button", {
          name: "Start investigation",
        }),
      );

      expect(await screen.findByText("Not connected")).toBeInTheDocument();

      expect(
        screen.queryByRole("button", {
          name: "Start investigation",
        }),
      ).not.toBeInTheDocument();

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);
    });

    it("does not expose a late investigation response after disconnection", async () => {
      let resolveInvestigation!: (value: { investigation_id: string }) => void;

      const pendingInvestigation = new Promise<{
        investigation_id: string;
      }>((resolve) => {
        resolveInvestigation = resolve;
      });

      createInvestigationMock.mockReturnValue(pendingInvestigation);

      renderDetail();

      const user = await connectOperator();

      await user.click(
        await screen.findByRole("button", {
          name: "Start investigation",
        }),
      );

      await screen.findByText("Investigation in progress...");

      await user.click(
        screen.getByRole("button", {
          name: "Disconnect",
        }),
      );

      await act(async () => {
        resolveInvestigation({
          investigation_id: investigationId,
        });

        await pendingInvestigation;
      });

      expect(screen.getByText("Not connected")).toBeInTheDocument();

      expect(
        screen.queryByRole("link", {
          name: "View investigation",
        }),
      ).not.toBeInTheDocument();

      expect(
        screen.queryByText("Investigation recorded."),
      ).not.toBeInTheDocument();

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);
    });

    it("prevents repeated synchronous investigation submissions", async () => {
      renderDetail();

      await connectOperator();

      const startButton = await screen.findByRole("button", {
        name: "Start investigation",
      });

      await act(async () => {
        startButton.click();
        startButton.click();
      });

      expect(
        await screen.findByText("Investigation recorded."),
      ).toBeInTheDocument();

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);
    });

    it("preserves recorded investigation state and allows another investigation across navigation", async () => {
      const nextInvestigationId = "c83dca31-5f1c-4c12-a2c8-712ae2983bcd";

      createInvestigationMock
        .mockResolvedValueOnce({
          investigation_id: investigationId,
        })
        .mockResolvedValueOnce({
          investigation_id: nextInvestigationId,
        });

      renderDetail();

      const user = await connectOperator();

      await user.click(
        await screen.findByRole("button", {
          name: "Start investigation",
        }),
      );

      await screen.findByText("Investigation recorded.");

      await user.click(
        screen.getByRole("link", {
          name: "Back to incidents",
        }),
      );

      await user.click(
        await screen.findByRole("link", {
          name: incident.title,
        }),
      );

      expect(
        await screen.findByRole("link", {
          name: "View investigation",
        }),
      ).toHaveAttribute("href", `/investigations/${investigationId}`);

      const runAgainButton = screen.getByRole("button", {
        name: "Run new investigation",
      });

      expect(runAgainButton).toBeEnabled();

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);

      await user.click(runAgainButton);

      await waitFor(() => {
        expect(
          screen.getByRole("link", {
            name: "View investigation",
          }),
        ).toHaveAttribute("href", `/investigations/${nextInvestigationId}`);
      });

      expect(createInvestigationMock).toHaveBeenCalledTimes(2);

      expect(createInvestigationMock).toHaveBeenLastCalledWith(
        validToken,
        incident.id,
      );
    });

    it("preserves uncertain investigation outcomes across navigation", async () => {
      createInvestigationMock.mockRejectedValueOnce(
        new ApiError("network_error"),
      );

      renderDetail();

      const user = await connectOperator();

      await user.click(
        await screen.findByRole("button", {
          name: "Start investigation",
        }),
      );

      await screen.findByText("Investigation creation could not be confirmed.");

      await user.click(
        screen.getByRole("link", {
          name: "Back to incidents",
        }),
      );

      await user.click(
        await screen.findByRole("link", {
          name: incident.title,
        }),
      );

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Investigation creation could not be confirmed.",
      );

      expect(
        screen.getByRole("button", {
          name: "Start investigation",
        }),
      ).toBeDisabled();

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);
    });
  });
});

describe("Incident investigation history navigation", () => {
  it("provides access to persisted incident investigation history", async () => {
    renderDetail();

    await connectOperator();

    await screen.findByRole("heading", {
      name: incident.title,
    });

    expect(
      screen.getByRole("link", {
        name: "View incident investigation history",
      }),
    ).toHaveAttribute("href", `/investigations?incident_id=${incident.id}`);

    expect(createInvestigationMock).not.toHaveBeenCalled();
  });

  it("provides access to persisted history after an uncertain investigation creation outcome", async () => {
    createInvestigationMock.mockRejectedValueOnce(
      new ApiError("network_error"),
    );

    renderDetail();

    const user = await connectOperator();

    await user.click(
      await screen.findByRole("button", {
        name: "Start investigation",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Investigation creation could not be confirmed.",
    );

    expect(
      screen.getByRole("link", {
        name: "View incident investigation history",
      }),
    ).toHaveAttribute("href", `/investigations?incident_id=${incident.id}`);

    expect(
      screen.getByRole("button", {
        name: "Start investigation",
      }),
    ).toBeDisabled();

    expect(createInvestigationMock).toHaveBeenCalledTimes(1);
  });
});

describe("Uncertain investigation outcome reconciliation", () => {
  it.each([false, true])(
    "preserves submission protection after reviewing persisted history with existing records: %s",
    async (hasRecords) => {
      createInvestigationMock.mockRejectedValueOnce(
        new ApiError("network_error"),
      );

      listInvestigationsMock.mockResolvedValue({
        items: hasRecords
          ? [
              {
                id: investigationId,
                incident_id: incident.id,
                incident_title: incident.title,
                service_name: incident.service_name,
                model_name: "openai/gpt-oss-20b",
                status: "completed",
                created_at: "2026-12-08T06:11:00Z",
              },
            ]
          : [],
        limit: 20,
        offset: 0,
      });

      renderDetail();

      const user = await connectOperator();

      await user.click(
        await screen.findByRole("button", {
          name: "Start investigation",
        }),
      );

      await screen.findByText("Investigation creation could not be confirmed.");

      await user.click(
        screen.getByRole("link", {
          name: "View incident investigation history",
        }),
      );

      const warning = await screen.findByRole("region", {
        name: "Unconfirmed investigation submission",
      });

      expect(warning).toHaveTextContent(
        "The outcome of the previous investigation request is uncertain.",
      );

      expect(warning).toHaveTextContent(
        "History does not establish whether that request completed.",
      );

      expect(warning).toHaveTextContent(
        "Do not submit another investigation until the original request has been verified.",
      );

      if (hasRecords) {
        expect(
          await screen.findByRole("table", {
            name: "Investigation history",
          }),
        ).toBeInTheDocument();
      } else {
        expect(
          await screen.findByText("No investigations found."),
        ).toBeInTheDocument();
      }

      expect(listInvestigationsMock).toHaveBeenCalledWith(
        validToken,
        {
          incident_id: incident.id.toLowerCase(),
          limit: 20,
          offset: 0,
        },
        expect.any(AbortSignal),
      );

      await user.click(
        screen.getByRole("link", {
          name: "Back to incident",
        }),
      );

      expect(
        await screen.findByText(
          "Investigation creation could not be confirmed.",
        ),
      ).toBeInTheDocument();

      const startButton = screen.getByRole("button", {
        name: "Start investigation",
      });

      expect(startButton).toBeDisabled();

      await user.click(startButton);

      expect(createInvestigationMock).toHaveBeenCalledTimes(1);
    },
  );

  it("does not display an uncertain outcome warning after a definitive eligibility rejection", async () => {
    createInvestigationMock.mockRejectedValueOnce(
      new ApiError("http_error", 409),
    );

    renderDetail();

    const user = await connectOperator();

    await user.click(
      await screen.findByRole("button", {
        name: "Start investigation",
      }),
    );

    await screen.findByText("Incident is not eligible for investigation.");

    await user.click(
      screen.getByRole("link", {
        name: "View incident investigation history",
      }),
    );

    await screen.findByText("No investigations found.");

    expect(
      screen.queryByRole("region", {
        name: "Unconfirmed investigation submission",
      }),
    ).not.toBeInTheDocument();

    expect(createInvestigationMock).toHaveBeenCalledTimes(1);
  });

  it("does not display an uncertain outcome warning after confirmed investigation creation", async () => {
    renderDetail();

    const user = await connectOperator();

    await user.click(
      await screen.findByRole("button", {
        name: "Start investigation",
      }),
    );

    await screen.findByText("Investigation recorded.");

    await user.click(
      screen.getByRole("link", {
        name: "View incident investigation history",
      }),
    );

    await screen.findByText("No investigations found.");

    expect(
      screen.queryByRole("region", {
        name: "Unconfirmed investigation submission",
      }),
    ).not.toBeInTheDocument();

    expect(createInvestigationMock).toHaveBeenCalledTimes(1);
  });

  it("displays an uncertainty warning when a pending submission fails while viewing history", async () => {
    let rejectInvestigation!: (reason: unknown) => void;

    const pendingInvestigation = new Promise<{
      investigation_id: string;
    }>((_resolve, reject) => {
      rejectInvestigation = reject;
    });

    createInvestigationMock.mockReturnValue(pendingInvestigation);

    renderDetail();

    const user = await connectOperator();

    await user.click(
      await screen.findByRole("button", {
        name: "Start investigation",
      }),
    );

    await screen.findByText("Investigation in progress...");

    await user.click(
      screen.getByRole("link", {
        name: "View incident investigation history",
      }),
    );

    await screen.findByText("No investigations found.");

    expect(
      screen.queryByRole("region", {
        name: "Unconfirmed investigation submission",
      }),
    ).not.toBeInTheDocument();

    await act(async () => {
      rejectInvestigation(new ApiError("network_error"));

      await pendingInvestigation.catch(() => undefined);
    });

    expect(
      await screen.findByRole("region", {
        name: "Unconfirmed investigation submission",
      }),
    ).toHaveTextContent(
      "The outcome of the previous investigation request is uncertain.",
    );

    expect(createInvestigationMock).toHaveBeenCalledTimes(1);

    await user.click(
      screen.getByRole("link", {
        name: "Clear incident filter",
      }),
    );

    expect(
      screen.queryByRole("region", {
        name: "Unconfirmed investigation submission",
      }),
    ).not.toBeInTheDocument();

    expect(createInvestigationMock).toHaveBeenCalledTimes(1);
  });
});

describe("Repeated investigation submission", () => {
  it("prevents duplicate submissions during a subsequent investigation", async () => {
    const nextInvestigationId = "c83dca31-5f1c-4c12-a2c8-712ae2983bcd";

    let resolveInvestigation!: (value: { investigation_id: string }) => void;

    const pendingInvestigation = new Promise<{
      investigation_id: string;
    }>((resolve) => {
      resolveInvestigation = resolve;
    });

    createInvestigationMock
      .mockResolvedValueOnce({
        investigation_id: investigationId,
      })
      .mockReturnValueOnce(pendingInvestigation);

    renderDetail();

    const user = await connectOperator();

    await user.click(
      await screen.findByRole("button", {
        name: "Start investigation",
      }),
    );

    await screen.findByText("Investigation recorded.");

    const runAgainButton = screen.getByRole("button", {
      name: "Run new investigation",
    });

    await act(async () => {
      runAgainButton.click();
      runAgainButton.click();
    });

    expect(
      await screen.findByText("Investigation in progress..."),
    ).toBeInTheDocument();

    expect(createInvestigationMock).toHaveBeenCalledTimes(2);

    expect(
      screen.getByRole("button", {
        name: "Start investigation",
      }),
    ).toBeDisabled();

    await user.click(
      screen.getByRole("link", {
        name: "Back to incidents",
      }),
    );

    await user.click(
      await screen.findByRole("link", {
        name: incident.title,
      }),
    );

    expect(
      await screen.findByText("Investigation in progress..."),
    ).toBeInTheDocument();

    expect(createInvestigationMock).toHaveBeenCalledTimes(2);

    await act(async () => {
      resolveInvestigation({
        investigation_id: nextInvestigationId,
      });
    });

    await waitFor(() => {
      expect(
        screen.getByRole("link", {
          name: "View investigation",
        }),
      ).toHaveAttribute("href", `/investigations/${nextInvestigationId}`);
    });

    expect(
      screen.getByRole("button", {
        name: "Run new investigation",
      }),
    ).toBeEnabled();

    expect(createInvestigationMock).toHaveBeenCalledTimes(2);
  });

  it("blocks further submissions after an uncertain subsequent investigation", async () => {
    createInvestigationMock
      .mockResolvedValueOnce({
        investigation_id: investigationId,
      })
      .mockRejectedValueOnce(new ApiError("network_error"));

    renderDetail();

    const user = await connectOperator();

    await user.click(
      await screen.findByRole("button", {
        name: "Start investigation",
      }),
    );

    await screen.findByText("Investigation recorded.");

    await user.click(
      screen.getByRole("button", {
        name: "Run new investigation",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Investigation creation could not be confirmed.",
    );

    expect(
      screen.getByRole("button", {
        name: "Start investigation",
      }),
    ).toBeDisabled();

    await user.click(
      screen.getByRole("link", {
        name: "View incident investigation history",
      }),
    );

    expect(
      await screen.findByRole("region", {
        name: "Unconfirmed investigation submission",
      }),
    ).toHaveTextContent(
      "The outcome of the previous investigation request is uncertain.",
    );

    await user.click(
      screen.getByRole("link", {
        name: "Back to incident",
      }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Investigation creation could not be confirmed.",
    );

    const startButton = screen.getByRole("button", {
      name: "Start investigation",
    });

    expect(startButton).toBeDisabled();

    await user.click(startButton);

    expect(createInvestigationMock).toHaveBeenCalledTimes(2);
  });
});
