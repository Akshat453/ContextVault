/**
 * App — Root component with routing and global providers.
 *
 * Layout structure:
 *   <ToastProvider>        ← Global toast notifications
 *     <BrowserRouter>
 *       <Layout>            ← Sidebar + Header + Content area
 *         <Routes>          ← Page components
 *       </Layout>
 *     </BrowserRouter>
 *   </ToastProvider>
 */
import React, { createContext, useState, useEffect } from 'react';
import { BrowserRouter, Navigate, Routes, Route } from 'react-router-dom';
import { Layout } from './components/Sidebar';
import { ToastProvider, useToast } from './components/Toast';
import SearchView from './pages/SearchView';
import DocumentsView from './pages/DocumentsView';
import AnalyticsView from './pages/AnalyticsView';
import OrgSettingsView from './pages/OrgSettingsView';
import OrgSetupView from './pages/OrgSetupView';
import LoginView from './pages/LoginView';
import { getCurrentUser, getDocumentDetail, getOrgConfig, hasStoredAuthTokens, loginUser, logoutUser } from './services/api';

// Create the context for Organization Configuration
export const OrgConfigContext = createContext({
  configured: false,
  configData: null,
  refreshConfig: () => {}
});

export const AuthContext = createContext({
  user: null,
  authLoading: true,
  login: async () => ({ error: 'Not implemented' }),
  logout: async () => {},
  refreshProfile: async () => {},
});

const PENDING_DOCUMENTS_STORAGE_KEY = 'ks_pending_document_ids';

function loadPendingDocumentIds() {
  try {
    const raw = localStorage.getItem(PENDING_DOCUMENTS_STORAGE_KEY);
    const parsed = JSON.parse(raw || '[]');
    return Array.isArray(parsed) ? parsed : [];
  } catch (_) {
    return [];
  }
}

function persistPendingDocumentIds(ids) {
  localStorage.setItem(PENDING_DOCUMENTS_STORAGE_KEY, JSON.stringify(ids));
}

export const PendingDocumentsContext = createContext({
  pendingDocumentIds: [],
  addPendingDocument: () => {},
  removePendingDocument: () => {},
});

function FullScreenLoader() {
  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center">
      <div className="flex items-center gap-3 text-slate-400 text-sm">
        <div className="w-5 h-5 border-2 border-slate-700 border-t-sky-400 rounded-full animate-spin" />
        Loading your workspace...
      </div>
    </div>
  );
}

function RoleRoute({ user, allowedRoles, children }) {
  if (!user) return <Navigate to="/" replace />;
  if (!allowedRoles.includes(user.role)) {
    return <Navigate to="/" replace />;
  }
  return children;
}

function GlobalPendingDocumentPoller() {
  const { addToast } = useToast();
  const { pendingDocumentIds, removePendingDocument } = React.useContext(PendingDocumentsContext);

  useEffect(() => {
    if (!pendingDocumentIds.length) return undefined;

    const pollPendingDocuments = async () => {
      for (const documentId of pendingDocumentIds) {
        const { data, error, status } = await getDocumentDetail(documentId);

        if (status === 404) {
          removePendingDocument(documentId);
          window.dispatchEvent(new CustomEvent('documents:refresh'));
          continue;
        }

        if (error || !data) continue;

        if (data.status === 'indexed') {
          removePendingDocument(documentId);
          addToast(`"${data.title}" finished indexing.`, 'success');
          window.dispatchEvent(new CustomEvent('documents:refresh'));
        } else if (data.status === 'failed') {
          removePendingDocument(documentId);
          addToast(
            data.error_message
              ? `"${data.title}" failed: ${data.error_message}`
              : `"${data.title}" failed during processing.`,
            'error'
          );
          window.dispatchEvent(new CustomEvent('documents:refresh'));
        }
      }
    };

    pollPendingDocuments();
    const intervalId = window.setInterval(pollPendingDocuments, 3000);
    return () => window.clearInterval(intervalId);
  }, [pendingDocumentIds, removePendingDocument, addToast]);

  return null;
}

