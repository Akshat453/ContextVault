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
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { Layout } from './components/Sidebar';
import { ToastProvider } from './components/Toast';
import SearchView from './pages/SearchView';
import DocumentsView from './pages/DocumentsView';
import AnalyticsView from './pages/AnalyticsView';
import OrgSettingsView from './pages/OrgSettingsView';
import OrgSetupView from './pages/OrgSetupView';
import { getOrgConfig } from './services/api';

// Create the context for Organization Configuration
export const OrgConfigContext = createContext({
  configured: false,
  configData: null,
  refreshConfig: () => {}
});

export default function App() {
  const [orgConfig, setOrgConfig] = useState({ configured: false, configData: null });

  const fetchConfig = async () => {
    const { data, error } = await getOrgConfig();
    if (!error && data?.configured) {
      setOrgConfig({ configured: true, configData: data });
    } else {
      setOrgConfig({ configured: false, configData: null });
    }
  };

  useEffect(() => {
    fetchConfig();
  }, []);

  return (
    <OrgConfigContext.Provider value={{ ...orgConfig, refreshConfig: fetchConfig }}>
      <ToastProvider>
        <BrowserRouter>
          <Layout>
            <Routes>
              <Route path="/" element={<SearchView />} />
              <Route path="/documents" element={<DocumentsView />} />
              <Route path="/analytics" element={<AnalyticsView />} />
              <Route path="/org-settings" element={<OrgSettingsView />} />
              <Route path="/org-setup" element={<OrgSetupView />} />
            </Routes>
          </Layout>
        </BrowserRouter>
      </ToastProvider>
    </OrgConfigContext.Provider>
  );
}
