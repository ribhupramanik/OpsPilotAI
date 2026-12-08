import PageHeading from "../components/ui/PageHeading";
import { useOperatorSessionContext } from "../features/auth/operatorSessionContext";
import IncidentExplorer from "../features/incidents/IncidentExplorer";
import WorkspacePage from "./WorkspacePage";

const title = "Incidents";

const description =
  "Explore detected operational incidents and their supporting evidence.";

export default function IncidentsPage() {
  const { token } = useOperatorSessionContext();

  if (token === null) {
    return <WorkspacePage title={title} description={description} />;
  }

  return (
    <div className="mx-auto max-w-400">
      <PageHeading title={title} description={description} />

      <IncidentExplorer token={token} />
    </div>
  );
}
