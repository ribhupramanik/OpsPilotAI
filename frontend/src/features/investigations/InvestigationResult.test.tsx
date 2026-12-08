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
  createInvestigation,
  getIncident,
  getInvestigation,
  listIncidents,
} from "../../lib/api/endpoints";
import type { Incident, Investigation } from "../../lib/api/schemas";

vi.mock("../../lib/api/endpoints", () => ({
  createInvestigation: vi.fn(),
  getIncident: vi.fn(),
  getInvestigation: vi.fn(),
  listIncidents: vi.fn(),
}));

const createInvestigationMock = vi.mocked(createInvestigation);
const getIncidentMock = vi.mocked(getIncident);
const getInvestigationMock = vi.mocked(getInvestigation);
const listIncidentsMock = vi.mocked(listIncidents);

const validToken = "a".repeat(64);

const incidentId = "2dc97bf6-a65f-47c5-a967-5d51a05a0a11";
const investigationId = "b83dca31-5f1c-4c12-a2c8-712ae2983bcd";

const incident: Incident = {
  id: incidentId,
  title: "demo-api: Elevated error rate",
  description: "HTTP error rate exceeded the threshold.",
  service_name: "demo-api",
  severity: "critical",
  status: "open",
  incident_kind: "elevated_error_rate",
  first_observed_at: "2026-12-08T06:09:38Z",
  last_observed_at: "2026-12-08T06:10:23Z",
  created_at: "2026-12-08T06:09:38Z",
};

const investigation = {
  id: investigationId,
  incident_id: incidentId,
  model_name: "openai/gpt-oss-20b",
  status: "completed",
  incident_context: {
    incident_id: incidentId,
    service_name: "demo-api",
    incident_kind: "elevated_error_rate",
    severity: "critical",
    title: incident.title,
    first_observed_at: "2026-12-08T06:09:38Z",
    last_observed_at: "2026-12-08T06:10:23Z",
  },
  report: {
    status: "completed",
    summary: "Elevated HTTP error rates were observed.",
    hypotheses: [
      {
        statement: "A downstream dependency may be unavailable.",
        confidence: "high",
        evidence_ids: ["E1", "E2"],
      },
    ],
    recommended_actions: ["Inspect dependency availability."],
    limitations: ["Dependency internals are not directly observable."],
  },
  evidence: [
    {
      evidence_id: "E1",
      source: "prometheus",
      observed_at: "2026-12-08T06:09:38Z",
      summary: "HTTP error rate exceeded 50 percent.",
    },
    {
      evidence_id: "E2",
      source: "loki",
      observed_at: "2026-12-08T06:09:38Z",
      summary: "HTTP 503 responses were recorded.",
    },
  ],
  tool_calls_used: 2,
  error_code: null,
  error_stage: null,
  created_at: "2026-12-08T06:11:00Z",
} satisfies Investigation;

function renderResult(id = investigationId) {
  return render(
    <MemoryRouter initialEntries={[`/investigations/${id}`]}>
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
  createInvestigationMock.mockReset();
  getIncidentMock.mockReset();
  getInvestigationMock.mockReset();
  listIncidentsMock.mockReset();

  createInvestigationMock.mockResolvedValue({
    investigation_id: investigationId,
  });

  getIncidentMock.mockResolvedValue(incident);

  getInvestigationMock.mockResolvedValue(investigation);

  listIncidentsMock.mockImplementation(async (_token, filters = {}) => ({
    items: [],
    limit: filters.limit ?? 20,
    offset: filters.offset ?? 0,
  }));
});

afterEach(cleanup);

