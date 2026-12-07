import {
  useCallback,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import { ApiError } from "../../lib/api/client";
import { OperatorSessionContext } from "./operatorSessionContext";
import { useOperatorSession } from "./useOperatorSession";

type OperatorSessionProviderProps = {
  children: ReactNode;
};

type SessionQueryProviderProps = {
  children: ReactNode;
  authenticated: boolean;
  isActiveClient: (client: QueryClient) => boolean;
  activateClient: (client: QueryClient) => () => void;
  disconnect: () => void;
};

function SessionQueryProvider({
  children,
  authenticated,
  isActiveClient,
  activateClient,
  disconnect,
}: SessionQueryProviderProps) {
  const [queryClient] = useState(() => {
    function handleUnauthorized(error: unknown, requiresOperator: unknown) {
      if (
        isActiveClient(client) &&
        authenticated &&
        requiresOperator === true &&
        error instanceof ApiError &&
        error.code === "http_error" &&
        error.status === 401
      ) {
        disconnect();
      }
    }

    const client = new QueryClient({
      queryCache: new QueryCache({
        onError: (error, query) => {
          handleUnauthorized(error, query.meta?.requiresOperator);
        },
      }),
      mutationCache: new MutationCache({
        onError: (error, _variables, _context, mutation) => {
          handleUnauthorized(error, mutation.meta?.requiresOperator);
        },
      }),
      defaultOptions: {
        queries: {
          retry: false,
        },
        mutations: {
          retry: false,
        },
      },
    });

    return client;
  });

  useLayoutEffect(() => {
    return activateClient(queryClient);
  }, [activateClient, queryClient]);

  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
}

export function OperatorSessionProvider({
  children,
}: OperatorSessionProviderProps) {
  const {
    connect: connectSession,
    disconnect: disconnectSession,
    ...state
  } = useOperatorSession();

  const activeClientRef = useRef<QueryClient | null>(null);

  const [generation, setGeneration] = useState(0);

  const isActiveClient = useCallback((client: QueryClient) => {
    return activeClientRef.current === client;
  }, []);

  const activateClient = useCallback((client: QueryClient) => {
    activeClientRef.current = client;

    return () => {
      if (activeClientRef.current === client) {
        activeClientRef.current = null;
      }

      client.clear();
    };
  }, []);

  const resetQueryScope = useCallback(() => {
    const previousClient = activeClientRef.current;

    activeClientRef.current = null;

    previousClient?.clear();

    setGeneration((current) => current + 1);
  }, []);

  const connect = useCallback(
    async (token: string) => {
      resetQueryScope();

      await connectSession(token);
    },
    [connectSession, resetQueryScope],
  );

  const disconnect = useCallback(() => {
    resetQueryScope();

    disconnectSession();
  }, [disconnectSession, resetQueryScope]);

  return (
    <OperatorSessionContext.Provider
      value={{
        ...state,
        connect,
        disconnect,
      }}
    >
      <SessionQueryProvider
        key={`${generation}:${state.status}`}
        authenticated={state.status === "connected"}
        isActiveClient={isActiveClient}
        activateClient={activateClient}
        disconnect={disconnect}
      >
        {children}
      </SessionQueryProvider>
    </OperatorSessionContext.Provider>
  );
}
