/**
 * SearchView — AI-powered engineering knowledge search page.
 *
 * DESIGN DECISIONS:
 *   - Centered search bar (max 640px): focuses attention, like Perplexity/Google
 *   - Filter chips (not dropdowns): faster toggling, more scannable
 *   - Skeleton loader (not spinner): feels faster, shows what's coming
 *   - Answer card with sections: answer → confidence → sources → feedback
 *   - Citations as superscript badges: clickable, scrolls to source
 *   - Collapsible sources: reduces visual noise, expandable on demand
 *   - Ghost feedback buttons: unobtrusive, doesn't distract from answer
 */
import { useState, useEffect, useRef, useContext } from 'react';
import { AuthContext, OrgConfigContext } from '../App';
import {
  Search, Sparkles, ThumbsUp, ThumbsDown,
  ChevronDown, ChevronUp, Zap, ExternalLink, Code2, Copy,
} from 'lucide-react';
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter';
import { github } from 'react-syntax-highlighter/dist/esm/styles/hljs';
import { searchQuery, submitFeedback } from '../services/api';
import { useToast } from '../components/Toast';
import DocumentViewerModal from '../components/DocumentViewerModal';

// ─── Filter Chip Options ──────────────────────────────────────────────────────
const CATEGORIES = [
  { value: 'adr', label: 'ADR', color: 'bg-purple-500/15 text-purple-400 border-purple-500/30' },
  { value: 'runbook', label: 'Runbook', color: 'bg-blue-500/15 text-blue-400 border-blue-500/30' },
  { value: 'postmortem', label: 'Postmortem', color: 'bg-red-500/15 text-red-400 border-red-500/30' },
  { value: 'wiki', label: 'Wiki', color: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30' },
  { value: 'readme', label: 'README', color: 'bg-cyan-500/15 text-cyan-400 border-cyan-500/30' },
];

// ─── Category Badge Colors (reused in sources) ───────────────────────────────
const CAT_COLORS = {
  adr:        'bg-purple-500/15 text-purple-400 border-purple-500/30',
  runbook:    'bg-blue-500/15 text-blue-400 border-blue-500/30',
  postmortem: 'bg-red-500/15 text-red-400 border-red-500/30',
  wiki:       'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
  readme:     'bg-cyan-500/15 text-cyan-400 border-cyan-500/30',
};

const SOURCE_TABS = [
  { value: 'all', label: 'All' },
  { value: 'documents', label: 'Documents' },
  { value: 'code', label: 'Code' },
];

// ─── Skeleton Loader ──────────────────────────────────────────────────────────
function AnswerSkeleton() {
  return (
    <div className="mt-8 space-y-4 animate-pulse">
      {/* Answer block skeleton */}
      <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-6 space-y-3">
        <div className="skeleton h-4 w-3/4" />
        <div className="skeleton h-4 w-full" />
        <div className="skeleton h-4 w-5/6" />
        <div className="skeleton h-4 w-2/3" />
        <div className="skeleton h-4 w-4/5" />
      </div>
      {/* Confidence bar skeleton */}
      <div className="skeleton h-3 w-48 mx-auto" />
      {/* Sources skeleton */}
      <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-6 space-y-3">
        <div className="skeleton h-4 w-32" />
        <div className="skeleton h-16 w-full" />
        <div className="skeleton h-16 w-full" />
      </div>
    </div>
  );
}

// ─── Two-Signal Display ───────────────────────────────────────────────────────
// Replaces the single ConfidenceBar with two rows:
//   Row 1: Retrieval Confidence (from cross-encoder, BEFORE GPT)
//   Row 2: Faithfulness Score (from token overlap, AFTER GPT)
//   Below: Overall reliability (0.7 * retrieval + 0.3 * faithfulness)
function TwoSignalDisplay({ result }) {
  const retrieval = result.retrieval_confidence ?? result.confidence ?? 0;
  const faithfulness = result.faithfulness_score ?? 0;
  const overall = result.overall_reliability ?? retrieval;
  const retrievalLevel = (result.retrieval_level ?? 'low').toUpperCase();
  const faithLevel = (result.faithfulness_level ?? 'low').toUpperCase();

  const getBarColor = (score) => {
    if (score >= 0.7) return 'from-emerald-500 to-emerald-400';
    if (score >= 0.4) return 'from-amber-500 to-amber-400';
    return 'from-red-500 to-red-400';
  };
  const getLabelColor = (score) => {
    if (score >= 0.7) return 'text-emerald-400';
    if (score >= 0.4) return 'text-amber-400';
    return 'text-red-400';
  };

  return (
    <div className="space-y-3">
      {/* Row 1: Retrieval */}
      <div className="flex items-center gap-3">
        <span className="text-[11px] font-medium text-slate-500 w-24">Retrieval</span>
        <div className="flex-1 h-1.5 bg-slate-800 rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full bg-gradient-to-r ${getBarColor(retrieval)} transition-all duration-700`}
            style={{ width: `${Math.round(retrieval * 100)}%` }}
          />
        </div>
        <span className={`text-[11px] font-semibold ${getLabelColor(retrieval)} min-w-[90px] text-right`}>
          {Math.round(retrieval * 100)}%  {retrievalLevel}
        </span>
      </div>
      {/* Row 2: Faithfulness */}
      {!result.is_fallback && (
        <div className="flex items-center gap-3">
          <span className="text-[11px] font-medium text-slate-500 w-24">Faithfulness</span>
          <div className="flex-1 h-1.5 bg-slate-800 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full bg-gradient-to-r ${getBarColor(faithfulness)} transition-all duration-700`}
              style={{ width: `${Math.round(faithfulness * 100)}%` }}
            />
          </div>
          <span className={`text-[11px] font-semibold ${getLabelColor(faithfulness)} min-w-[90px] text-right`}>
            {Math.round(faithfulness * 100)}%  {faithLevel}
          </span>
        </div>
      )}
      {/* Overall reliability */}
      <p className="text-[11px] text-slate-600 text-right">
        Overall reliability: {Math.round(overall * 100)}%
      </p>
    </div>
  );
}

// ─── Render Answer with Clickable Citations ───────────────────────────────────
function AnswerText({ text, citations, onCitationClick }) {
  if (!text) return null;

  // Replace [1], [2], etc. with clickable blue badges
  const parts = text.split(/(\[\d+\])/g);
  return (
    <div className="text-slate-200 leading-relaxed whitespace-pre-wrap text-[15px]">
      {parts.map((part, i) => {
        const match = part.match(/^\[(\d+)\]$/);
        if (match) {
          const citation = citations?.[match[1]];
          const isGithub = citation?.source_type === 'github';
          return (
            <button
              key={i}
              onClick={() => onCitationClick(match[1])}
              className={`inline-flex items-center justify-center min-w-5 h-5 px-1 text-[10px] font-bold rounded-full align-super mx-0.5 transition-colors cursor-pointer ${
                isGithub
                  ? 'text-sky-300 bg-sky-500/15 border border-sky-500/30 hover:bg-sky-500/30 gap-0.5'
                  : 'text-indigo-400 bg-indigo-500/15 border border-indigo-500/30 hover:bg-indigo-500/30'
              }`}
            >
              {isGithub && <Code2 className="w-2.5 h-2.5" />}
              {match[1]}
            </button>
          );
        }
        return <span key={i}>{part}</span>;
      })}
    </div>
  );
}

function GitHubSourceCard({ num, cite }) {
  const language = cite.language || (cite.file_type === 'config' ? 'yaml' : 'text');
  const preview = (cite.code_preview || cite.citation_excerpt || cite.chunk_preview || '').trim();
  const lineRange = cite.start_line && cite.end_line ? `Lines ${cite.start_line}-${cite.end_line}` : 'Lines unavailable';
  const filePath = cite.file_path || cite.file_name || cite.document_title || 'Unknown file';
  const repoName = cite.repo_name || 'Unknown repo';
  const isCodeLike = ['code', 'config'].includes(cite.file_type);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(preview || cite.citation_excerpt || '');
    } catch (_) {
      // no-op
    }
  }

  return (
    <div id={`source-${num}`} className="p-4 bg-slate-800/50 rounded-2xl border border-slate-700/40 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div className="space-y-2 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="inline-flex items-center gap-1 px-2 py-1 rounded-full border border-sky-500/30 bg-sky-500/10 text-sky-300 text-[10px] font-semibold uppercase">
              <Code2 className="w-3 h-3" />
              {cite.file_type || 'github'}
            </span>
            <span className="text-[10px] text-slate-500">
              {lineRange}
            </span>
          </div>
          <p className="font-semibold text-slate-100 text-sm break-all">{filePath}</p>
          <p className="text-xs text-slate-400 break-all">{repoName} / {filePath.split('/').join(' / ')}</p>
        </div>
        <button className="flex-shrink-0 w-7 h-7 bg-sky-500/15 text-sky-300 rounded-full flex items-center justify-center text-xs font-bold border border-sky-500/30">
          {num}
        </button>
      </div>

      <div className="overflow-hidden rounded-xl border border-slate-700/50">
        {isCodeLike ? (
          <SyntaxHighlighter
            language={String(language).toLowerCase()}
            style={github}
            customStyle={{ margin: 0, fontSize: '12px', maxHeight: '280px', background: '#e2e8f0' }}
            wrapLongLines
          >
            {(preview || '// No preview available').split('\n').slice(0, 15).join('\n')}
          </SyntaxHighlighter>
        ) : (
          <div className="bg-slate-950/70 p-4 text-sm text-slate-300 whitespace-pre-wrap max-h-72 overflow-auto">
            {preview || 'No preview available.'}
          </div>
        )}
      </div>

      <div className="flex items-center gap-2">
        {cite.github_url && (
          <a
            href={cite.github_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold text-slate-100 bg-slate-700 hover:bg-slate-600 transition-colors"
          >
            View on GitHub
            <ExternalLink className="w-3 h-3" />
          </a>
        )}
        <button
          onClick={handleCopy}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold text-slate-200 bg-slate-800 border border-slate-700 hover:border-slate-500 transition-colors"
        >
          <Copy className="w-3 h-3" />
          Copy
        </button>
      </div>
    </div>
  );
}