describe("Investigation result workspace", () => {
  it("protects investigation results while disconnected", () => {
    renderResult();

    expect(
      screen.getByText("Connect an operator session to access this workspace."),
    ).toBeInTheDocument();

    expect(getInvestigationMock).not.toHaveBeenCalled();

    expect(
      screen.queryByText(investigation.report.summary),
    ).not.toBeInTheDocument();
  });

  it("retrieves and displays a completed investigation", async () => {
    renderResult();

    await connectOperator();

    expect(
      await screen.findByRole("heading", {
        name: "Investigation results",
      }),
    ).toBeInTheDocument();

    expect(
      await screen.findByText(investigation.report.summary),
    ).toBeInTheDocument();

    expect(screen.getByText("Completed")).toBeInTheDocument();

    expect(screen.getByText(investigation.model_name)).toBeInTheDocument();

    expect(screen.getByText("2 / 2")).toBeInTheDocument();

    expect(screen.getByText("2026-12-08 06:11:00 UTC")).toBeInTheDocument();

    expect(getInvestigationMock).toHaveBeenCalledWith(
      validToken,
      investigationId,
      expect.any(AbortSignal),
    );

    expect(createInvestigationMock).not.toHaveBeenCalled();
  });

  it("presents hypotheses with their categorical confidence and evidence references", async () => {
    renderResult();

    await connectOperator();

    const hypotheses = await screen.findByRole("region", {
      name: "Root-cause hypotheses",
    });

    expect(
      within(hypotheses).getByText(
        investigation.report.hypotheses[0].statement,
      ),
    ).toBeInTheDocument();

    expect(within(hypotheses).getByText("High confidence")).toBeInTheDocument();

    for (const evidence of investigation.evidence) {
      expect(
        within(hypotheses).getByRole("link", {
          name: evidence.evidence_id,
        }),
      ).toHaveAttribute("href", `#evidence-${evidence.evidence_id}`);
    }
  });

  it("displays Prometheus and Loki evidence records", async () => {
    renderResult();

    await connectOperator();

    const evidenceRegion = await screen.findByRole("region", {
      name: "Supporting evidence",
    });

    expect(within(evidenceRegion).getByText("Prometheus")).toBeInTheDocument();

    expect(within(evidenceRegion).getByText("Loki")).toBeInTheDocument();

    for (const evidence of investigation.evidence) {
      expect(
        within(evidenceRegion).getByText(evidence.summary),
      ).toBeInTheDocument();

      expect(
        document.getElementById(`evidence-${evidence.evidence_id}`),
      ).toBeInTheDocument();
    }
  });

  it("displays recommended actions and investigation limitations", async () => {
    renderResult();

    await connectOperator();

    const actions = await screen.findByRole("region", {
      name: "Recommended actions",
    });

    const limitations = screen.getByRole("region", {
      name: "Investigation limitations",
    });

    expect(
      within(actions).getByText(investigation.report.recommended_actions[0]),
    ).toBeInTheDocument();

    expect(
      within(limitations).getByText(investigation.report.limitations[0]),
    ).toBeInTheDocument();
  });

  it("explicitly presents insufficient evidence without unsupported hypotheses", async () => {
    getInvestigationMock.mockResolvedValue({
      ...investigation,
      status: "insufficient_evidence",
      report: {
        status: "insufficient_evidence",
        summary: "Insufficient operational evidence.",
        hypotheses: [],
        recommended_actions: [],
        limitations: ["Relevant telemetry was unavailable."],
      },
      evidence: [],
    });

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Insufficient evidence"),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Insufficient operational evidence."),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Relevant telemetry was unavailable."),
    ).toBeInTheDocument();

    expect(screen.getByText("No hypotheses generated.")).toBeInTheDocument();

    expect(
      screen.getByText("No evidence records available."),
    ).toBeInTheDocument();

    expect(screen.getByText("No recommended actions.")).toBeInTheDocument();

    expect(screen.queryByText("Completed")).not.toBeInTheDocument();
  });

  it("presents persisted execution failures without fabricating an analysis", async () => {
    getInvestigationMock.mockResolvedValue({
      ...investigation,
      status: "failed",
      report: null,
      evidence: [],
      tool_calls_used: null,
      error_code: "llm_error",
      error_stage: "synthesis",
    });

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Investigation failed."),
    ).toBeInTheDocument();

    expect(
      screen.queryByText(investigation.report.summary),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Root-cause hypotheses",
      }),
    ).not.toBeInTheDocument();

    expect(
      screen.queryByRole("region", {
        name: "Recommended actions",
      }),
    ).not.toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("rejects invalid investigation identifiers before retrieval", async () => {
    renderResult("invalid-investigation-id");

    await connectOperator();

    expect(
      await screen.findByText("Invalid investigation identifier."),
    ).toBeInTheDocument();

    expect(getInvestigationMock).not.toHaveBeenCalled();
  });

  it("displays a loading state during investigation retrieval", async () => {
    let resolveInvestigation!: (value: Investigation) => void;

    const pendingInvestigation = new Promise<Investigation>((resolve) => {
      resolveInvestigation = resolve;
    });

    getInvestigationMock.mockReturnValue(pendingInvestigation);

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Loading investigation results..."),
    ).toBeInTheDocument();

    expect(
      screen.queryByText(investigation.report.summary),
    ).not.toBeInTheDocument();

    await act(async () => {
      resolveInvestigation(investigation);
    });

    expect(
      await screen.findByText(investigation.report.summary),
    ).toBeInTheDocument();
  });

  it("displays a not-found state for missing investigations", async () => {
    getInvestigationMock.mockRejectedValue(new ApiError("http_error", 404));

    renderResult();

    await connectOperator();

    expect(
      await screen.findByText("Investigation not found."),
    ).toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it.each([
    new ApiError("http_error", 503),
    new Error("Sensitive internal failure"),
  ])(
    "sanitizes retrieval failures and supports retrying: %s",
    async (error) => {
      getInvestigationMock.mockRejectedValueOnce(error);

      renderResult();

      const user = await connectOperator();

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Unable to load investigation results.",
      );

      expect(
        screen.queryByText("Sensitive internal failure"),
      ).not.toBeInTheDocument();

      await user.click(
        screen.getByRole("button", {
          name: "Retry",
        }),
      );

      expect(
        await screen.findByText(investigation.report.summary),
      ).toBeInTheDocument();

      expect(getInvestigationMock).toHaveBeenCalledTimes(2);

      expect(createInvestigationMock).not.toHaveBeenCalled();
    },
  );

  it("invalidates authentication after an unauthorized result request", async () => {
    getInvestigationMock.mockRejectedValue(new ApiError("http_error", 401));

    renderResult();

    const user = userEvent.setup();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(
      screen.getByRole("button", {
        name: "Connect",
      }),
    );

    await waitFor(() => {
      expect(getInvestigationMock).toHaveBeenCalledTimes(1);
    });

    expect(await screen.findByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByText(investigation.report.summary),
    ).not.toBeInTheDocument();
  });

  it("removes investigation results after operator disconnection", async () => {
    renderResult();

    const user = await connectOperator();

    await screen.findByText(investigation.report.summary);

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(
      screen.queryByText(investigation.report.summary),
    ).not.toBeInTheDocument();
  });

  it("cancels pending result retrieval on disconnection", async () => {
    let resolveInvestigation!: (value: Investigation) => void;

    const pendingInvestigation = new Promise<Investigation>((resolve) => {
      resolveInvestigation = resolve;
    });

    getInvestigationMock.mockReturnValue(pendingInvestigation);

    renderResult();

    const user = await connectOperator();

    await waitFor(() => {
      expect(getInvestigationMock).toHaveBeenCalledTimes(1);
    });

    const signal = getInvestigationMock.mock.calls[0][2];

    await user.click(
      screen.getByRole("button", {
        name: "Disconnect",
      }),
    );

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolveInvestigation(investigation);
      await pendingInvestigation;
    });

    expect(
      screen.queryByText(investigation.report.summary),
    ).not.toBeInTheDocument();
  });

  it("opens a newly recorded investigation and returns to its incident", async () => {
    render(
      <MemoryRouter initialEntries={[`/incidents/${incidentId}`]}>
        <App />
      </MemoryRouter>,
    );

    const user = await connectOperator();

    await user.click(
      await screen.findByRole("button", {
        name: "Start investigation",
      }),
    );

    await user.click(
      await screen.findByRole("link", {
        name: "View investigation",
      }),
    );

    expect(
      await screen.findByText(investigation.report.summary),
    ).toBeInTheDocument();

    expect(getInvestigationMock).toHaveBeenCalledWith(
      validToken,
      investigationId,
      expect.any(AbortSignal),
    );

    expect(
      screen.getByRole("link", {
        name: "Back to incident",
      }),
    ).toHaveAttribute("href", `/incidents/${incidentId}`);

    await user.click(
      screen.getByRole("link", {
        name: "Back to incident",
      }),
    );

    expect(
      await screen.findByRole("heading", {
        name: incident.title,
      }),
    ).toBeInTheDocument();

    expect(
      await screen.findByText("Investigation recorded."),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("button", {
        name: "Start investigation",
      }),
    ).toBeDisabled();

    expect(createInvestigationMock).toHaveBeenCalledTimes(1);

    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("handles completed investigations without reported limitations", async () => {
    getInvestigationMock.mockResolvedValue({
      ...investigation,
      report: {
        ...investigation.report,
        limitations: [],
      },
    });

    renderResult();

    await connectOperator();

    const limitations = await screen.findByRole("region", {
      name: "Investigation limitations",
    });

    expect(
      within(limitations).getByText("No limitations reported."),
    ).toBeInTheDocument();

    expect(screen.getByText(investigation.report.summary)).toBeInTheDocument();
  });
});
