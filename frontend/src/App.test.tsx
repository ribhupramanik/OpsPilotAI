import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import App from "./App";

afterEach(cleanup);

describe("OpsPilotAI application shell", () => {
  it("renders the operator console and overview", () => {
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    );

    expect(screen.getByText("OpsPilotAI")).toBeInTheDocument();

    expect(
      screen.getByRole("heading", { name: "Operations overview" }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("navigation", { name: "Main navigation" }),
    ).toBeInTheDocument();
  });

  it("navigates from the overview to the incident explorer", async () => {
    const user = userEvent.setup();

    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    );

    const navigation = screen.getByRole("navigation", {
      name: "Main navigation",
    });

    await user.click(
      within(navigation).getByRole("link", { name: "Incidents" }),
    );

    expect(
      screen.getByRole("heading", { name: "Incidents" }),
    ).toBeInTheDocument();

    expect(
      within(navigation).getByRole("link", { name: "Incidents" }),
    ).toHaveAttribute("aria-current", "page");

    expect(
      within(navigation).getByRole("link", { name: "Overview" }),
    ).not.toHaveAttribute("aria-current");

    await user.click(
      within(navigation).getByRole("link", { name: "Overview" }),
    );

    expect(
      screen.getByRole("heading", { name: "Operations overview" }),
    ).toBeInTheDocument();
  });

  it.each([
    ["/", "Operations overview", "Overview"],
    ["/incidents", "Incidents", "Incidents"],
    ["/investigations", "Investigations", "Investigations"],
    ["/remediation", "Remediation", "Remediation"],
  ])(
    "renders the correct workspace for %s",
    (path, heading, label) => {
      render(
        <MemoryRouter initialEntries={[path]}>
          <App />
        </MemoryRouter>,
      );

      expect(
        screen.getByRole("heading", { name: heading }),
      ).toBeInTheDocument();

      const navigation = screen.getByRole("navigation", {
        name: "Main navigation",
      });

      expect(
        within(navigation).getByRole("link", { name: label }),
      ).toHaveAttribute("aria-current", "page");
    },
  );

  it("redirects unknown routes to the overview", async () => {
    render(
      <MemoryRouter initialEntries={["/unknown-workspace"]}>
        <App />
      </MemoryRouter>,
    );

    expect(
      await screen.findByRole("heading", {
        name: "Operations overview",
      }),
    ).toBeInTheDocument();
  });

  it("does not fabricate operational statistics", () => {
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    );

    expect(screen.getAllByText("Awaiting data")).toHaveLength(4);

    expect(screen.getAllByText("—")).toHaveLength(4);

    expect(
      screen.getByText("Awaiting operational metrics"),
    ).toBeInTheDocument();

    expect(
      screen.getByText("Not connected"),
    ).toBeInTheDocument();
  });

it("does not expose an unfinished recovery workspace", () => {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );

  const navigation = screen.getByRole("navigation", {
    name: "Main navigation",
  });

  expect(
    within(navigation).queryByRole("link", { name: "Recovery" }),
  ).not.toBeInTheDocument();
});

it("redirects the legacy recovery route to remediation", async () => {
  render(
    <MemoryRouter initialEntries={["/recovery"]}>
      <App />
    </MemoryRouter>,
  );

  expect(
    await screen.findByRole("heading", { name: "Remediation" }),
  ).toBeInTheDocument();

  expect(
    screen.getByRole("link", { name: "Remediation" }),
  ).toHaveAttribute("aria-current", "page");
});
});