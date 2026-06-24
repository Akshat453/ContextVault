import { NavLink } from 'react-router-dom';

const links = [
  { to: '/', label: 'Search', icon: '🔍' },
  { to: '/documents', label: 'Documents', icon: '📄' },
  { to: '/analytics', label: 'Analytics', icon: '📊' },
];

export default function Navbar() {
  return (
    <nav className="bg-gradient-to-r from-slate-900 to-slate-800 border-b border-slate-700/50 sticky top-0 z-50 backdrop-blur-sm">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex items-center justify-between h-16">
          {/* Logo / Brand */}
          <div className="flex items-center gap-3">
            <span className="text-2xl">⚡</span>
            <span className="text-white font-bold text-lg tracking-tight">
              KnowledgeSearch
            </span>
          </div>

          {/* Nav Links */}
          <div className="flex items-center gap-1">
            {links.map((link) => (
              <NavLink
                key={link.to}
                to={link.to}
                end={link.to === '/'}
                className={({ isActive }) =>
                  `px-4 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${
                    isActive
                      ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-500/25'
                      : 'text-slate-300 hover:text-white hover:bg-slate-700/50'
                  }`
                }
              >
                <span className="mr-1.5">{link.icon}</span>
                {link.label}
              </NavLink>
            ))}
          </div>
        </div>
      </div>
    </nav>
  );
}
