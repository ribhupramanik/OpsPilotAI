import { act, cleanup, renderHook } from "@testing-library/react";
import { useQueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../lib/api/client";
import { listIncidents } from "../../lib/api/endpoints";
import { OperatorSessionProvider } from "./OperatorSessionProvider";
import { useOperatorSessionContext } from "./operatorSessionContext";

vi.mock("../../lib/api/endpoints", () => ({
  listIncidents: vi.fn(),
}));

const listIncidentsMock = vi.mocked(listIncidents);

const validToken = "a".repeat(64);

const alternateToken = "b".repeat(64);

const incidentKey = ["incidents"];

const protectedMeta = {
  requiresOperator: true,
};

function renderSession() {
  return renderHook(
    () => ({
      session: useOperatorSessionContext(),
      client: useQueryClient(),
    }),
    {
      wrapper: OperatorSessionProvider,
    },
  );
}

beforeEach(() => {
  listIncidentsMock.mockReset();

  listIncidentsMock.mockResolvedValue({
    items: [],
    limit: 1,
    offset: 0,
  });
});

afterEach(cleanup);

describe("Operator session query integration", () => {
  it("provides a query client without automatic retries", () => {
    const { result } = renderSession();

    expect(result.current.client.getDefaultOptions().queries?.retry).toBe(
      false,
    );

    expect(result.current.client.getDefaultOptions().mutations?.retry).toBe(
      false,
    );
  });

  it("isolates query and mutation caches across operator sessions", async () => {
    const { result } = renderSession();

    const initialClient = result.current.client;

    initialClient.setQueryData(incidentKey, ["disconnected-data"]);

    await act(async () => {
      await result.current.session.connect(validToken);
    });

    const firstClient = result.current.client;

    expect(firstClient).not.toBe(initialClient);

    expect(initialClient.getQueryCache().getAll()).toHaveLength(0);

    expect(firstClient.getQueryData(incidentKey)).toBeUndefined();

    firstClient.setQueryData(incidentKey, ["first-session-data"]);

    await firstClient
      .getMutationCache()
      .build(firstClient, {
        mutationFn: async () => "completed",
      })
      .execute(undefined);

    expect(firstClient.getMutationCache().getAll()).toHaveLength(1);

    act(() => {
      result.current.session.disconnect();
    });

    expect(firstClient.getQueryCache().getAll()).toHaveLength(0);

    expect(firstClient.getMutationCache().getAll()).toHaveLength(0);

    await act(async () => {
      await result.current.session.connect(alternateToken);
    });

    expect(result.current.client).not.toBe(firstClient);

    expect(result.current.client.getQueryData(incidentKey)).toBeUndefined();

    expect(result.current.client.getMutationCache().getAll()).toHaveLength(0);

    expect(result.current.session.token).toBe(alternateToken);
  });

  it("clears cached data when the provider unmounts", async () => {
    const { result, unmount } = renderSession();

    await act(async () => {
      await result.current.session.connect(validToken);
    });

    const client = result.current.client;

    client.setQueryData(incidentKey, ["sensitive-operational-data"]);

    unmount();

    expect(client.getQueryCache().getAll()).toHaveLength(0);
  });

  it("disconnects the operator after an authenticated query returns 401", async () => {
    const { result } = renderSession();

    await act(async () => {
      await result.current.session.connect(validToken);
    });

    const client = result.current.client;

    client.setQueryData(incidentKey, ["sensitive-operational-data"]);

    await act(async () => {
      await expect(
        client.fetchQuery({
          queryKey: ["protected-query"],
          meta: protectedMeta,
          queryFn: async () => {
            throw new ApiError("http_error", 401);
          },
        }),
      ).rejects.toMatchObject({
        code: "http_error",
        status: 401,
      });
    });

    expect(result.current.session.status).toBe("disconnected");

    expect(result.current.session.token).toBeNull();

    expect(client.getQueryCache().getAll()).toHaveLength(0);

    expect(result.current.client).not.toBe(client);
  });

  it("disconnects the operator after an authenticated mutation returns 401", async () => {
    const { result } = renderSession();

    await act(async () => {
      await result.current.session.connect(validToken);
    });

    const client = result.current.client;

    const mutation = client.getMutationCache().build(client, {
      meta: protectedMeta,
      mutationFn: async () => {
        throw new ApiError("http_error", 401);
      },
    });

    await act(async () => {
      await expect(mutation.execute(undefined)).rejects.toMatchObject({
        code: "http_error",
        status: 401,
      });
    });

    expect(result.current.session.status).toBe("disconnected");

    expect(result.current.session.token).toBeNull();

    expect(client.getMutationCache().getAll()).toHaveLength(0);
  });

  it("does not disconnect after an unauthorized public query", async () => {
    const { result } = renderSession();

    await act(async () => {
      await result.current.session.connect(validToken);
    });

    const client = result.current.client;

    await act(async () => {
      await expect(
        client.fetchQuery({
          queryKey: ["public-query"],
          queryFn: async () => {
            throw new ApiError("http_error", 401);
          },
        }),
      ).rejects.toMatchObject({
        status: 401,
      });
    });

    expect(result.current.session.status).toBe("connected");

    expect(result.current.session.token).toBe(validToken);

    expect(result.current.client).toBe(client);
  });

  it("does not disconnect after an unauthorized public mutation", async () => {
    const { result } = renderSession();

    await act(async () => {
      await result.current.session.connect(validToken);
    });

    const client = result.current.client;

    const mutation = client.getMutationCache().build(client, {
      mutationFn: async () => {
        throw new ApiError("http_error", 401);
      },
    });

    await act(async () => {
      await expect(mutation.execute(undefined)).rejects.toMatchObject({
        status: 401,
      });
    });

    expect(result.current.session.status).toBe("connected");

    expect(result.current.session.token).toBe(validToken);
  });

  it.each([403, 409, 503])(
    "preserves the operator session after HTTP %i",
    async (status) => {
      const { result } = renderSession();

      await act(async () => {
        await result.current.session.connect(validToken);
      });

      const client = result.current.client;

      await act(async () => {
        await expect(
          client.fetchQuery({
            queryKey: ["protected-query"],
            meta: protectedMeta,
            queryFn: async () => {
              throw new ApiError("http_error", status);
            },
          }),
        ).rejects.toMatchObject({
          status,
        });
      });

      expect(result.current.session.status).toBe("connected");

      expect(result.current.session.token).toBe(validToken);

      expect(result.current.client).toBe(client);
    },
  );

  it("ignores delayed unauthorized errors from a previous session", async () => {
    const { result } = renderSession();

    await act(async () => {
      await result.current.session.connect(validToken);
    });

    const firstClient = result.current.client;

    let reject!: (reason: unknown) => void;

    const pending = new Promise<unknown>((_, rejectPromise) => {
      reject = rejectPromise;
    });

    const mutation = firstClient.getMutationCache().build(firstClient, {
      meta: protectedMeta,
      mutationFn: () => pending,
    });

    const request = mutation
      .execute(undefined)
      .catch((error: unknown) => error);

    act(() => {
      result.current.session.disconnect();
    });

    await act(async () => {
      await result.current.session.connect(alternateToken);
    });

    const secondClient = result.current.client;

    secondClient.setQueryData(incidentKey, ["current-session-data"]);

    await act(async () => {
      reject(new ApiError("http_error", 401));

      await request;
    });

    expect(secondClient).not.toBe(firstClient);

    expect(result.current.session.status).toBe("connected");

    expect(result.current.session.token).toBe(alternateToken);

    expect(result.current.client).toBe(secondClient);

    expect(secondClient.getQueryData(incidentKey)).toEqual([
      "current-session-data",
    ]);
  });

  it("aborts pending queries when the operator disconnects", async () => {
    const { result } = renderSession();

    await act(async () => {
      await result.current.session.connect(validToken);
    });

    const client = result.current.client;

    let requestSignal: AbortSignal | undefined;

    let resolve!: (value: string[]) => void;

    const pending = new Promise<string[]>((complete) => {
      resolve = complete;
    });

    const request = client
      .fetchQuery({
        queryKey: incidentKey,
        meta: protectedMeta,
        queryFn: ({ signal }) => {
          requestSignal = signal;

          return pending;
        },
      })
      .catch(() => undefined);

    expect(requestSignal).toBeDefined();

    act(() => {
      result.current.session.disconnect();
    });

    const wasAborted = requestSignal?.aborted;

    resolve(["outdated-session-data"]);

    expect(wasAborted).toBe(true);

    expect(result.current.client.getQueryData(incidentKey)).toBeUndefined();

    void request;
  });
    it.each([
    new Error("Unexpected internal failure"),
    new ApiError("network_error"),
  ])(
    "preserves authentication after non-HTTP failures",
    async (error) => {
      const { result } = renderSession();

      await act(async () => {
        await result.current.session.connect(validToken);
      });

      const client = result.current.client;

      await act(async () => {
        await expect(
          client.fetchQuery({
            queryKey: ["protected-query"],
            meta: protectedMeta,
            queryFn: async () => {
              throw error;
            },
          }),
        ).rejects.toBe(error);
      });

      expect(result.current.session.status).toBe(
        "connected",
      );

      expect(result.current.session.token).toBe(
        validToken,
      );

      expect(result.current.client).toBe(client);
    },
  );

  it("does not reset a disconnected session after a protected query returns 401", async () => {
    const { result } = renderSession();

    const client = result.current.client;

    await act(async () => {
      await expect(
        client.fetchQuery({
          queryKey: ["protected-query"],
          meta: protectedMeta,
          queryFn: async () => {
            throw new ApiError("http_error", 401);
          },
        }),
      ).rejects.toMatchObject({
        status: 401,
      });
    });

    expect(result.current.session.status).toBe(
      "disconnected",
    );

    expect(result.current.session.token).toBeNull();

    expect(result.current.client).toBe(client);
  });

  it("creates a fresh query scope when reconnecting with the same token", async () => {
    const { result } = renderSession();

    await act(async () => {
      await result.current.session.connect(validToken);
    });

    const firstClient = result.current.client;

    firstClient.setQueryData(
      incidentKey,
      ["previous-session-data"],
    );

    await act(async () => {
      result.current.session.disconnect();

      await result.current.session.connect(validToken);
    });

    expect(result.current.session.status).toBe(
      "connected",
    );

    expect(result.current.session.token).toBe(
      validToken,
    );

    expect(result.current.client).not.toBe(firstClient);

    expect(
      firstClient.getQueryCache().getAll(),
    ).toHaveLength(0);

    expect(
      result.current.client.getQueryData(incidentKey),
    ).toBeUndefined();
  });
});
