/**
 * DocumentsView — Knowledge base document management page.
 *
 * DESIGN DECISIONS:
 *   - Card grid (not table): more visual, better mobile experience
 *   - 3-col desktop / 2-col tablet / 1-col mobile: responsive grid
 *   - File type icon: red for PDF, blue for markdown — instant visual cue
 *   - Status dot indicator: colored dots (green/yellow/red/gray) more compact than badges
 *   - Drag-and-drop upload zone: feels modern, reduces clicks
 *   - Three-dot menu: hides destructive actions, cleaner cards
 *   - Empty state with illustration: friendly, guides first-time users
 */
import { useState, useEffect, useRef, useContext } from 'react';
import {
  Plus, FileText, File, MoreVertical, Upload, X,
  CheckCircle2, AlertCircle, Trash2, RefreshCw, Eye,
  Search, Filter,
} from 'lucide-react';
import { getDocuments, uploadDocument, deleteDocument } from '../services/api';
import { useToast } from '../components/Toast';
import { AuthContext, PendingDocumentsContext } from '../App';

// ─── Category Badge Colors ────────────────────────────────────────────────────
const CAT_COLORS = {
  adr:        'bg-purple-500/15 text-purple-400 border-purple-500/30',
  runbook:    'bg-blue-500/15 text-blue-400 border-blue-500/30',
  postmortem: 'bg-red-500/15 text-red-400 border-red-500/30',
  wiki:       'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
  readme:     'bg-cyan-500/15 text-cyan-400 border-cyan-500/30',
};

// ─── Status Config ────────────────────────────────────────────────────────────
const STATUS_CONFIG = {
  indexed:    { dot: 'bg-emerald-400', label: 'Indexed', text: 'text-emerald-400' },
  processing: { dot: 'bg-amber-400 animate-pulse', label: 'Processing', text: 'text-amber-400' },
  failed:     { dot: 'bg-red-400', label: 'Failed', text: 'text-red-400' },
  queued:     { dot: 'bg-slate-400', label: 'Queued', text: 'text-slate-400' },
};

// ─── File Type Icon ───────────────────────────────────────────────────────────
function FileIcon({ sourceType }) {
  const isPdf = sourceType?.toLowerCase() === 'pdf';
  return (
    <div className={`w-10 h-10 rounded-xl flex items-center justify-center flex-shrink-0 ${
      isPdf ? 'bg-red-500/15 text-red-400' : 'bg-blue-500/15 text-blue-400'
    }`}>
      {isPdf ? <File className="w-5 h-5" /> : <FileText className="w-5 h-5" />}
    </div>
  );
}

// ─── Three-Dot Menu ───────────────────────────────────────────────────────────
function CardMenu({ onDelete, canDelete }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  if (!canDelete) return null;

  // Close on click outside
  useEffect(() => {
    function handle(e) { if (ref.current && !ref.current.contains(e.target)) setOpen(false); }
    document.addEventListener('mousedown', handle);
    return () => document.removeEventListener('mousedown', handle);
  }, []);

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen(!open)}
        className="p-1.5 text-slate-600 hover:text-slate-300 hover:bg-slate-700/50 rounded-lg transition-all opacity-0 group-hover:opacity-100"
      >
        <MoreVertical className="w-4 h-4" />
      </button>
      {open && (
        <div className="absolute right-0 top-full mt-1 w-40 bg-slate-800 border border-slate-700 rounded-xl shadow-2xl py-1 z-20">
          <button
            onClick={() => { onDelete(); setOpen(false); }}
            className="w-full flex items-center gap-2 px-3 py-2 text-sm text-red-400 hover:bg-red-500/10 transition-colors"
          >
            <Trash2 className="w-3.5 h-3.5" /> Delete
          </button>
        </div>
      )}
    </div>
  );
}

