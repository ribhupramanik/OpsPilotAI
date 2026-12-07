import { createContext, useContext } from "react";
import type { OperatorSession } from "./useOperatorSession";

export const OperatorSessionContext = createContext<OperatorSession | null>(
  null,
);

export function useOperatorSessionContext(): OperatorSession {
  const session = useContext(OperatorSessionContext);

  if (session === null) {
    throw new Error("Operator session provider is missing");
  }

  return session;
}
