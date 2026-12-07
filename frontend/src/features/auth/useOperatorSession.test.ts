import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../lib/api/client";
import { listIncidents } from "../../lib/api/endpoints";
import type { IncidentListResponse } from "../../lib/api/schemas";
import { useOperatorSession } from "./useOperatorSession";

vi.mock("../../lib/api/endpoints", () => ({
  listIncidents: vi.fn(),
}));

const listIncidentsMock = vi.mocked(listIncidents);

const validToken = "a".repeat(64);

const alternateToken = "b".repeat(64);

const emptyPage: IncidentListResponse = {
  items: [],
  limit: 1,
  offset: 0,
};

function deferredResponse() {
  let resolve!: (value: IncidentListResponse) => void;

  const promise = new Promise<IncidentListResponse>((complete) => {
    resolve = complete;
  });

  return { promise, resolve };
}

beforeEach(() => {
  listIncidentsMock.mockReset();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("useOperatorSession", () => {
  it("starts disconnected without an operator token", () => {
    const { result } = renderHook(() => useOperatorSession());

    expect(result.current.status).toBe("disconnected");
    expect(result.current.token).toBeNull();
    expect(result.current.error).toBeNull();
    expect(listIncidentsMock).not.toHaveBeenCalled();
  });

  it.each([
    "",
    "a".repeat(42),
    "a".repeat(129),
    `${"a".repeat(63)}!`,
    `${"a".repeat(64)}\n`,
  ])("rejects malformed operator tokens: %s", async (token) => {
    const { result } = renderHook(() => useOperatorSession());

    await act(async () => {
      await result.current.connect(token);
    });

    expect(result.current.status).toBe("disconnected");
    expect(result.current.token).toBeNull();
    expect(result.current.error).toBe("invalid_token_format");

    expect(listIncidentsMock).not.toHaveBeenCalled();
  });

  it.each(["a".repeat(43), "a".repeat(128), "Ab_9-".repeat(13)])(
    "accepts tokens matching the backend format",
    async (token) => {
      listIncidentsMock.mockResolvedValueOnce(emptyPage);

      const { result } = renderHook(() => useOperatorSession());

      await act(async () => {
        await result.current.connect(token);
      });

      expect(result.current.status).toBe("connected");
      expect(result.current.token).toBe(token);
      expect(result.current.error).toBeNull();

      expect(listIncidentsMock).toHaveBeenCalledWith(
        token,
        {
          limit: 1,
          offset: 0,
        },
        expect.any(AbortSignal),
      );
    },
  );

  it("exposes the connecting state without retaining unverified credentials", async () => {
    const pending = deferredResponse();

    listIncidentsMock.mockReturnValueOnce(pending.promise);

    const { result } = renderHook(() => useOperatorSession());

    let connection!: Promise<void>;

    act(() => {
      connection = result.current.connect(validToken);
    });

    expect(result.current.status).toBe("connecting");
    expect(result.current.token).toBeNull();
    expect(result.current.error).toBeNull();

    await act(async () => {
      pending.resolve(emptyPage);
      await connection;
    });

    expect(result.current.status).toBe("connected");
    expect(result.current.token).toBe(validToken);
  });

  it.each([
    [new ApiError("http_error", 401), "invalid_credentials"],
    [new ApiError("http_error", 503), "backend_unavailable"],
    [new ApiError("network_error"), "network_error"],
    [new ApiError("invalid_response"), "invalid_response"],
    [new ApiError("http_error", 500), "connection_failed"],
    [new Error("Sensitive internal failure"), "connection_failed"],
  ])("normalizes connection failures", async (error, expected) => {
    listIncidentsMock.mockRejectedValueOnce(error);

    const { result } = renderHook(() => useOperatorSession());

    await act(async () => {
      await result.current.connect(validToken);
    });

    expect(result.current.status).toBe("disconnected");
    expect(result.current.token).toBeNull();
    expect(result.current.error).toBe(expected);
  });

  it("clears previous authentication errors after a successful connection", async () => {
    listIncidentsMock.mockRejectedValueOnce(new ApiError("http_error", 401));

    listIncidentsMock.mockResolvedValueOnce(emptyPage);

    const { result } = renderHook(() => useOperatorSession());

    await act(async () => {
      await result.current.connect(validToken);
    });

    expect(result.current.error).toBe("invalid_credentials");

    await act(async () => {
      await result.current.connect(validToken);
    });

    expect(result.current.status).toBe("connected");
    expect(result.current.error).toBeNull();
  });

  it("clears credentials when the operator disconnects", async () => {
    listIncidentsMock.mockResolvedValueOnce(emptyPage);

    const { result } = renderHook(() => useOperatorSession());

    await act(async () => {
      await result.current.connect(validToken);
    });

    expect(result.current.token).toBe(validToken);

    act(() => {
      result.current.disconnect();
    });

    expect(result.current.status).toBe("disconnected");
    expect(result.current.token).toBeNull();
    expect(result.current.error).toBeNull();
  });

  it("does not persist operator credentials in browser storage", async () => {
    const storageSpy = vi.spyOn(Storage.prototype, "setItem");

    listIncidentsMock.mockResolvedValueOnce(emptyPage);

    const { result, unmount } = renderHook(() => useOperatorSession());

    await act(async () => {
      await result.current.connect(validToken);
    });

    expect(result.current.token).toBe(validToken);
    expect(storageSpy).not.toHaveBeenCalled();

    unmount();

    const { result: newSession } = renderHook(() => useOperatorSession());

    expect(newSession.current.token).toBeNull();
    expect(newSession.current.status).toBe("disconnected");
  });

  it("cancels pending authentication when disconnected", async () => {
    const pending = deferredResponse();

    listIncidentsMock.mockReturnValueOnce(pending.promise);

    const { result } = renderHook(() => useOperatorSession());

    let connection!: Promise<void>;

    act(() => {
      connection = result.current.connect(validToken);
    });

    const signal = listIncidentsMock.mock.calls[0][2];

    act(() => {
      result.current.disconnect();
    });

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      pending.resolve(emptyPage);
      await connection;
    });

    expect(result.current.status).toBe("disconnected");
    expect(result.current.token).toBeNull();
    expect(result.current.error).toBeNull();
  });

  it("prevents a superseded connection from replacing the latest session", async () => {
    const pending = deferredResponse();

    listIncidentsMock.mockReturnValueOnce(pending.promise);
    listIncidentsMock.mockResolvedValueOnce(emptyPage);

    const { result } = renderHook(() => useOperatorSession());

    let firstConnection!: Promise<void>;

    act(() => {
      firstConnection = result.current.connect(validToken);
    });

    const firstSignal = listIncidentsMock.mock.calls[0][2];

    await act(async () => {
      await result.current.connect(alternateToken);
    });

    expect(firstSignal?.aborted).toBe(true);
    expect(result.current.token).toBe(alternateToken);

    await act(async () => {
      pending.resolve(emptyPage);
      await firstConnection;
    });

    expect(result.current.status).toBe("connected");
    expect(result.current.token).toBe(alternateToken);
  });

  it("cancels pending authentication when unmounted", async () => {
    const pending = deferredResponse();

    listIncidentsMock.mockReturnValueOnce(pending.promise);

    const { result, unmount } = renderHook(() => useOperatorSession());

    let connection!: Promise<void>;

    act(() => {
      connection = result.current.connect(validToken);
    });

    const signal = listIncidentsMock.mock.calls[0][2];

    unmount();

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      pending.resolve(emptyPage);
      await connection;
    });
  });

  it("ignores failures from superseded authentication requests", async () => {
    let reject!: (reason: unknown) => void;

    const pending = new Promise<IncidentListResponse>((_, rejectPromise) => {
      reject = rejectPromise;
    });

    listIncidentsMock.mockReturnValueOnce(pending);
    listIncidentsMock.mockResolvedValueOnce(emptyPage);

    const { result } = renderHook(() => useOperatorSession());

    let firstConnection!: Promise<void>;

    act(() => {
      firstConnection = result.current.connect(validToken);
    });

    await act(async () => {
      await result.current.connect(alternateToken);
    });

    expect(result.current.status).toBe("connected");
    expect(result.current.token).toBe(alternateToken);

    await act(async () => {
      reject(new ApiError("http_error", 401));
      await firstConnection;
    });

    expect(result.current.status).toBe("connected");
    expect(result.current.token).toBe(alternateToken);
    expect(result.current.error).toBeNull();
  });

  it("invalidates pending authentication when a malformed token is submitted", async () => {
    const pending = deferredResponse();

    listIncidentsMock.mockReturnValueOnce(pending.promise);

    const { result } = renderHook(() => useOperatorSession());

    let connection!: Promise<void>;

    act(() => {
      connection = result.current.connect(validToken);
    });

    const signal = listIncidentsMock.mock.calls[0][2];

    await act(async () => {
      await result.current.connect("invalid-token");
    });

    expect(signal?.aborted).toBe(true);

    await act(async () => {
      pending.resolve(emptyPage);
      await connection;
    });

    expect(result.current.status).toBe("disconnected");
    expect(result.current.token).toBeNull();
    expect(result.current.error).toBe("invalid_token_format");

    expect(listIncidentsMock).toHaveBeenCalledTimes(1);
  });
});
