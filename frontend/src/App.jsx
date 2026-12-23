import { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { ThemeProvider } from "./context/ThemeContext";
import LoadingIndicator from "./components/LoadingIndicator";

const LandingPage = lazy(() => import("./pages/LandingPage"));
const LoginPage = lazy(() => import("./pages/LoginPage"));
const RegisterPage = lazy(() => import("./pages/RegisterPage"));
const DashboardPage = lazy(() => import("./pages/DashboardPage"));
const DocumentLibraryPage = lazy(() => import("./pages/DocumentLibraryPage"));
const AIChatWorkspacePage = lazy(() => import("./pages/AIChatWorkspacePage"));
const PDFViewerPage = lazy(() => import("./pages/PDFViewerPage"));
const AISummariesPage = lazy(() => import("./pages/AISummariesPage"));
const DocumentComparisonPage = lazy(() =>
  import("./pages/DocumentComparisonPage")
);
const CollectionsPage = lazy(() => import("./pages/CollectionsPage"));
const ChatHistoryPage = lazy(() => import("./pages/ChatHistoryPage"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));
const ProfilePage = lazy(() => import("./pages/ProfilePage"));

export default function App() {
  return (
    <ThemeProvider>
      <BrowserRouter>
        <Suspense
          fallback={
            <div className="flex min-h-screen items-center justify-center bg-[var(--bg-canvas)]">
              <LoadingIndicator label="Loading DocuMind AI..." variant="page" />
            </div>
          }
        >
          <Routes>
            <Route path="/" element={<LandingPage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/documents" element={<DocumentLibraryPage />} />
            <Route path="/chat" element={<AIChatWorkspacePage />} />
            <Route path="/viewer" element={<PDFViewerPage />} />
            <Route path="/summaries" element={<AISummariesPage />} />
            <Route path="/compare" element={<DocumentComparisonPage />} />
            <Route path="/collections" element={<CollectionsPage />} />
            <Route path="/history" element={<ChatHistoryPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/profile" element={<ProfilePage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </BrowserRouter>
    </ThemeProvider>
  );
}
