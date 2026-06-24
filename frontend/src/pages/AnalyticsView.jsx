/**
 * AnalyticsView — Dashboard showing search performance metrics.
 *
 * DESIGN DECISIONS:
 *   - 5 summary cards in a row: instant KPI overview at a glance
 *   - Area chart (not line): filled area feels more substantial, shows volume
 *   - Date range toggle (7d/30d/90d): quick time filtering without a date picker
 *   - Horizontal bar chart: better for query text labels (more horizontal space)
 *   - Heatmap matrix: cell color intensity = document count at a glance
 *   - Confidence trend with threshold line: clear visual of quality over time
 */
import { useState, useEffect } from 'react';
import {
  AreaChart, Area, BarChart, Bar,
  LineChart, Line, ReferenceLine,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
} from 'recharts';
import {
  Search as SearchIcon, ThumbsUp, Zap, Target, FileText, AlertTriangle,
  TrendingUp, TrendingDown,
} from 'lucide-react';
import {
  getAnalyticsSummary, getSearchVolume,
  getTopQueries, getDocumentCoverage, getConfidenceTrend,
} from '../services/api';

// ─── Custom Tooltip ───────────────────────────────────────────────────────────
function ChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-slate-800 border border-slate-700 rounded-xl px-4 py-3 shadow-2xl">
      <p className="text-xs text-slate-400 mb-1">{label}</p>
      {payload.map((p, i) => (
        <p key={i} className="text-sm text-white font-semibold">
          {p.name}: {typeof p.value === 'number' ? p.value.toFixed(2) : p.value}
        </p>
      ))}
    </div>
  );
}

// ─── Metric Card ──────────────────────────────────────────────────────────────
function MetricCard({ icon: Icon, label, value, subtext, iconColor }) {
  return (
    <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-5 hover:border-slate-700/80 transition-all">
      <div className="flex items-center justify-between mb-3">
        <div className={`w-9 h-9 rounded-xl flex items-center justify-center ${iconColor}`}>
          <Icon className="w-4 h-4" />
        </div>
      </div>
      <p className="text-2xl font-bold text-white mb-0.5">{value}</p>
      <p className="text-xs text-slate-500 font-medium">{label}</p>
      {subtext && <p className="text-[10px] text-slate-600 mt-1">{subtext}</p>}
    </div>
  );
}

// ─── Skeleton ─────────────────────────────────────────────────────────────────
function DashboardSkeleton() {
  return (
    <div className="space-y-6 animate-pulse">
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-4">
        {[1,2,3,4,5].map(i => (
          <div key={i} className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-5 space-y-3">
            <div className="skeleton w-9 h-9 rounded-xl" />
            <div className="skeleton h-6 w-16" />
            <div className="skeleton h-3 w-24" />
          </div>
        ))}
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-6">
          <div className="skeleton h-4 w-40 mb-4" />
          <div className="skeleton h-[280px] w-full rounded-xl" />
        </div>
        <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-6">
          <div className="skeleton h-4 w-32 mb-4" />
          <div className="skeleton h-[280px] w-full rounded-xl" />
        </div>
      </div>
    </div>
  );
}

// ─── Heatmap Cell ─────────────────────────────────────────────────────────────
function HeatmapCell({ value }) {
  if (value === 0) {
    return (
      <td className="px-3 py-2.5 text-center">
        <span className="inline-flex items-center justify-center w-8 h-8 rounded-lg bg-red-500/10 text-red-400/50">
          <AlertTriangle className="w-3.5 h-3.5" />
        </span>
      </td>
    );
  }

  // Color intensity based on count: 1-2 = light, 3+ = dark
  const intensity = value >= 3 ? 'bg-indigo-500/40 text-indigo-200' : 'bg-indigo-500/15 text-indigo-400';

  return (
    <td className="px-3 py-2.5 text-center">
      <span className={`inline-flex items-center justify-center w-8 h-8 rounded-lg text-xs font-bold ${intensity}`}>
        {value}
      </span>
    </td>
  );
}

