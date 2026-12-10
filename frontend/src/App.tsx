import { Navigate, Route, Routes } from "react-router-dom";
import AppLayout from "./components/layout/AppLayout";
import IncidentDetailPage from "./pages/IncidentDetailPage";
import IncidentsPage from "./pages/IncidentsPage";
import InvestigationResultPage from "./pages/InvestigationResultPage";
import OverviewPage from "./pages/OverviewPage";
import RemediationResultPage from "./pages/RemediationResultPage";
import RemediationPage from "./pages/RemediationPage";
import WorkspacePage from "./pages/WorkspacePage";
import { OperatorSessionProvider } from "./features/auth/OperatorSessionProvider";
import InvestigationsPage from "./pages/InvestigationsPage";
import RemediationReviewPage from "./pages/RemediationReviewPage";
import ExecutionResultPage from "./pages/ExecutionResultPage";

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

          <Route path="remediation" element={<RemediationPage />} />

          <Route
            path="remediation/:attemptId"
            element={<RemediationResultPage />}
          />

          <Route
            path="remediation/:attemptId/review"
            element={<RemediationReviewPage />}
          />

          <Route
            path="executions/:executionId"
            element={<ExecutionResultPage />}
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
