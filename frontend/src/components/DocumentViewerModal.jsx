import { useEffect, useMemo, useState } from 'react';
import { ExternalLink, FileText, Loader2, MapPinned, X } from 'lucide-react';
import { getDocumentPage, getDocumentSection } from '../services/api';

const API_ORIGIN = typeof window !== 'undefined' ? window.location.origin : '';

function buildPdfViewerSrc(fileUrl, pageNumber, searchText) {
  if (!fileUrl) return '';

  const absoluteUrl = fileUrl.startsWith('http') ? fileUrl : `${API_ORIGIN}${encodeURI(fileUrl)}`;
  const fragments = [`page=${pageNumber || 1}`, 'zoom=page-width'];

  if (searchText) {
    fragments.push(`search=${encodeURIComponent(searchText)}`);
  }

  return `${absoluteUrl}#${fragments.join('&')}`;
}

function HighlightPreview({ imageB64, focus, pageImage }) {
  if (!imageB64) {
    return (
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 text-sm text-slate-500">
        Page preview unavailable for this citation.
      </div>
    );
  }

  const boxes = focus?.highlight_boxes || [];

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-950/80 p-3">
      <div className="mb-3 flex items-center justify-between text-xs text-slate-400">
        <span className="font-medium text-slate-200">Cited region</span>
        <span>
          {boxes.length > 0 ? `${boxes.length} highlight match${boxes.length > 1 ? 'es' : ''}` : 'No exact PDF match'}
        </span>
      </div>
      <div className="relative overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
        <img
          src={`data:image/png;base64,${imageB64}`}
          alt="PDF page preview"
          className="block w-full h-auto"
          width={pageImage?.width}
          height={pageImage?.height}
        />
        {boxes.map((box, index) => (
          <div
            key={`${box.left_pct}-${box.top_pct}-${index}`}
            className="absolute border border-amber-300 bg-amber-300/30 shadow-[0_0_0_1px_rgba(253,224,71,0.4),0_0_18px_rgba(251,191,36,0.35)]"
            style={{
              left: `${box.left_pct}%`,
              top: `${box.top_pct}%`,
              width: `${box.width_pct}%`,
              height: `${box.height_pct}%`,
            }}
          />
        ))}
      </div>
    </div>
  );
}

function MetadataRow({ label, value }) {
  if (!value) return null;

  return (
    <div className="flex items-start justify-between gap-3 text-sm">
      <span className="text-slate-500">{label}</span>
      <span className="text-right text-slate-200">{value}</span>
    </div>
  );
}

