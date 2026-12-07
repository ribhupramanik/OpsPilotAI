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
      <div className="flex flex-wrap items-center gap-3">
        <div
          role="status"
          className="flex items-center gap-2 text-sm text-success"
        >
          <CheckCircle2 className="h-4 w-4" />

          <span>Connected</span>
        </div>

        <button
          type="button"
          onClick={session.disconnect}
          className="flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium text-muted transition-colors hover:border-danger/40 hover:text-danger"
        >
          <LogOut className="h-4 w-4" />
          Disconnect
        </button>
      </div>
    );
  }

  if (session.status === "connecting") {
    return (
      <div className="flex items-center gap-3">
        <div
          role="status"
          className="flex items-center gap-2 text-sm text-muted"
        >
          <LoaderCircle className="h-4 w-4 animate-spin" />

          <span>Connecting...</span>
        </div>

        <button
          type="button"
          onClick={session.disconnect}
          className="rounded-lg border border-border bg-background px-3 py-2 text-xs font-medium text-muted hover:text-foreground"
        >
          Cancel
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-start gap-2">
      <div role="status" className="flex items-center gap-2 text-xs text-muted">
        <UserCircle className="h-4 w-4" />

        <span>Not connected</span>
      </div>

      <form
        onSubmit={handleSubmit}
        className="flex flex-wrap items-center gap-2"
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
          className="w-full min-w-0 rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted focus:border-accent sm:w-56"
        />

        <button
          type="submit"
          className="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-background transition-colors hover:bg-accent/80"
        >
          Connect
        </button>
      </form>

      {session.error !== null && (
        <p role="alert" className="text-xs text-danger">
          {errorMessages[session.error]}
        </p>
      )}
    </div>
  );
}