// ─── Document Card ────────────────────────────────────────────────────────────
function DocumentCard({ doc, onDelete, canDelete }) {
  const status = STATUS_CONFIG[doc.status] || STATUS_CONFIG.queued;
  const catClass = CAT_COLORS[doc.doc_category] || 'bg-slate-500/15 text-slate-400 border-slate-500/30';

  return (
    <div className="group bg-slate-900/60 border border-slate-800/60 rounded-2xl p-5 hover:border-slate-700/80 hover:shadow-lg hover:shadow-black/10 transition-all duration-200">
      <div className="flex items-start justify-between mb-3">
        <FileIcon sourceType={doc.source_type} />
        <CardMenu onDelete={onDelete} canDelete={canDelete} />
      </div>

      {/* Title */}
      <h3 className="font-semibold text-slate-200 text-[15px] mb-2 line-clamp-2 leading-snug" title={doc.title}>
        {doc.title}
      </h3>

      {/* Badges */}
      <div className="flex items-center gap-2 flex-wrap mb-3">
        {doc.team_owner && (
          <span className="text-[10px] font-medium px-2 py-0.5 rounded-full border bg-slate-700/50 text-slate-300 border-slate-600/50">
            {doc.team_owner}
          </span>
        )}
        <span className={`text-[10px] font-medium px-2 py-0.5 rounded-full border ${catClass}`}>
          {doc.doc_category}
        </span>
      </div>

      {/* Status + Chunks */}
      <div className="flex items-center justify-between text-xs">
        <div className="flex items-center gap-1.5">
          <span className={`w-2 h-2 rounded-full ${status.dot}`} />
          <span className={`font-medium ${status.text}`}>{status.label}</span>
        </div>
        <span className="text-slate-600">{doc.chunk_count ?? 0} chunks</span>
      </div>

      {/* Error tooltip for failed */}
      {doc.status === 'failed' && doc.error_message && (
        <p className="text-[10px] text-red-400/70 mt-2 line-clamp-2">{doc.error_message}</p>
      )}

      {/* Date */}
      <p className="text-[10px] text-slate-600 mt-3">
        Uploaded {doc.created_at ? new Date(doc.created_at).toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' }) : '—'}
      </p>
    </div>
  );
}

// ─── Upload Modal ─────────────────────────────────────────────────────────────
function UploadModal({ open, onClose, onSuccess }) {
  const { addToast } = useToast();
  const [file, setFile] = useState(null);
  const [teamOwner, setTeamOwner] = useState('');
  const [docCat, setDocCat] = useState('wiki');
  const [uploading, setUploading] = useState(false);
  const [uploadState, setUploadState] = useState('idle'); // idle | uploading | success | error
  const [errorMsg, setErrorMsg] = useState('');
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef(null);

  if (!open) return null;

  function handleDrop(e) {
    e.preventDefault();
    setDragOver(false);
    const f = e.dataTransfer.files?.[0];
    if (f && (f.name.endsWith('.pdf') || f.name.endsWith('.md'))) setFile(f);
  }

  function formatFileSize(bytes) {
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / 1048576).toFixed(1) + ' MB';
  }

  async function handleUpload(e) {
    e.preventDefault();
    if (!file) return;

    const fd = new FormData();
    fd.append('file', file);
    fd.append('team_owner', teamOwner);
    fd.append('doc_category', docCat);

    setUploading(true);
    setUploadState('uploading');
    setErrorMsg('');

    const { data, error } = await uploadDocument(fd);
    setUploading(false);

    if (error) {
      setUploadState('error');
      setErrorMsg(error);
      addToast(error, 'error');
    } else {
      setUploadState('success');
      addToast(`"${data?.title || file.name}" uploaded and queued for processing.`, 'success');
      setTimeout(() => {
        onSuccess(data);
        onClose();
        setUploadState('idle');
        setFile(null);
      }, 1200);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={onClose}>
      <div className="bg-slate-900 border border-slate-800/60 rounded-2xl w-full max-w-md shadow-2xl" onClick={e => e.stopPropagation()}>

        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800/60">
          <h2 className="text-base font-semibold text-white">Upload Document</h2>
          <button onClick={onClose} className="text-slate-500 hover:text-slate-300 transition-colors">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleUpload} className="p-6 space-y-4">

          {/* Drag-and-drop zone */}
          <div
            onDragOver={e => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
            className={`border-2 border-dashed rounded-xl p-8 text-center cursor-pointer transition-all ${
              dragOver
                ? 'border-indigo-500 bg-indigo-500/5'
                : file
                  ? 'border-emerald-500/30 bg-emerald-500/5'
                  : 'border-slate-700 hover:border-slate-600 bg-slate-800/30'
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.md"
              onChange={e => setFile(e.target.files?.[0] || null)}
              className="hidden"
            />
            {file ? (
              <div className="space-y-1">
                <CheckCircle2 className="w-8 h-8 text-emerald-400 mx-auto" />
                <p className="text-sm font-medium text-slate-200">{file.name}</p>
                <p className="text-xs text-slate-500">{formatFileSize(file.size)}</p>
              </div>
            ) : (
              <div className="space-y-2">
                <Upload className="w-8 h-8 text-slate-600 mx-auto" />
                <p className="text-sm text-slate-400">
                  Drop a <span className="text-slate-200 font-medium">.pdf</span> or <span className="text-slate-200 font-medium">.md</span> file here
                </p>
                <p className="text-xs text-slate-600">or click to browse</p>
              </div>
            )}
          </div>

          {/* Team + Category */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-slate-500 mb-1.5 font-medium">Team</label>
              <input
                type="text"
                value={teamOwner}
                onChange={e => setTeamOwner(e.target.value)}
                placeholder="e.g. SRE"
                className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/50 rounded-lg text-sm text-white placeholder-slate-600 focus:outline-none focus:ring-2 focus:ring-indigo-500/40 focus:border-indigo-500/40"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-500 mb-1.5 font-medium">Category</label>
              <select
                value={docCat}
                onChange={e => setDocCat(e.target.value)}
                className="w-full px-3 py-2 bg-slate-800/60 border border-slate-700/50 rounded-lg text-sm text-white focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
              >
                <option value="adr">ADR</option>
                <option value="runbook">Runbook</option>
                <option value="postmortem">Postmortem</option>
                <option value="wiki">Wiki</option>
                <option value="readme">README</option>
              </select>
            </div>
          </div>

          {/* Upload state messages */}
          {uploadState === 'error' && (
            <div className="flex items-center gap-2 p-3 bg-red-500/10 border border-red-500/30 rounded-lg">
              <AlertCircle className="w-4 h-4 text-red-400 flex-shrink-0" />
              <p className="text-sm text-red-400">{errorMsg}</p>
            </div>
          )}
          {uploadState === 'success' && (
            <div className="flex items-center gap-2 p-3 bg-emerald-500/10 border border-emerald-500/30 rounded-lg">
              <CheckCircle2 className="w-4 h-4 text-emerald-400 flex-shrink-0" />
              <p className="text-sm text-emerald-400">Upload complete! Processing document…</p>
            </div>
          )}

          {/* Progress indicator */}
          {uploading && (
            <div className="h-1 bg-slate-800 rounded-full overflow-hidden">
              <div className="h-full bg-indigo-500 rounded-full animate-pulse" style={{ width: '70%' }} />
            </div>
          )}

          {/* Actions */}
          <div className="flex gap-3 pt-1">
            <button
              type="submit"
              disabled={uploading || !file}
              className="flex-1 py-2.5 bg-indigo-600 hover:bg-indigo-500 disabled:bg-slate-700 disabled:text-slate-500 text-white text-sm font-medium rounded-xl transition-all flex items-center justify-center gap-2"
            >
              {uploading ? (
                <>
                  <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  Uploading…
                </>
              ) : (
                <>
                  <Upload className="w-4 h-4" /> Upload
                </>
              )}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2.5 bg-slate-800 hover:bg-slate-700 text-slate-400 text-sm rounded-xl transition-all"
            >
              Cancel
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// ─── Skeleton Cards ───────────────────────────────────────────────────────────
function CardSkeleton() {
  return (
    <div className="bg-slate-900/60 border border-slate-800/60 rounded-2xl p-5 space-y-3">
      <div className="skeleton w-10 h-10 rounded-xl" />
      <div className="skeleton h-4 w-3/4" />
      <div className="flex gap-2">
        <div className="skeleton h-4 w-16 rounded-full" />
        <div className="skeleton h-4 w-12 rounded-full" />
      </div>
      <div className="skeleton h-3 w-24" />
    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════════════════
// MAIN DOCUMENTS VIEW
// ═══════════════════════════════════════════════════════════════════════════════
export default function DocumentsView() {
  const { addToast } = useToast();
  const { user } = useContext(AuthContext);
  const { addPendingDocument, pendingDocumentIds } = useContext(PendingDocumentsContext);
  const [docs, setDocs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [showUpload, setShowUpload] = useState(false);
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [teamFilter, setTeamFilter] = useState('');
  const [catFilter, setCatFilter] = useState('');
  const canUpload = user?.role === 'admin' || user?.role === 'editor';
  const canDelete = user?.role === 'admin';

  useEffect(() => { loadDocs(); }, [statusFilter, teamFilter, catFilter]);

  useEffect(() => {
    const refreshDocuments = () => loadDocs();
    window.addEventListener('documents:refresh', refreshDocuments);
    return () => window.removeEventListener('documents:refresh', refreshDocuments);
  }, [statusFilter, teamFilter, catFilter]);

  useEffect(() => {
    if (pendingDocumentIds.length) {
      loadDocs();
    }
  }, [pendingDocumentIds.length]);

  async function loadDocs() {
    setLoading(true);
    const filters = {};
    if (statusFilter) filters.status = statusFilter;
    if (teamFilter) filters.team_owner = teamFilter;
    if (catFilter) filters.doc_category = catFilter;

    const { data, error: err } = await getDocuments(filters);
    setLoading(false);
    if (err) { setError(err); return; }
    setDocs(Array.isArray(data) ? data : data?.documents || data?.results || []);
  }

  async function handleDelete(id, title) {
    if (!window.confirm(`Delete "${title}"? This cannot be undone.`)) return;
    const { error: err } = await deleteDocument(id);
    if (err) { addToast('Delete failed: ' + err, 'error'); return; }
    addToast(`"${title}" deleted`, 'success');
    loadDocs();
  }

  function handleUploadQueued(uploadResponse) {
    const documentId = uploadResponse?.document_id;
    if (!documentId) {
      loadDocs();
      return;
    }
    addPendingDocument(documentId);
    loadDocs();
  }

  // Client-side search filter
  const filtered = docs.filter(d =>
    !searchTerm || d.title?.toLowerCase().includes(searchTerm.toLowerCase())
  );

  return (
    <div className="max-w-7xl mx-auto">

      {/* ── Header ── */}
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-xl font-semibold text-white">Knowledge Base</h2>
          <p className="text-sm text-slate-500 mt-0.5">{docs.length} document{docs.length !== 1 ? 's' : ''} indexed</p>
        </div>
        {canUpload && (
          <button
            onClick={() => setShowUpload(true)}
            className="flex items-center gap-2 px-4 py-2.5 bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium rounded-xl transition-all shadow-lg shadow-indigo-500/10"
          >
            <Plus className="w-4 h-4" /> Upload Document
          </button>
        )}
      </div>

      {/* ── Filter Bar ── */}
      <div className="flex flex-wrap items-center gap-3 mb-6">
        {/* Search input */}
        <div className="relative flex-1 min-w-[200px] max-w-xs">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-500" />
          <input
            type="text"
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
            placeholder="Filter by name…"
            className="w-full pl-9 pr-3 py-2 bg-slate-800/40 border border-slate-700/40 rounded-lg text-sm text-white placeholder-slate-600 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
          />
        </div>

        {/* Dropdown filters */}
        {[
          { value: statusFilter, setter: setStatusFilter, placeholder: 'All Statuses', options: ['indexed', 'processing', 'queued', 'failed'] },
          { value: teamFilter, setter: setTeamFilter, placeholder: 'All Teams', options: ['SRE', 'Backend', 'Frontend', 'Platform', 'DevOps'] },
          { value: catFilter, setter: setCatFilter, placeholder: 'All Categories', options: ['adr', 'runbook', 'postmortem', 'wiki', 'readme'] },
        ].map((f, i) => (
          <select
            key={i}
            value={f.value}
            onChange={e => f.setter(e.target.value)}
            className="px-3 py-2 bg-slate-800/40 border border-slate-700/40 rounded-lg text-sm text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
          >
            <option value="">{f.placeholder}</option>
            {f.options.map(o => <option key={o} value={o}>{o}</option>)}
          </select>
        ))}
      </div>

      {/* ── Error ── */}
      {error && (
        <div className="p-4 mb-4 bg-red-500/10 border border-red-500/30 rounded-xl text-red-400 text-sm">
          <span className="font-semibold">Error:</span> {error}
        </div>
      )}

      {/* ── Loading Skeleton Grid ── */}
      {loading && (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {[1,2,3,4,5,6].map(i => <CardSkeleton key={i} />)}
        </div>
      )}

      {/* ── Cards Grid ── */}
      {!loading && filtered.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {filtered.map(doc => (
            <DocumentCard key={doc.id} doc={doc} canDelete={canDelete} onDelete={() => handleDelete(doc.id, doc.title)} />
          ))}
        </div>
      )}

      {/* ── Empty State ── */}
      {!loading && filtered.length === 0 && (
        <div className="text-center py-20">
          <div className="w-20 h-20 mx-auto mb-4 rounded-2xl bg-slate-800/40 border border-slate-700/30 flex items-center justify-center">
            <FileText className="w-8 h-8 text-slate-600" />
          </div>
          <h3 className="text-lg font-semibold text-slate-400 mb-2">
            {searchTerm ? 'No matching documents' : 'No documents yet'}
          </h3>
          <p className="text-sm text-slate-600 mb-6">
            {searchTerm
              ? `No documents match "${searchTerm}"`
              : 'Upload your first document to get started.'
            }
          </p>
          {!searchTerm && canUpload && (
            <button
              onClick={() => setShowUpload(true)}
              className="inline-flex items-center gap-2 px-4 py-2.5 bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium rounded-xl transition-all"
            >
              <Plus className="w-4 h-4" /> Upload Document
            </button>
          )}
        </div>
      )}

      {/* ── Upload Modal ── */}
      {canUpload && <UploadModal open={showUpload} onClose={() => setShowUpload(false)} onSuccess={handleUploadQueued} />}
    </div>
  );
}
