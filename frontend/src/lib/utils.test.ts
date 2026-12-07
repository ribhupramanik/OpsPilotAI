import { describe, expect, it } from "vitest";
import { cn } from "./utils";

describe("cn", () => {
  it("combines conditional class names", () => {
    expect(
      cn("flex", false, undefined, {
        "items-center": true,
        hidden: false,
      }),
    ).toBe("flex items-center");
  });

  it("resolves conflicting Tailwind classes", () => {
    expect(cn("p-2", "p-4")).toBe("p-4");
  });
});