// ─── Sources Section ──────────────────────────────────────────────────────────
function SourcesSection({ citations, onCitationClick }) {
  const [expanded, setExpanded] = useState(true);

  if (!citations || Object.keys(citations).length === 0) return null;

  return (
    <div className="border-t border-slate-800/60 pt-4">
      <button
        onClick={() => setExpanded(!expanded)}
        className="flex items-center gap-2 text-sm font-semibold text-slate-400 hover:text-slate-200 transition-colors mb-3 w-full"
      >
        <span>Sources Used ({Object.keys(citations).length})</span>
        {expanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
      </button>

      {expanded && (
        <div className="space-y-2.5">
          {Object.entries(citations).map(([num, cite]) => {
            if (cite.source_type === 'github') {
              return <GitHubSourceCard key={num} num={num} cite={cite} />;
            }
            const catClass = CAT_COLORS[cite.doc_category] || 'bg-slate-500/15 text-slate-400 border-slate-500/30';
            return (
              <div
                key={num}
                id={`source-${num}`}
                className="flex items-start gap-3 p-3.5 bg-slate-800/40 rounded-xl border border-slate-700/30 hover:border-slate-600/50 transition-colors"
              >
                {/* Citation number badge */}
                <button 
                  onClick={() => onCitationClick(num)}
                  className="flex-shrink-0 w-7 h-7 bg-indigo-500/15 text-indigo-400 rounded-full flex items-center justify-center text-xs font-bold border border-indigo-500/30 mt-0.5 hover:bg-indigo-500/30 cursor-pointer"
                >
                  {num}
                </button>
                <div className="flex-1 min-w-0">
                  <p className="font-semibold text-slate-200 text-sm">{cite.document_title}</p>
                  {/* Badges row */}
                  <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                    {cite.team_owner && (
                      <span className="text-[10px] font-medium px-2 py-0.5 rounded-full border bg-slate-700/50 text-slate-300 border-slate-600/50">
                        {cite.team_owner}
                      </span>
                    )}
                    <span className={`text-[10px] font-medium px-2 py-0.5 rounded-full border ${catClass}`}>
                      {cite.doc_category}
                    </span>
                    {cite.page_primary && (
                      <span className="text-[10px] text-slate-500">
                        Page {cite.page_primary}
                        {cite.page_numbers?.length > 1 ? ` • spans ${cite.page_numbers.join(', ')}` : ''}
                      </span>
                    )}
                    {!cite.page_primary && cite.chunk_index !== undefined && (
                      <span className="text-[10px] text-slate-500">
                        Chunk {cite.chunk_index}
                      </span>
                    )}
                  </div>
                  {(cite.page_primary || cite.section_heading) && (
                    <button
                      onClick={() => onCitationClick(num)}
                      className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-indigo-300 transition-colors hover:text-indigo-200"
                    >
                      Open cited location
                      <ExternalLink className="h-3 w-3" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ─── Related Searches ─────────────────────────────────────────────────────────
function RelatedSearches({ query, onSearch }) {
  // Generate contextual suggestions based on the query topic
  const suggestions = [
    `What are the best practices for ${query.split(' ').slice(-2).join(' ')}?`,
    `How does ${query.split(' ').slice(0, 3).join(' ')} work internally?`,
    `Common issues with ${query.split(' ').slice(-3).join(' ')}`,
  ];

  return (
    <div className="mt-6">
      <p className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-3">
        Related Searches
      </p>
      <div className="flex flex-wrap gap-2">
        {suggestions.map((s, i) => (
          <button
            key={i}
            onClick={() => onSearch(s)}
            className="text-sm text-slate-400 hover:text-indigo-400 bg-slate-800/40 hover:bg-slate-800/80 border border-slate-700/40 hover:border-indigo-500/30 rounded-lg px-3 py-2 transition-all text-left"
          >
            <Search className="w-3 h-3 inline mr-1.5 opacity-50" />
            {s.length > 60 ? s.slice(0, 60) + '…' : s}
          </button>
        ))}
      </div>
    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════════════════
// MAIN SEARCH VIEW
// ═══════════════════════════════════════════════════════════════════════════════
export default function SearchView() {
  const { addToast } = useToast();
  const searchInputRef = useRef(null);
  const { configData } = useContext(OrgConfigContext);
  const { user } = useContext(AuthContext);

  const TEAMS = configData?.organisation?.teams || [
    { name: 'SRE' }, { name: 'Backend' }, { name: 'Frontend' }, 
    { name: 'Platform' }, { name: 'DevOps' }, { name: 'Data' }
  ];

  // State
  const [query, setQuery] = useState('');
  const [activeTeam, setActiveTeam] = useState('');
  const [activeCat, setActiveCat] = useState('');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [feedbackSent, setFeedbackSent] = useState(false);
  const [viewerModal, setViewerModal] = useState({ isOpen: false, citation: null });
  const [activeSourceType, setActiveSourceType] = useState('all');
  const isViewer = user?.role === 'viewer';

  // ⌘K keyboard shortcut — focuses the search bar
  useEffect(() => {
    function handleKeyDown(e) {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  // Search handler
  async function handleSearch(e) {
    if (e?.preventDefault) e.preventDefault();
    const q = typeof e === 'string' ? e : query;
    if (!q.trim()) return;

    if (typeof e === 'string') setQuery(e);

    setLoading(true);
    setResult(null);
    setError(null);
    setFeedbackSent(false);

    const filters = {};
    if (activeTeam && !isViewer) filters.team_owner = activeTeam;
    if (activeCat) filters.doc_category = activeCat;
    if (activeSourceType === 'code') {
      filters.source_type = 'github';
      filters.file_type = 'code';
    }
    if (activeSourceType === 'documents') {
      filters.exclude_file_type = 'code';
    }

    const { data, error: err } = await searchQuery(q, filters);
    setLoading(false);

    if (err) {
      setError(err);
      addToast(err, 'error');
      return;
    }
    setResult(data);
  }

  // Feedback handler
  async function handleFeedback(rating) {
    if (!result?.search_id || feedbackSent) return;
    await submitFeedback(result.search_id, rating);
    setFeedbackSent(true);
    addToast('Thanks for your feedback!', 'success', 3000);
  }

  // Citation click handler
  const handleCitationClick = (numStr) => {
    const cite = result.citations[numStr];
    if (cite?.source_type === 'github' && cite.github_url) {
      window.open(cite.github_url, '_blank', 'noopener,noreferrer');
    } else if (cite?.source_type === 'pdf' && (cite.page_primary || cite.section_heading)) {
      setViewerModal({ isOpen: true, citation: cite });
    } else {
      addToast('No precise location metadata available for this source', 'error', 3000);
      // Fallback to scrolling to the sources section
      const el = document.getElementById(`source-${numStr}`);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  };

  return (
    <div className="max-w-3xl mx-auto">

      {/* ── Hero Header ── */}
      <div className="text-center mb-8 pt-4">
        <div className="flex items-center justify-center gap-2 mb-3">
          <Sparkles className="w-6 h-6 text-indigo-400" />
          <h2 className="text-2xl font-bold bg-gradient-to-r from-indigo-400 to-purple-400 bg-clip-text text-transparent">
            Engineering Knowledge Search
          </h2>
        </div>
        <p className="text-slate-500 text-sm">
          Ask anything about your internal engineering documentation
        </p>
        {isViewer && user?.team && (
          <p className="mt-2 text-xs text-sky-300/80">
            Your searches are automatically restricted to the {user.team} team.
          </p>
        )}
      </div>

      {/* ── Search Bar ── */}
      <form onSubmit={handleSearch}>
        <div className="relative group">
          <div className="absolute inset-0 bg-gradient-to-r from-indigo-500/20 to-purple-500/20 rounded-2xl blur-xl opacity-0 group-focus-within:opacity-100 transition-opacity duration-500" />
          <div className="relative flex items-center bg-slate-900/80 border border-slate-700/50 rounded-2xl shadow-lg shadow-black/20 focus-within:border-indigo-500/50 focus-within:shadow-indigo-500/10 transition-all duration-300">
            <Search className="w-5 h-5 text-slate-500 ml-4 flex-shrink-0" />
            <input
              ref={searchInputRef}
              type="text"
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder="e.g. How to rollback a Kubernetes deployment?"
              maxLength={500}
              className="flex-1 px-4 py-4 bg-transparent text-white placeholder-slate-500 focus:outline-none text-[15px]"
            />
            <kbd className="hidden sm:inline-flex items-center mr-2 px-2 py-1 text-[10px] font-mono text-slate-600 bg-slate-800 border border-slate-700 rounded-md">
              ⌘K
            </kbd>
            <button
              type="submit"
              disabled={loading || !query.trim()}
              className="mr-2 px-5 py-2 bg-indigo-600 hover:bg-indigo-500 disabled:bg-slate-700 disabled:text-slate-500 text-white text-sm font-medium rounded-xl transition-all duration-200"
            >
              {loading ? 'Searching…' : 'Search'}
            </button>
          </div>
        </div>

        {/* ── Filter Chips ── */}
        <div className="flex flex-wrap gap-2 mt-4">
          {SOURCE_TABS.map(tab => (
            <button
              key={tab.value}
              type="button"
              onClick={() => setActiveSourceType(tab.value)}
              className={`px-3 py-1.5 text-xs font-medium rounded-full border transition-all duration-200 ${
                activeSourceType === tab.value
                  ? 'bg-sky-500/20 text-sky-200 border-sky-500/40'
                  : 'bg-slate-800/40 text-slate-500 border-slate-700/40 hover:text-slate-300 hover:border-slate-600'
              }`}
            >
              {tab.label}
            </button>
          ))}
          <div className="w-px h-6 bg-slate-700/40 mx-1 self-center" />
          {/* Team chips */}
          {!isViewer && TEAMS.map(team => (
            <div key={team.name} className="relative group flex">
              <button
                type="button"
                onClick={() => setActiveTeam(activeTeam === team.name ? '' : team.name)}
                className={`px-3 py-1.5 text-xs font-medium rounded-full border transition-all duration-200 ${
                  activeTeam === team.name
                    ? 'bg-indigo-500/20 text-indigo-300 border-indigo-500/40'
                    : 'bg-slate-800/40 text-slate-500 border-slate-700/40 hover:text-slate-300 hover:border-slate-600'
                }`}
              >
                {team.name}
              </button>
              {team.aliases && team.aliases.length > 0 && (
                <div className="absolute bottom-full mb-2 left-1/2 -translate-x-1/2 hidden group-hover:block bg-slate-800 text-slate-200 text-[10px] px-2 py-1 rounded shadow-lg whitespace-nowrap z-10 border border-slate-700">
                  Includes: {team.aliases.join(', ')}
                </div>
              )}
            </div>
          ))}
          <div className="w-px h-6 bg-slate-700/40 mx-1 self-center" />
          {/* Category chips */}
          {CATEGORIES.map(cat => (
            <button
              key={cat.value}
              type="button"
              onClick={() => setActiveCat(activeCat === cat.value ? '' : cat.value)}
              className={`px-3 py-1.5 text-xs font-medium rounded-full border transition-all duration-200 ${
                activeCat === cat.value
                  ? cat.color
                  : 'bg-slate-800/40 text-slate-500 border-slate-700/40 hover:text-slate-300 hover:border-slate-600'
              }`}
            >
              {cat.label}
            </button>
          ))}
        </div>
      </form>

      {/* ── Error ── */}
      {error && (
        <div className="mt-6 p-4 bg-red-500/10 border border-red-500/30 rounded-xl text-red-400 text-sm">
          <span className="font-semibold">Error:</span> {error}
        </div>
      )}

      {/* ── Skeleton Loader ── */}
      {loading && <AnswerSkeleton />}

      {/* ── Result ── */}
      {result && !loading && (
        <div className="mt-8 space-y-0">

          {/* Answer Card */}
          <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-6 space-y-5">

            {/* Fallback badge */}
            {result.is_fallback && (
              <div className="flex items-center gap-2 text-xs text-amber-400 bg-amber-500/10 border border-amber-500/20 rounded-lg px-3 py-2">
                <span>⚠</span>
                <span>Fallback response — limited context found in the knowledge base</span>
              </div>
            )}

            {/* Faithfulness warning banner */}
            {result.faithfulness_flag && !result.is_fallback && (
              <div className="flex items-center gap-2 text-xs text-yellow-400 bg-yellow-500/10 border border-yellow-500/20 rounded-lg px-3 py-2">
                <span>⚠️</span>
                <span>Answer may extend beyond retrieved documentation. Verify with source documents.</span>
              </div>
            )}

            {/* Answer text with citations */}
            <AnswerText text={result.answer} citations={result.citations} onCitationClick={handleCitationClick} />

            {/* Two-signal confidence display */}
            <TwoSignalDisplay result={result} />

            {/* Sources */}
            <SourcesSection citations={result.citations} onCitationClick={handleCitationClick} />

            {/* Bottom row: feedback + response time */}
            <div className="flex items-center justify-between border-t border-slate-800/60 pt-4">
              {/* Feedback */}
              <div className="flex items-center gap-2">
                {feedbackSent ? (
                  <span className="text-xs text-emerald-400 font-medium">✓ Feedback sent</span>
                ) : (
                  <>
                    <span className="text-xs text-slate-500 mr-1">Helpful?</span>
                    <button
                      onClick={() => handleFeedback('helpful')}
                      className="p-1.5 text-slate-500 hover:text-emerald-400 hover:bg-emerald-500/10 rounded-lg transition-all"
                      title="Helpful"
                    >
                      <ThumbsUp className="w-4 h-4" />
                    </button>
                    <button
                      onClick={() => handleFeedback('not_helpful')}
                      className="p-1.5 text-slate-500 hover:text-red-400 hover:bg-red-500/10 rounded-lg transition-all"
                      title="Not helpful"
                    >
                      <ThumbsDown className="w-4 h-4" />
                    </button>
                  </>
                )}
              </div>
              {/* Response time */}
              <span className="text-xs text-slate-600 flex items-center gap-1">
                <Zap className="w-3 h-3" />
                {(result.response_time_ms / 1000).toFixed(1)}s
              </span>
            </div>
          </div>

          {/* Related Searches */}
          <RelatedSearches query={query} onSearch={handleSearch} />
        </div>
      )}

      {/* ── Empty state (no search yet) ── */}
      {!result && !loading && !error && (
        <div className="mt-16 text-center">
          <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-slate-800/40 border border-slate-700/30 flex items-center justify-center">
            <Search className="w-7 h-7 text-slate-600" />
          </div>
          <p className="text-slate-500 text-sm">
            Type a question and press Enter to search your knowledge base
          </p>
        </div>
      )}

      {/* ── Document Viewer Modal ── */}
      <DocumentViewerModal 
        isOpen={viewerModal.isOpen}
        onClose={() => setViewerModal({ isOpen: false, citation: null })}
        citation={viewerModal.citation}
      />
    </div>
  );
}
