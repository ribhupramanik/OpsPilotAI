import type { ReactNode } from "react";
import { OperatorSessionContext } from "./operatorSessionContext";
import { useOperatorSession } from "./useOperatorSession";

type OperatorSessionProviderProps = {
  children: ReactNode;
};

export function OperatorSessionProvider({
  children,
}: OperatorSessionProviderProps) {
  const session = useOperatorSession();

  return (
    <OperatorSessionContext.Provider value={session}>
      {children}
    </OperatorSessionContext.Provider>
  );
}
