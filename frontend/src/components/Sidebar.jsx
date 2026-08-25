/**
 * Sidebar — Fixed left navigation panel (replaces top navbar).
 *
 * DESIGN DECISIONS:
 *   - 240px wide: standard sidebar width (matches Notion, Linear, VSCode)
 *   - Fixed position: always visible while scrolling content
 *   - Active item: left blue border + light blue bg (Linear-style indicator)
 *   - Collapses to 64px icon-only on mobile (<768px)
 *   - Logo at top with brand name
 *   - Keyboard shortcut hint in the search link (⌘K)
 */
import { NavLink, useLocation } from 'react-router-dom';
import { Search, FileText, BarChart3, Zap, PanelLeftClose, PanelLeft, Settings, Building2, LogOut } from 'lucide-react';
import { useState, useContext } from 'react';
import { AuthContext, OrgConfigContext } from '../App';

const navItems = [
  { to: '/', label: 'Search', icon: Search, shortcut: '⌘K' },
  { to: '/documents', label: 'Documents', icon: FileText },
  { to: '/analytics', label: 'Analytics', icon: BarChart3 },
];

const adminNavItems = [
  { to: '/org-settings', label: 'Org Settings', icon: Settings },
  { to: '/org-setup', label: 'Org Setup', icon: Building2 },
];

// Map paths to page titles for the top header
export const PAGE_TITLES = {
  '/': 'Search',
  '/documents': 'Documents',
  '/analytics': 'Analytics',
  '/org-settings': 'Org Settings',
  '/org-setup': 'Org Setup',
};

