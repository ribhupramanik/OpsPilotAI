import { useState, type FormEvent } from "react";
import { CheckCircle2, LoaderCircle, LogOut, UserCircle } from "lucide-react";
import { useOperatorSessionContext } from "./operatorSessionContext";
import type { OperatorSessionError } from "./useOperatorSession";

const errorMessages: Record<OperatorSessionError, string> = {
  invalid_token_format: "Enter a valid operator token.",
  invalid_credentials: "Invalid operator credentials.",
  backend_unavailable: "Operator authentication is unavailable.",
  network_error: "Unable to reach the backend.",
  invalid_response: "The backend returned an invalid response.",
  connection_failed: "Unable to connect the operator session.",
};

export default function OperatorConnection() {
  const session = useOperatorSessionContext();

  const [draftToken, setDraftToken] = useState("");

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const token = draftToken;

    setDraftToken("");

    void session.connect(token);
  }

  if (session.status === "connected") {
    return (
      <div className="flex min-h-9 flex-wrap items-center gap-3">
        <div
          role="status"
          className="inline-flex h-9 items-center gap-2 whitespace-nowrap text-xs font-medium text-success"
        >
          <CheckCircle2 className="h-4 w-4" />

          <span>Connected</span>
        </div>

        <button
          type="button"
          onClick={session.disconnect}
          className="inline-flex h-9 shrink-0 items-center justify-center gap-2 rounded-md border border-border bg-background px-3 text-xs font-medium text-muted transition-colors hover:border-danger/40 hover:text-danger"
        >
          <LogOut className="h-4 w-4" />
          Disconnect
        </button>
      </div>
    );
  }

  if (session.status === "connecting") {
    return (
      <div className="flex min-h-9 items-center gap-3">
        <div
          role="status"
          className="inline-flex h-9 items-center gap-2 whitespace-nowrap text-xs font-medium text-muted"
        >
          <LoaderCircle className="h-4 w-4 animate-spin" />

          <span>Connecting...</span>
        </div>

        <button
          type="button"
          onClick={session.disconnect}
          className="inline-flex h-9 items-center justify-center rounded-md border border-border bg-background px-3 text-xs font-medium text-muted transition-colors hover:text-foreground"
        >
          Cancel
        </button>
      </div>
    );
  }

  return (
    <div className="flex w-full min-w-0 flex-col gap-2 sm:w-auto">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div
          role="status"
          className="inline-flex h-9 shrink-0 items-center gap-2 whitespace-nowrap text-xs font-medium text-muted"
        >
          <UserCircle className="h-4 w-4" />

          <span>Not connected</span>
        </div>

        <form
          onSubmit={handleSubmit}
          className="flex w-full min-w-0 items-center gap-2 sm:w-auto"
        >
          <label htmlFor="operator-token" className="sr-only">
            Operator token
          </label>

          <input
            id="operator-token"
            type="password"
            value={draftToken}
            onChange={(event) => setDraftToken(event.target.value)}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder="Enter operator token"
            className="h-9 min-w-0 flex-1 rounded-md border border-border bg-background px-3 text-sm text-foreground transition-colors placeholder:text-muted hover:border-muted/40 focus:border-accent sm:w-52 sm:flex-none"
          />

          <button
            type="submit"
            className="inline-flex h-9 shrink-0 items-center justify-center rounded-md bg-accent px-4 text-xs font-semibold text-background transition-colors hover:bg-accent/80"
          >
            Connect
          </button>
        </form>
      </div>

      {session.error !== null && (
        <p
          role="alert"
          className="text-xs leading-relaxed text-danger sm:text-right"
        >
          {errorMessages[session.error]}
        </p>
      )}
    </div>
  );
}