export default function App() {
  const [orgConfig, setOrgConfig] = useState({ configured: false, configData: null });
  const [user, setUser] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [loginLoading, setLoginLoading] = useState(false);
  const [pendingDocumentIds, setPendingDocumentIds] = useState(() => loadPendingDocumentIds());

  useEffect(() => {
    persistPendingDocumentIds(pendingDocumentIds);
  }, [pendingDocumentIds]);

  const fetchConfig = async (activeUser = user) => {
    if (!activeUser || activeUser.role !== 'admin') {
      setOrgConfig({ configured: false, configData: null });
      return;
    }
    const { data, error } = await getOrgConfig();
    if (!error && data?.configured) {
      setOrgConfig({ configured: true, configData: data });
    } else {
      setOrgConfig({ configured: false, configData: null });
    }
  };

  useEffect(() => {
    async function bootstrapAuth() {
      if (!hasStoredAuthTokens()) {
        setAuthLoading(false);
        return;
      }

      const { data } = await getCurrentUser();
      if (data) {
        setUser(data);
        await fetchConfig(data);
      } else {
        setUser(null);
        setOrgConfig({ configured: false, configData: null });
      }
      setAuthLoading(false);
    }

    bootstrapAuth();
  }, []);

  const handleLogin = async (username, password) => {
    setLoginLoading(true);
    const { data, error } = await loginUser(username, password);
    if (error) {
      setLoginLoading(false);
      return { error };
    }

    const loggedInUser = data?.user;
    if (loggedInUser) {
      setUser(loggedInUser);
      await fetchConfig(loggedInUser);
    } else {
      const me = await getCurrentUser();
      if (me.data) {
        setUser(me.data);
        await fetchConfig(me.data);
      }
    }
    setLoginLoading(false);
    return { error: null };
  };

  const handleLogout = async () => {
    await logoutUser();
    setUser(null);
    setOrgConfig({ configured: false, configData: null });
  };

  const refreshProfile = async () => {
    const { data } = await getCurrentUser();
    setUser(data || null);
    await fetchConfig(data || null);
  };

  const addPendingDocument = (documentId) => {
    if (!documentId) return;
    setPendingDocumentIds((current) => (
      current.includes(documentId) ? current : [...current, documentId]
    ));
  };

  const removePendingDocument = (documentId) => {
    setPendingDocumentIds((current) => current.filter((id) => id !== documentId));
  };

  if (authLoading) {
    return <FullScreenLoader />;
  }

  if (!user) {
    return (
      <ToastProvider>
        <LoginView onLogin={handleLogin} loading={loginLoading} />
      </ToastProvider>
    );
  }

  return (
    <AuthContext.Provider value={{ user, authLoading: false, login: handleLogin, logout: handleLogout, refreshProfile }}>
      <OrgConfigContext.Provider value={{ ...orgConfig, refreshConfig: () => fetchConfig(user) }}>
        <PendingDocumentsContext.Provider value={{ pendingDocumentIds, addPendingDocument, removePendingDocument }}>
          <ToastProvider>
            <GlobalPendingDocumentPoller />
            <BrowserRouter>
              <Layout>
                <Routes>
                  <Route path="/" element={<SearchView />} />
                  <Route
                    path="/documents"
                    element={
                      <RoleRoute user={user} allowedRoles={['admin', 'editor']}>
                        <DocumentsView />
                      </RoleRoute>
                    }
                  />
                  <Route
                    path="/analytics"
                    element={
                      <RoleRoute user={user} allowedRoles={['admin', 'editor']}>
                        <AnalyticsView />
                      </RoleRoute>
                    }
                  />
                  <Route
                    path="/org-settings"
                    element={
                      <RoleRoute user={user} allowedRoles={['admin']}>
                        <OrgSettingsView />
                      </RoleRoute>
                    }
                  />
                  <Route
                    path="/org-setup"
                    element={
                      <RoleRoute user={user} allowedRoles={['admin']}>
                        <OrgSetupView />
                      </RoleRoute>
                    }
                  />
                </Routes>
              </Layout>
            </BrowserRouter>
          </ToastProvider>
        </PendingDocumentsContext.Provider>
      </OrgConfigContext.Provider>
    </AuthContext.Provider>
  );
}