export default function Sidebar() {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  // Fetch isConfigured from context to determine if we show the orange action dot
  const { configured } = useContext(OrgConfigContext);
  const { user, logout } = useContext(AuthContext);
  const isAdmin = user?.role === 'admin';
  const canManageDocuments = user?.role === 'admin' || user?.role === 'editor';
  const canViewAnalytics = user?.role === 'admin' || user?.role === 'editor';
  const visibleNavItems = navItems.filter((item) => {
    if (item.to === '/documents') return canManageDocuments;
    if (item.to === '/analytics') return canViewAnalytics;
    return true;
  });
  const visibleAdminItems = isAdmin ? adminNavItems : [];

  return (
    <>
      {/* ---- Sidebar ---- */}
      <aside
        className={`fixed top-0 left-0 h-screen bg-slate-900/80 backdrop-blur-md border-r border-slate-800/60 z-40 flex flex-col transition-all duration-300 ${
          collapsed ? 'w-[64px]' : 'w-[240px]'
        }`}
      >
        {/* Logo section */}
        <div className="flex items-center gap-3 px-4 h-16 border-b border-slate-800/60 flex-shrink-0">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-indigo-500 to-purple-600 flex items-center justify-center flex-shrink-0">
            <Zap className="w-4 h-4 text-white" />
          </div>
          {!collapsed && (
            <span className="text-white font-semibold text-sm tracking-tight truncate">
              KnowledgeSearch
            </span>
          )}
        </div>

        {/* Nav items */}
        <nav className="flex-1 py-4 px-2 space-y-1">
          {visibleNavItems.map(item => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  `group flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-200 relative ${
                    isActive
                      ? 'bg-indigo-500/10 text-indigo-400'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/60'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    {isActive && (
                      <div className="absolute left-0 top-1/2 -translate-y-1/2 w-[3px] h-6 bg-indigo-500 rounded-r-full" />
                    )}
                    <Icon className="w-[18px] h-[18px] flex-shrink-0" />
                    {!collapsed && (
                      <>
                        <span className="flex-1">{item.label}</span>
                        {item.shortcut && (
                          <kbd className="hidden lg:inline-flex px-1.5 py-0.5 text-[10px] font-mono text-slate-500 bg-slate-800 border border-slate-700 rounded">
                            {item.shortcut}
                          </kbd>
                        )}
                      </>
                    )}
                  </>
                )}
              </NavLink>
            );
          })}

          <div className="pt-4 pb-1">
            {visibleAdminItems.length > 0 && !collapsed && <div className="px-3 mb-2 text-[10px] font-semibold text-slate-500 uppercase tracking-wider">Admin</div>}
            {visibleAdminItems.length > 0 && collapsed && <div className="w-full h-px bg-slate-800 my-2" />}
          </div>

          {visibleAdminItems.map(item => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  `group flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-200 relative ${
                    isActive
                      ? 'bg-indigo-500/10 text-indigo-400'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/60'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    {isActive && (
                      <div className="absolute left-0 top-1/2 -translate-y-1/2 w-[3px] h-6 bg-indigo-500 rounded-r-full" />
                    )}
                    <div className="relative">
                      <Icon className="w-[18px] h-[18px] flex-shrink-0" />
                      {!configured && (
                        <div className="absolute -top-1 -right-1 w-2 h-2 rounded-full bg-orange-500 border border-slate-900" />
                      )}
                    </div>
                    {!collapsed && <span className="flex-1">{item.label}</span>}
                  </>
                )}
              </NavLink>
            );
          })}
        </nav>

        {/* Collapse toggle — bottom of sidebar */}
        <div className="p-2 border-t border-slate-800/60 flex-shrink-0 space-y-2">
          <div className={`rounded-xl border border-slate-800/80 bg-slate-900/60 px-3 py-2 ${collapsed ? 'text-center' : ''}`}>
            <p className="text-xs font-semibold text-slate-200 truncate">{user?.username}</p>
            {!collapsed && <p className="text-[11px] text-slate-500 capitalize">{user?.role}{user?.team ? ` • ${user.team}` : ''}</p>}
          </div>
          <button
            onClick={logout}
            className="w-full flex items-center justify-center gap-2 px-3 py-2 text-slate-500 hover:text-slate-200 hover:bg-slate-800/60 rounded-lg transition-all text-xs"
            title="Sign out"
          >
            <LogOut className="w-4 h-4" />
            {!collapsed && <span>Sign Out</span>}
          </button>
          <button
            onClick={() => setCollapsed(!collapsed)}
            className="w-full flex items-center justify-center gap-2 px-3 py-2 text-slate-500 hover:text-slate-300 hover:bg-slate-800/60 rounded-lg transition-all text-xs"
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? <PanelLeft className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
            {!collapsed && <span>Collapse</span>}
          </button>
        </div>
      </aside>

      {/* ---- Top Header Bar ---- */}
      <header
        className={`fixed top-0 right-0 h-16 bg-slate-950/80 backdrop-blur-md border-b border-slate-800/60 z-30 flex items-center justify-between px-8 transition-all duration-300 ${
          collapsed ? 'left-[64px]' : 'left-[240px]'
        }`}
      >
        <h1 className="text-lg font-semibold text-slate-100">
          {PAGE_TITLES[location.pathname] || 'Search'}
        </h1>
        <div className="flex items-center gap-3">
          <kbd className="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-mono text-slate-500 bg-slate-800/60 border border-slate-700/50 rounded-lg">
            <span className="text-[11px]">⌘</span>K
            <span className="text-slate-600 ml-1">Quick Search</span>
          </kbd>
        </div>
      </header>

      {/* ---- Main Content Spacer ---- */}
      {/* This invisible div pushes page content to the right of the sidebar
          and below the header. Without it, content would be hidden behind
          the fixed sidebar/header. */}
    </>
  );
}

/**
 * Layout — wraps page content with proper offset for sidebar + header.
 * Every page component should be wrapped in this.
 */
export function Layout({ children }) {
  return (
    <div className="min-h-screen bg-slate-950">
      <Sidebar />
      {/* Main area — offset left by sidebar width, top by header height.
          The pl-[240px] matches sidebar width. We use the group selector
          to handle the collapsed state from the parent. For simplicity,
          we default to the expanded width and let the sidebar handle its
          own collapsed state visually. Content adapts naturally because
          the sidebar is fixed. */}
      <main className="pl-[240px] pt-16 min-h-screen">
        <div className="page-enter p-8">
          {children}
        </div>
      </main>
    </div>
  );
}
