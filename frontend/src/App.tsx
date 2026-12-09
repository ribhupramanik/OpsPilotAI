import { Navigate, Route, Routes } from "react-router-dom";
import AppLayout from "./components/layout/AppLayout";
import IncidentDetailPage from "./pages/IncidentDetailPage";
import IncidentsPage from "./pages/IncidentsPage";
import InvestigationResultPage from "./pages/InvestigationResultPage";
import OverviewPage from "./pages/OverviewPage";
import RemediationResultPage from "./pages/RemediationResultPage";
import WorkspacePage from "./pages/WorkspacePage";
import { OperatorSessionProvider } from "./features/auth/OperatorSessionProvider";
import InvestigationsPage from "./pages/InvestigationsPage";

export default function App() {
  return (
    <OperatorSessionProvider>
      <Routes>
        <Route element={<AppLayout />}>
          <Route index element={<OverviewPage />} />

          <Route path="incidents" element={<IncidentsPage />} />

          <Route
            path="incidents/:incidentId"
            element={<IncidentDetailPage />}
          />

          <Route path="investigations" element={<InvestigationsPage />} />

          <Route
            path="investigations/:investigationId"
            element={<InvestigationResultPage />}
          />

          <Route
            path="remediation"
            element={
              <WorkspacePage
                title="Remediation"
                description="Review remediation proposals, risk classifications and authorization decisions."
              />
            }
          />

          <Route
            path="remediation/:attemptId"
            element={<RemediationResultPage />}
          />

          <Route
            path="recovery"
            element={
              <WorkspacePage
                title="Recovery"
                description="Track execution progress, recovery attempts and independent verification."
              />
            }
          />

          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </OperatorSessionProvider>
  );
}
