import { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { ThemeProvider } from "./context/ThemeContext";
import { AuthProvider } from "./context/AuthContext";
import ProtectedRoute from "./components/ProtectedRoute";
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
      <AuthProvider>
        <BrowserRouter>
          <Suspense
            fallback={
              <div className="flex min-h-screen items-center justify-center bg-[var(--bg-canvas)]">
                <LoadingIndicator label="Loading DocuSense AI..." variant="page" />
              </div>
            }
          >
            <Routes>
              <Route path="/" element={<LandingPage />} />
              <Route path="/login" element={<LoginPage />} />
              <Route path="/register" element={<RegisterPage />} />

              <Route
                path="/dashboard"
                element={
                  <ProtectedRoute>
                    <DashboardPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/documents"
                element={
                  <ProtectedRoute>
                    <DocumentLibraryPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/chat"
                element={
                  <ProtectedRoute>
                    <AIChatWorkspacePage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/viewer"
                element={
                  <ProtectedRoute>
                    <PDFViewerPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/summaries"
                element={
                  <ProtectedRoute>
                    <AISummariesPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/compare"
                element={
                  <ProtectedRoute>
                    <DocumentComparisonPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/collections"
                element={
                  <ProtectedRoute>
                    <CollectionsPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/history"
                element={
                  <ProtectedRoute>
                    <ChatHistoryPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/settings"
                element={
                  <ProtectedRoute>
                    <SettingsPage />
                  </ProtectedRoute>
                }
              />
              <Route
                path="/profile"
                element={
                  <ProtectedRoute>
                    <ProfilePage />
                  </ProtectedRoute>
                }
              />

              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Suspense>
        </BrowserRouter>
      </AuthProvider>
    </ThemeProvider>
  );
}
