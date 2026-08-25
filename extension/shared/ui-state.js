export function buildStatusBadge(label, tone = 'neutral') {
  const palette = {
    neutral: '#475569',
    success: '#059669',
    warning: '#d97706',
    danger: '#dc2626',
    info: '#2563eb',
  };
  return `<span style="display:inline-flex;align-items:center;padding:4px 10px;border-radius:999px;background:${palette[tone]}22;color:${palette[tone]};font-size:11px;font-weight:600;">${label}</span>`;
}

export function sourceLabel(source) {
  if (!source) return 'Unknown source';
  if (source.source_type === 'github') {
    return `${source.repo_name || 'Unknown repo'} / ${source.file_path || source.document_title || 'Unknown file'}`;
  }
  return source.document_title || 'Unknown document';
}
