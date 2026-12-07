import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  render,
  screen,
  renderHook,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../../App";
import { ApiError } from "../../lib/api/client";
import { listIncidents } from "../../lib/api/endpoints";
import type { IncidentListResponse } from "../../lib/api/schemas";
import { useOperatorSessionContext } from "./operatorSessionContext";

vi.mock("../../lib/api/endpoints", () => ({
  listIncidents: vi.fn(),
  getReadiness: vi.fn(async () => ({
    status: "ready",
    service: "opspilot-api",
    database: "available",
  })),
}));

const listIncidentsMock = vi.mocked(listIncidents);

const validToken = "a".repeat(64);

const emptyPage: IncidentListResponse = {
  items: [],
  limit: 1,
  offset: 0,
};

function renderApplication(path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  listIncidentsMock.mockReset();

  listIncidentsMock.mockImplementation(
    async (_token, filters = {}) => ({
      items: [],
      limit: filters.limit ?? 20,
      offset: filters.offset ?? 0,
    }),
  );
});

afterEach(cleanup);

describe("Operator authentication interface", () => {
  it("renders a disconnected operator session with masked token entry", () => {
    renderApplication();

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(screen.getByLabelText("Operator token")).toHaveAttribute(
      "type",
      "password",
    );

    expect(screen.getByRole("button", { name: "Connect" })).toBeInTheDocument();

    expect(listIncidentsMock).not.toHaveBeenCalled();
  });

  it("connects an operator using verified credentials", async () => {
    const user = userEvent.setup();

    listIncidentsMock.mockResolvedValueOnce(emptyPage);

    renderApplication();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(screen.getByRole("button", { name: "Connect" }));

    expect(await screen.findByText("Connected")).toBeInTheDocument();

    expect(
      screen.getByRole("button", { name: "Disconnect" }),
    ).toBeInTheDocument();

    expect(screen.queryByLabelText("Operator token")).not.toBeInTheDocument();

    expect(listIncidentsMock).toHaveBeenCalledWith(
      validToken,
      {
        limit: 1,
        offset: 0,
      },
      expect.any(AbortSignal),
    );
  });

  it("rejects malformed credentials without contacting the backend", async () => {
    const user = userEvent.setup();

    renderApplication();

    await user.type(screen.getByLabelText("Operator token"), "invalid-token");

    await user.click(screen.getByRole("button", { name: "Connect" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Enter a valid operator token.",
    );

    expect(screen.getByLabelText("Operator token")).toHaveValue("");

    expect(listIncidentsMock).not.toHaveBeenCalled();
  });

  it.each([
    {
      error: new ApiError("http_error", 401),
      message: "Invalid operator credentials.",
    },
    {
      error: new ApiError("http_error", 503),
      message: "Operator authentication is unavailable.",
    },
    {
      error: new ApiError("network_error"),
      message: "Unable to reach the backend.",
    },
    {
      error: new ApiError("invalid_response"),
      message: "The backend returned an invalid response.",
    },
    {
      error: new Error("Sensitive internal failure"),
      message: "Unable to connect the operator session.",
    },
  ])(
    "displays sanitized authentication failures: $message",
    async ({ error, message }) => {
      const user = userEvent.setup();

      listIncidentsMock.mockRejectedValueOnce(error);

      renderApplication();

      await user.type(screen.getByLabelText("Operator token"), validToken);

      await user.click(screen.getByRole("button", { name: "Connect" }));

      expect(await screen.findByRole("alert")).toHaveTextContent(message);

      expect(screen.getByText("Not connected")).toBeInTheDocument();

      expect(screen.getByLabelText("Operator token")).toHaveValue("");

      expect(
        screen.queryByText("Sensitive internal failure"),
      ).not.toBeInTheDocument();
    },
  );

  it("allows a pending connection to be cancelled", async () => {
    const user = userEvent.setup();

    let resolve!: (value: IncidentListResponse) => void;

    const pending = new Promise<IncidentListResponse>((complete) => {
      resolve = complete;
    });

    listIncidentsMock.mockReturnValueOnce(pending);

    renderApplication();

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(screen.getByRole("button", { name: "Connect" }));

    expect(screen.getByText("Connecting...")).toBeInTheDocument();

    expect(screen.queryByLabelText("Operator token")).not.toBeInTheDocument();

    const signal = listIncidentsMock.mock.calls[0][2];

    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      resolve(emptyPage);
      await pending;
    });

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(screen.getByLabelText("Operator token")).toHaveValue("");

    expect(screen.queryByText("Connected")).not.toBeInTheDocument();
  });

  it.each(["/incidents", "/investigations", "/remediation", "/recovery"])(
    "protects the workspace at %s",
    (path) => {
      renderApplication(path);

      expect(
        screen.getByText(
          "Connect an operator session to access this workspace.",
        ),
      ).toBeInTheDocument();

      expect(
        screen.queryByText("Workspace awaiting integration"),
      ).not.toBeInTheDocument();
    },
  );

  it("unlocks protected workspaces and preserves authentication during navigation", async () => {
    const user = userEvent.setup();

    listIncidentsMock.mockResolvedValueOnce(emptyPage);

    renderApplication("/incidents");

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(screen.getByRole("button", { name: "Connect" }));

    expect(await screen.findByText("Connected")).toBeInTheDocument();

    expect(
      screen.getByText("Workspace awaiting integration"),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "Remediation" }));

    expect(
      screen.getByRole("heading", { name: "Remediation" }),
    ).toBeInTheDocument();

    expect(screen.getByText("Connected")).toBeInTheDocument();

    expect(
      screen.getByText("Workspace awaiting integration"),
    ).toBeInTheDocument();

    expect(listIncidentsMock).toHaveBeenCalledTimes(1);
  });

  it("locks protected workspaces immediately after disconnection", async () => {
    const user = userEvent.setup();

    listIncidentsMock.mockResolvedValueOnce(emptyPage);

    renderApplication("/recovery");

    await user.type(screen.getByLabelText("Operator token"), validToken);

    await user.click(screen.getByRole("button", { name: "Connect" }));

    expect(await screen.findByText("Connected")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Disconnect" }));

    expect(screen.getByText("Not connected")).toBeInTheDocument();

    expect(screen.getByLabelText("Operator token")).toHaveValue("");

    expect(
      screen.getByText("Connect an operator session to access this workspace."),
    ).toBeInTheDocument();

    expect(
      screen.queryByText("Workspace awaiting integration"),
    ).not.toBeInTheDocument();
  });

  it("rejects authentication context usage outside its provider", () => {
    expect(() => renderHook(() => useOperatorSessionContext())).toThrow(
      "Operator session provider is missing",
    );
  });
});