// ═══════════════════════════════════════════════════════════════════════════════
// MAIN ANALYTICS VIEW
// ═══════════════════════════════════════════════════════════════════════════════
export default function AnalyticsView() {
  const [summary, setSummary] = useState(null);
  const [volume, setVolume] = useState([]);
  const [topQueries, setTopQueries] = useState([]);
  const [coverage, setCoverage] = useState([]);
  const [confTrend, setConfTrend] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [volumeDays, setVolumeDays] = useState(30);

  // Fetch all data
  useEffect(() => {
    async function fetchAll() {
      setLoading(true);
      const [s, v, q, c, t] = await Promise.all([
        getAnalyticsSummary(),
        getSearchVolume(volumeDays),
        getTopQueries(),
        getDocumentCoverage(),
        getConfidenceTrend(30),
      ]);
      if (s.error) { setError(s.error); setLoading(false); return; }
      setSummary(s.data);
      setVolume(v.data || []);
      setTopQueries(q.data || []);
      setCoverage(c.data || []);
      setConfTrend(t.data || []);
      setLoading(false);
    }
    fetchAll();
  }, [volumeDays]);

  if (loading) return <DashboardSkeleton />;

  if (error) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <div className="p-6 bg-red-500/10 border border-red-500/30 rounded-2xl text-red-400 max-w-md text-center">
          <AlertTriangle className="w-8 h-8 mx-auto mb-3 opacity-60" />
          <p className="font-semibold mb-1">Failed to load analytics</p>
          <p className="text-sm opacity-70">{error}</p>
        </div>
      </div>
    );
  }

  const docCategories = ['adr', 'runbook', 'postmortem', 'wiki', 'readme'];

  return (
    <div className="max-w-7xl mx-auto space-y-6">

      {/* ── Summary Cards ── */}
      {summary && (
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-4">
          <MetricCard
            icon={SearchIcon}
            label="Total Searches"
            value={summary.total_searches}
            subtext={`${summary.searches_today} today`}
            iconColor="bg-indigo-500/15 text-indigo-400"
          />
          <MetricCard
            icon={ThumbsUp}
            label="Helpful Rate"
            value={`${summary.helpful_rate_percent}%`}
            subtext={`${summary.helpful_feedback_count} of ${summary.total_feedback_given}`}
            iconColor="bg-emerald-500/15 text-emerald-400"
          />
          <MetricCard
            icon={Zap}
            label="Avg Response Time"
            value={`${(summary.avg_response_time_ms / 1000).toFixed(1)}s`}
            iconColor="bg-amber-500/15 text-amber-400"
          />
          <MetricCard
            icon={Target}
            label="Avg Confidence"
            value={`${(summary.avg_confidence_score * 100).toFixed(0)}%`}
            iconColor="bg-purple-500/15 text-purple-400"
          />
          <MetricCard
            icon={FileText}
            label="Docs Indexed"
            value={summary.total_documents_indexed}
            iconColor="bg-cyan-500/15 text-cyan-400"
          />
        </div>
      )}

      {/* ── Charts Row ── */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">

        {/* Search Volume — Area Chart */}
        <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-6">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-sm font-semibold text-slate-400">Search Volume</h3>
            {/* Date range toggle */}
            <div className="flex items-center gap-1 bg-slate-800/60 rounded-lg p-0.5">
              {[7, 30, 90].map(d => (
                <button
                  key={d}
                  onClick={() => setVolumeDays(d)}
                  className={`px-2.5 py-1 text-[10px] font-semibold rounded-md transition-all ${
                    volumeDays === d
                      ? 'bg-indigo-600 text-white'
                      : 'text-slate-500 hover:text-slate-300'
                  }`}
                >
                  {d}d
                </button>
              ))}
            </div>
          </div>
          <ResponsiveContainer width="100%" height={280}>
            <AreaChart data={volume}>
              <defs>
                <linearGradient id="volumeGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#818cf8" stopOpacity={0.3} />
                  <stop offset="100%" stopColor="#818cf8" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="date" tick={{ fill: '#64748b', fontSize: 10 }} tickFormatter={d => d?.slice(5)} />
              <YAxis tick={{ fill: '#64748b', fontSize: 10 }} allowDecimals={false} />
              <Tooltip content={<ChartTooltip />} />
              <Area type="monotone" dataKey="count" name="Searches" stroke="#818cf8" strokeWidth={2} fill="url(#volumeGradient)" />
            </AreaChart>
          </ResponsiveContainer>
        </div>

        {/* Top Queries — Horizontal Bar Chart */}
        <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-6">
          <h3 className="text-sm font-semibold text-slate-400 mb-4">Top Queries</h3>
          {topQueries.length === 0 ? (
            <div className="flex items-center justify-center h-[280px] text-slate-600 text-sm">
              No search data yet
            </div>
          ) : (
            <ResponsiveContainer width="100%" height={280}>
              <BarChart data={topQueries} layout="vertical" margin={{ left: 10 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis type="number" tick={{ fill: '#64748b', fontSize: 10 }} allowDecimals={false} />
                <YAxis
                  type="category"
                  dataKey="query"
                  width={160}
                  tick={{ fill: '#94a3b8', fontSize: 10 }}
                  tickFormatter={q => q?.length > 25 ? q.slice(0, 25) + '…' : q}
                />
                <Tooltip content={<ChartTooltip />} />
                <Bar dataKey="count" name="Count" fill="#818cf8" radius={[0, 6, 6, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      {/* ── Bottom Row ── */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">

        {/* Document Coverage Heatmap */}
        <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-6">
          <div className="flex items-center gap-2 mb-4">
            <h3 className="text-sm font-semibold text-slate-400">Document Coverage</h3>
            <span className="text-[10px] text-red-400/60 flex items-center gap-1">
              <AlertTriangle className="w-3 h-3" /> = gap
            </span>
          </div>
          {coverage.length === 0 ? (
            <div className="flex items-center justify-center h-40 text-slate-600 text-sm">
              No indexed documents yet
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-[10px] text-slate-600 uppercase tracking-wider">
                    <th className="px-3 py-2 font-semibold">Team</th>
                    {docCategories.map(cat => (
                      <th key={cat} className="px-3 py-2 text-center font-semibold">{cat}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/40">
                  {coverage.map(row => (
                    <tr key={row.team} className="hover:bg-slate-800/20 transition-colors">
                      <td className="px-3 py-2.5 font-medium text-slate-300 text-xs">{row.team}</td>
                      {docCategories.map(cat => (
                        <HeatmapCell key={cat} value={row[cat] || 0} />
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Confidence Trend — Area Chart with threshold line */}
        <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-6">
          <h3 className="text-sm font-semibold text-slate-400 mb-4">Confidence Trend</h3>
          <ResponsiveContainer width="100%" height={280}>
            <AreaChart data={confTrend}>
              <defs>
                <linearGradient id="confGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#34d399" stopOpacity={0.3} />
                  <stop offset="100%" stopColor="#34d399" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="date" tick={{ fill: '#64748b', fontSize: 10 }} tickFormatter={d => d?.slice(5)} />
              <YAxis tick={{ fill: '#64748b', fontSize: 10 }} domain={[0, 1]} tickFormatter={v => `${(v*100).toFixed(0)}%`} />
              <Tooltip content={<ChartTooltip />} />
              {/* Threshold line at 0.5 — "minimum acceptable confidence" */}
              <ReferenceLine
                y={0.5}
                stroke="#ef4444"
                strokeDasharray="6 4"
                strokeWidth={1.5}
                label={{
                  value: 'Min acceptable',
                  position: 'right',
                  fill: '#ef4444',
                  fontSize: 10,
                }}
              />
              <Area type="monotone" dataKey="avg_confidence" name="Confidence" stroke="#34d399" strokeWidth={2} fill="url(#confGradient)" />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
