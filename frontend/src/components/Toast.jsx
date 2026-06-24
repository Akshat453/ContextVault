/**
 * Toast Notification System — Global toast context + provider.
 *
 * DESIGN DECISIONS:
 *   - Bottom-right position: standard placement users expect (like Slack, Linear)
 *   - Max 3 visible: prevents screen clutter
 *   - Auto-dismiss with shrinking timer bar: gives visual urgency cue
 *   - 4 types (success/error/warning/info) each with distinct colour
 *
 * Usage:
 *   import { useToast } from '../components/Toast';
 *   const { addToast } = useToast();
 *   addToast('Document uploaded!', 'success');
 */
import { createContext, useContext, useState, useCallback } from 'react';
import { X, CheckCircle2, AlertCircle, AlertTriangle, Info } from 'lucide-react';

const ToastContext = createContext(null);

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error('useToast must be used within ToastProvider');
  return ctx;
}

const ICONS = {
  success: CheckCircle2,
  error: AlertCircle,
  warning: AlertTriangle,
  info: Info,
};

const COLORS = {
  success: { bg: 'bg-emerald-500/10', border: 'border-emerald-500/30', icon: 'text-emerald-400', bar: 'bg-emerald-500' },
  error:   { bg: 'bg-red-500/10',     border: 'border-red-500/30',     icon: 'text-red-400',     bar: 'bg-red-500' },
  warning: { bg: 'bg-amber-500/10',   border: 'border-amber-500/30',   icon: 'text-amber-400',   bar: 'bg-amber-500' },
  info:    { bg: 'bg-blue-500/10',    border: 'border-blue-500/30',    icon: 'text-blue-400',    bar: 'bg-blue-500' },
};

let toastIdCounter = 0;

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);

  const removeToast = useCallback((id) => {
    setToasts(prev => prev.filter(t => t.id !== id));
  }, []);

  const addToast = useCallback((message, type = 'info', duration = 4000) => {
    const id = ++toastIdCounter;
    const toast = { id, message, type, duration };

    setToasts(prev => {
      // Max 3 visible — remove oldest if needed
      const next = [...prev, toast];
      return next.length > 3 ? next.slice(-3) : next;
    });

    // Auto-dismiss
    setTimeout(() => removeToast(id), duration);

    return id;
  }, [removeToast]);

  return (
    <ToastContext.Provider value={{ addToast, removeToast }}>
      {children}

      {/* Toast container — fixed bottom-right, z-50 above everything */}
      <div className="fixed bottom-6 right-6 z-50 flex flex-col gap-3 pointer-events-none">
        {toasts.map(toast => {
          const Icon = ICONS[toast.type] || ICONS.info;
          const c = COLORS[toast.type] || COLORS.info;

          return (
            <div
              key={toast.id}
              className={`toast-enter pointer-events-auto flex items-start gap-3 min-w-[320px] max-w-[420px] p-4 rounded-xl border backdrop-blur-sm shadow-2xl ${c.bg} ${c.border}`}
            >
              <Icon className={`w-5 h-5 flex-shrink-0 mt-0.5 ${c.icon}`} />
              <p className="flex-1 text-sm text-slate-200 leading-relaxed">{toast.message}</p>
              <button
                onClick={() => removeToast(toast.id)}
                className="text-slate-500 hover:text-slate-300 transition-colors flex-shrink-0"
              >
                <X className="w-4 h-4" />
              </button>
              {/* Timer bar — shrinks over the toast duration */}
              <div className="absolute bottom-0 left-0 right-0 h-0.5 rounded-b-xl overflow-hidden">
                <div
                  className={`h-full ${c.bar}`}
                  style={{
                    animation: `shrink ${toast.duration}ms linear forwards`,
                  }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}