const DocumentViewerModal = ({ isOpen, onClose, citation }) => {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [data, setData] = useState(null);

  useEffect(() => {
    if (!isOpen || !citation?.document_id) return;

    const fetchData = async () => {
      setLoading(true);
      setError(null);
      setData(null);

      let result;
      const { document_id, page_primary, section_heading, chunk_id } = citation;

      if (page_primary) {
        result = await getDocumentPage(document_id, page_primary, chunk_id || '');
      } else if (section_heading) {
        result = await getDocumentSection(document_id, section_heading);
      } else {
        setError('No precise PDF location metadata is available for this citation.');
        setLoading(false);
        return;
      }

      if (result?.error) {
        setError(result.error);
      } else if (result?.data) {
        setData(result.data);
      }

      setLoading(false);
    };

    fetchData();
  }, [isOpen, citation]);

  const pageNumber = citation?.page_primary;
  const sectionHeading = citation?.section_heading;
  const focus = data?.citation_focus;
  const matchedSearchText = focus?.matched_text || focus?.page_excerpt || citation?.chunk_preview || '';
  const pdfSrc = useMemo(
    () => buildPdfViewerSrc(data?.file_url, pageNumber || 1, matchedSearchText),
    [data?.file_url, pageNumber, matchedSearchText],
  );

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/80 backdrop-blur-sm">
      <div className="flex h-full w-full items-center justify-center p-3 sm:p-5">
        <div className="flex h-[92vh] w-full max-w-7xl flex-col overflow-hidden rounded-[28px] border border-slate-800 bg-slate-950 shadow-2xl shadow-black/40">
          <div className="flex items-start justify-between gap-4 border-b border-slate-800 px-5 py-4 sm:px-6">
            <div className="min-w-0">
              <div className="mb-2 flex flex-wrap items-center gap-2 text-[11px] uppercase tracking-[0.18em] text-slate-500">
                <span className="rounded-full border border-slate-800 px-2 py-1 text-slate-300">
                  {citation?.source_type || 'document'}
                </span>
                {pageNumber && <span>Page {pageNumber}</span>}
                {sectionHeading && !pageNumber && <span>Section: {sectionHeading}</span>}
              </div>
              <h2 className="truncate text-lg font-semibold text-white sm:text-xl">
                {citation?.document_title || 'Citation Viewer'}
              </h2>
              <p className="mt-1 text-sm text-slate-400">
                Original PDF first, with the cited page and page-level focus metadata.
              </p>
            </div>
            <button
              onClick={onClose}
              className="rounded-xl border border-slate-800 p-2 text-slate-400 transition-colors hover:border-slate-700 hover:bg-slate-900 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          <div className="flex-1 overflow-hidden">
            {loading && (
              <div className="flex h-full flex-col items-center justify-center text-slate-400">
                <Loader2 className="mb-4 h-8 w-8 animate-spin" />
                <p>Loading the cited PDF location…</p>
              </div>
            )}

            {error && (
              <div className="m-6 rounded-2xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-300">
                Failed to load citation view: {error}
              </div>
            )}

            {!loading && !error && data && (
              <div className="grid h-full grid-cols-1 gap-0 lg:grid-cols-[minmax(0,1.6fr)_minmax(340px,0.9fr)]">
                <div className="relative min-h-[42vh] border-b border-slate-800 bg-slate-900 lg:border-b-0 lg:border-r">
                  {data.source_type === 'pdf' && pdfSrc ? (
                    <>
                      <iframe
                        src={pdfSrc}
                        className="h-full w-full border-0 bg-white"
                        title={`${citation?.document_title || 'Document'} PDF`}
                      />
                      <div className="pointer-events-none absolute left-4 top-4 rounded-full border border-slate-800 bg-slate-950/80 px-3 py-1 text-xs text-slate-300 shadow-lg">
                        Original PDF • Page {pageNumber || 1}
                      </div>
                    </>
                  ) : (
                    <div className="flex h-full items-center justify-center p-6 text-sm text-slate-400">
                      Original PDF preview is not available for this source type.
                    </div>
                  )}
                </div>

                <aside className="flex h-full flex-col overflow-y-auto bg-slate-950">
                  <div className="space-y-5 p-5 sm:p-6">
                    <div className="flex flex-wrap items-center gap-2">
                      {data.file_url && (
                        <a
                          href={data.file_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-2 rounded-full border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-slate-600 hover:bg-slate-800"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                          Open Original PDF
                        </a>
                      )}
                      {focus?.available && (
                        <span className="inline-flex items-center gap-2 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-3 py-2 text-xs font-medium text-emerald-300">
                          <MapPinned className="h-3.5 w-3.5" />
                          Exact page match found
                        </span>
                      )}
                    </div>

                    <HighlightPreview imageB64={data.image_b64} focus={focus} pageImage={data.page_image} />

                    <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
                      <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-100">
                        <FileText className="h-4 w-4 text-slate-400" />
                        Cited passage
                      </div>
                      <p className="text-sm leading-6 text-slate-300">
                        {focus?.page_excerpt || focus?.excerpt || citation?.chunk_preview || 'No excerpt available.'}
                      </p>
                      {focus?.matched_text && focus.matched_text !== (focus.page_excerpt || focus.excerpt) && (
                        <p className="mt-3 text-xs text-slate-500">
                          Matched in PDF viewer search as: “{focus.matched_text}”
                        </p>
                      )}
                    </section>

                    <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
                      <h3 className="mb-3 text-sm font-semibold text-slate-100">Document metadata</h3>
                      <div className="space-y-2.5">
                        <MetadataRow label="Title" value={data.document?.title || citation?.document_title} />
                        <MetadataRow label="Page" value={pageNumber ? String(pageNumber) : null} />
                        <MetadataRow
                          label="Page span"
                          value={citation?.page_numbers?.length ? citation.page_numbers.join(', ') : null}
                        />
                        <MetadataRow label="Section" value={sectionHeading} />
                        <MetadataRow label="Team" value={data.document?.team_owner || citation?.team_owner} />
                        <MetadataRow label="Category" value={data.document?.doc_category || citation?.doc_category} />
                        <MetadataRow label="Source type" value={data.document?.source_type || citation?.source_type} />
                        <MetadataRow label="Total pages" value={data.document?.page_count ? String(data.document.page_count) : null} />
                      </div>
                    </section>
                  </div>
                </aside>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default DocumentViewerModal;
