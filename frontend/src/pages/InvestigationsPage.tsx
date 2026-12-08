import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import InvestigationExplorer from "../features/investigations/InvestigationExplorer";
import WorkspacePage from "./WorkspacePage";

export default function InvestigationsPage() {
  const { token } = useOperatorSessionContext();

  const description =
    "Review AI-generated hypotheses, operational evidence and investigation limitations.";

  if (token === null) {
    return <WorkspacePage title="Investigations" description={description} />;
  }

  return (
    <div className="mx-auto max-w-400">
      <PageHeading title="Investigations" description={description} />

      <InvestigationExplorer token={token} />
    </div>
  );
}
