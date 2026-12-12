import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { AuthProvider, useAuth } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { AccountPage } from "./pages/AccountPage";
import {
  AccountSecurityPage,
  EnrollmentGate,
} from "./pages/AccountSecurityPage";
import { AccountsPage } from "./pages/AccountsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { JobsPage } from "./pages/JobsPage";
import { LoginPage } from "./pages/LoginPage";
import { MailTrafficPage } from "./pages/MailTrafficPage";
import { MonitoringPage } from "./pages/MonitoringPage";
import { ArchivesPage } from "./pages/ArchivesPage";
import { LogsPage } from "./pages/LogsPage";
import { MigrationBatchPage } from "./pages/MigrationBatchPage";
import { MigrationsPage } from "./pages/MigrationsPage";
import { PoliciesPage } from "./pages/PoliciesPage";
import { RestorePage } from "./pages/RestorePage";
import { CarbonioUpgradePage } from "./pages/CarbonioUpgradePage";
import { SettingsPage } from "./pages/SettingsPage";
import { BlockingPage } from "./pages/BlockingPage";
import { ContactsExportPage } from "./pages/ContactsExportPage";
import { ListsPage } from "./pages/ListsPage";
import { SignaturesPage } from "./pages/SignaturesPage";
import { DocumentationPage } from "./pages/DocumentationPage";
import { OrgUnitsPage } from "./pages/OrgUnitsPage";
import { UsersPage } from "./pages/UsersPage";
import { MailboxesPage } from "./pages/MailboxesPage";

/** Comptes: the full page, or for an entity manager the mailboxes of its structures only. */
function Accounts() {
  const { entityOnly } = useAuth();
  return entityOnly ? <MailboxesPage /> : <AccountsPage />;
}

/** The dashboard, or the mailboxes for an entity manager (nothing else is theirs). */
function Home() {
  const { entityOnly } = useAuth();
  return entityOnly ? <Navigate to="/accounts" replace /> : <DashboardPage />;
}

export function AppRoutes() {
  const { t } = useTranslation();
  const { user, loading } = useAuth();
  if (loading) return <p className="muted center">{t("loading")}</p>;
  if (!user) return <LoginPage />;
  if (user.totp_enrollment_required) return <EnrollmentGate />;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="mailboxes" element={<Navigate to="/accounts" replace />} />
        <Route path="accounts" element={<Accounts />} />
        <Route path="accounts/:id" element={<AccountPage />} />
        <Route
          path="accounts/:id/snapshots/:snapshotId/restore"
          element={<RestorePage />}
        />
        <Route path="jobs" element={<JobsPage />} />
        <Route path="policies" element={<PoliciesPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="carbonio-upgrade" element={<CarbonioUpgradePage />} />
        <Route path="migrations" element={<MigrationsPage />} />
        <Route path="mail" element={<MailTrafficPage />} />
        <Route path="monitoring" element={<MonitoringPage />} />
        <Route path="archives" element={<ArchivesPage />} />
        <Route path="logs" element={<LogsPage />} />
        <Route path="users" element={<UsersPage />} />
        <Route
          path="standby"
          element={<Navigate to="/settings?tab=standby" replace />}
        />
        <Route
          path="rebuild"
          element={<Navigate to="/settings?tab=rebuild" replace />}
        />
        <Route path="contacts-export" element={<ContactsExportPage />} />
        <Route path="lists" element={<ListsPage />} />
        <Route path="signatures" element={<SignaturesPage />} />
        <Route path="documentation" element={<DocumentationPage />} />
        <Route path="structures" element={<OrgUnitsPage />} />
        <Route path="blocking" element={<BlockingPage />} />
        <Route path="me" element={<AccountSecurityPage />} />
        <Route path="migrations/:id" element={<MigrationBatchPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </BrowserRouter>
  );
}
