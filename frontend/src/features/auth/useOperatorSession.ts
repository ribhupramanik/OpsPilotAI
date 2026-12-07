import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../lib/api/client";
import { listIncidents } from "../../lib/api/endpoints";

export type OperatorSessionStatus = "disconnected" | "connecting" | "connected";

export type OperatorSessionError =
  | "invalid_token_format"
  | "invalid_credentials"
  | "backend_unavailable"
  | "network_error"
  | "invalid_response"
  | "connection_failed";

export type OperatorSession = {
  status: OperatorSessionStatus;
  token: string | null;
  error: OperatorSessionError | null;
  connect: (token: string) => Promise<void>;
  disconnect: () => void;
};

type SessionState = Pick<OperatorSession, "status" | "token" | "error">;

const disconnectedState: SessionState = {
  status: "disconnected",
  token: null,
  error: null,
};

const TOKEN_PATTERN = /^[A-Za-z0-9_-]{43,128}$/;

function normalizeConnectionError(error: unknown): OperatorSessionError {
  if (error instanceof ApiError) {
    if (error.code === "http_error") {
      if (error.status === 401) {
        return "invalid_credentials";
      }

      if (error.status === 503) {
        return "backend_unavailable";
      }
    }

    if (error.code === "network_error") {
      return "network_error";
    }

    if (error.code === "invalid_response") {
      return "invalid_response";
    }
  }

  return "connection_failed";
}

export function useOperatorSession(): OperatorSession {
  const [state, setState] = useState<SessionState>(disconnectedState);

  const activeConnection = useRef<AbortController | null>(null);

  const cancelConnection = useCallback(() => {
    const controller = activeConnection.current;

    activeConnection.current = null;

    controller?.abort();
  }, []);

  useEffect(() => {
    return cancelConnection;
  }, [cancelConnection]);

  const disconnect = useCallback(() => {
    cancelConnection();

    setState(disconnectedState);
  }, [cancelConnection]);

  const connect = useCallback(
    async (token: string) => {
      cancelConnection();

      if (token.match(TOKEN_PATTERN)?.[0] !== token) {
        setState({
          status: "disconnected",
          token: null,
          error: "invalid_token_format",
        });

        return;
      }

      const controller = new AbortController();

      activeConnection.current = controller;

      setState({
        status: "connecting",
        token: null,
        error: null,
      });

      let nextState: SessionState;

      try {
        await listIncidents(
          token,
          {
            limit: 1,
            offset: 0,
          },
          controller.signal,
        );

        nextState = {
          status: "connected",
          token,
          error: null,
        };
      } catch (error) {
        nextState = {
          status: "disconnected",
          token: null,
          error: normalizeConnectionError(error),
        };
      }

      if (activeConnection.current !== controller) {
        return;
      }

      activeConnection.current = null;

      setState(nextState);
    },
    [cancelConnection],
  );

  return {
    ...state,
    connect,
    disconnect,
  };
}
