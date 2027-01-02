import { useGeminiConsent } from '../../context/feedbackStore';
import React, { useEffect, useState } from 'react';
import { useApp } from '../../context/AppContext';
import {
  Bookmark, MessageSquare, ExternalLink,
  GitCompare, Network, Copy, Check, FileText, Share2,
  Sparkles, Tag, BookOpen, Download, ChevronRight, X
} from 'lucide-react';
import { RefreshCw } from 'lucide-react';
import {
  fetchAuthorizedPdfBlob,
  generatePaperSummary,
  getPaperChunks,
  getPaperDetails,
  getPaperGraph,
  getPaperIngestionStatus,
  rebuildPaperGraph,
  recordActivityEvent,
} from '../../services/api';
import type { IngestionStatus, PaperChunkSummary, PaperSummaryResponse, ResearchGraph } from '../../services/api';
import type { Paper } from '../../types';

export const PaperDetailsPage: React.FC = () => {
  const {
    selectedPaperId,
    savedPaperIds,
    toggleSavedPaper,
    setActivePage,
    setSearchQuery,
    openPaperChat,
    allPapers,
    setSelectedPaperId,
    comparisonPaperIds,
    toggleComparisonPaper
  } = useApp();
  const allowGemini = useGeminiConsent();

  const [activeTab, setActiveTab] = useState<'overview' | 'methodology' | 'results' | 'citations' | 'related' | 'graph'>('overview');
  const [tldrMode, setTldrMode] = useState<'simple' | 'expert'>('simple');
  const [readerMode, setReaderMode] = useState(false);
  const [isExportModalOpen, setIsExportModalOpen] = useState(false);
  const [exportFormat, setExportFormat] = useState<'bibtex' | 'apa' | 'mla' | 'chicago' | 'ris'>('bibtex');
  const [copiedCitation, setCopiedCitation] = useState(false);
  const [selectedCollection, setSelectedCollection] = useState<string>('Foundational Reading');
  const [isCollectionMenuOpen, setIsCollectionMenuOpen] = useState(false);
  const [remotePaper, setRemotePaper] = useState<Paper | null>(null);
  const [paperLoadError, setPaperLoadError] = useState<string | null>(null);
  const [paperMetadataLoading, setPaperMetadataLoading] = useState(false);
  const [indexedChunks, setIndexedChunks] = useState<PaperChunkSummary[]>([]);
  const [chunksLoading, setChunksLoading] = useState(false);
  const [chunksError, setChunksError] = useState<string | null>(null);
  const [paperGraph, setPaperGraph] = useState<ResearchGraph | null>(null);
  const [graphLoadError, setGraphLoadError] = useState<string | null>(null);
  const [privatePdfUrl, setPrivatePdfUrl] = useState<string | null>(null);
  const [privatePdfBusy, setPrivatePdfBusy] = useState(false);
  const [privatePdfError, setPrivatePdfError] = useState<string | null>(null);
  const [ingestionStatus, setIngestionStatus] = useState<IngestionStatus | null>(null);
  const [summaryResponse, setSummaryResponse] = useState<PaperSummaryResponse | null>(null);
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const [graphRebuildBusy, setGraphRebuildBusy] = useState(false);
  const [graphRebuildMessage, setGraphRebuildMessage] = useState<string | null>(null);
  const [graphRebuildError, setGraphRebuildError] = useState<string | null>(null);

  const localPaper = allPapers.find(p => p.id === selectedPaperId);
  const paper = localPaper && remotePaper?.id === selectedPaperId
    ? { ...localPaper, ...remotePaper, abstract: remotePaper.abstract || localPaper.abstract }
    : localPaper || (remotePaper?.id === selectedPaperId ? remotePaper : null);

  useEffect(() => {
    return () => {
      if (privatePdfUrl) URL.revokeObjectURL(privatePdfUrl);
    };
  }, [privatePdfUrl]);

  const handleOpenPrivatePdf = async (disposition: 'inline' | 'attachment') => {
    if (!paper || privatePdfBusy) return;
    setPrivatePdfBusy(true);
    setPrivatePdfError(null);
    try {
      const blob = await fetchAuthorizedPdfBlob(paper.id, { disposition });
      const blobUrl = URL.createObjectURL(blob);
      if (disposition === 'attachment') {
        const a = document.createElement('a');
        a.href = blobUrl;
        a.download = paper.localFileName || `${paper.title.slice(0, 60)}.pdf`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.setTimeout(() => URL.revokeObjectURL(blobUrl), 10_000);
      } else {
        if (privatePdfUrl) URL.revokeObjectURL(privatePdfUrl);
        setPrivatePdfUrl(blobUrl);
      }
    } catch (error) {
      setPrivatePdfError(error instanceof Error ? error.message : 'Unable to load private PDF.');
    } finally {
      setPrivatePdfBusy(false);
    }
  };

  useEffect(() => {
    if (!selectedPaperId) return;
    let cancelled = false;
    setPaperMetadataLoading(true);
    setPaperLoadError(null);
    getPaperDetails(selectedPaperId).then(result => {
      if (!cancelled) {
        const localAbstract = localPaper?.abstract && !['Private PDF upload.', 'Abstract not available.'].includes(localPaper.abstract.trim())
          ? localPaper.abstract
          : '';
        setRemotePaper(localPaper ? { ...localPaper, ...result, abstract: result.abstract || localAbstract } : result);
        const idempotencyKey = `paper-opened:${selectedPaperId}:${new Date().toISOString().slice(0, 16)}`;
        void recordActivityEvent({ event_type: 'paper_opened', title: 'Opened research paper', paper_id: selectedPaperId, idempotency_key: idempotencyKey }).catch(() => undefined);
      }
    }).catch(error => { if (!cancelled) setPaperLoadError(error instanceof Error ? error.message : 'Paper metadata could not be loaded.'); })
      .finally(() => { if (!cancelled) setPaperMetadataLoading(false); });
    return () => { cancelled = true; };
  }, [selectedPaperId, localPaper]);

  useEffect(() => {
    if (!selectedPaperId) return;
    let cancelled = false;
    setIndexedChunks([]);
    setChunksError(null);
    setChunksLoading(true);
    setSummaryResponse(null);
    setSummaryError(null);
    setGraphRebuildMessage(null);
    setGraphRebuildError(null);
    Promise.allSettled([
      getPaperChunks(selectedPaperId, 50),
      getPaperIngestionStatus(selectedPaperId),
    ])
      .then(([chunksRes, statusRes]) => {
        if (cancelled) return;
        if (chunksRes.status === 'fulfilled') {
          setIndexedChunks(chunksRes.value.chunks || []);
        } else {
          setChunksError(chunksRes.reason instanceof Error ? chunksRes.reason.message : 'Indexed passages could not be loaded.');
        }
        if (statusRes.status === 'fulfilled') {
          setIngestionStatus(statusRes.value);
        }
      })
      .finally(() => {
        if (!cancelled) setChunksLoading(false);
      });
    return () => { cancelled = true; };
  }, [selectedPaperId]);

  useEffect(() => {
    if (!selectedPaperId) return;
    let cancelled = false;
    setPaperGraph(null);
    setGraphLoadError(null);
    getPaperGraph(selectedPaperId).then(result => { if (!cancelled) setPaperGraph(result); })
      .catch(error => { if (!cancelled) setGraphLoadError(error instanceof Error ? error.message : 'Knowledge graph data is unavailable.'); });
    return () => { cancelled = true; };
  }, [selectedPaperId]);

  const handleGenerateGroundedSummary = async (mode: 'simple' | 'expert' = tldrMode) => {
    if (!paper || summaryLoading) return;
    const hasPrivatePapers = paper.accessType === 'private_upload' || Boolean(paper.assetId);
    if (hasPrivatePapers && !(await allowGemini('Send private paper excerpts to Gemini for this request?'))) return;
    setSummaryLoading(true);
    setSummaryError(null);
    try {
      const result = await generatePaperSummary(paper.id, mode, hasPrivatePapers);
      setSummaryResponse(result);
    } catch (error) {
      setSummaryError(error instanceof Error ? error.message : 'Grounded summary generation failed.');
    } finally {
      setSummaryLoading(false);
    }
  };

  const handleRebuildGraph = async () => {
    if (!paper || graphRebuildBusy) return;
    const hasPrivatePapers = paper.accessType === 'private_upload' || Boolean(paper.assetId);
    if (hasPrivatePapers && !(await allowGemini('Send private paper excerpts to Gemini for this request?'))) return;
    setGraphRebuildBusy(true);
    setGraphRebuildError(null);
    setGraphRebuildMessage(null);
    try {
      const res = await rebuildPaperGraph(paper.id, hasPrivatePapers);
      setGraphRebuildMessage(res.message);
      const [freshGraph, freshStatus] = await Promise.allSettled([
        getPaperGraph(paper.id),
        getPaperIngestionStatus(paper.id),
      ]);
      if (freshGraph.status === 'fulfilled') setPaperGraph(freshGraph.value);
      if (freshStatus.status === 'fulfilled') setIngestionStatus(freshStatus.value);
    } catch (error) {
      setGraphRebuildError(error instanceof Error ? error.message : 'Knowledge graph rebuild failed.');
    } finally {
      setGraphRebuildBusy(false);
    }
  };

  if (!paper) {
    return (
      <div className="flex flex-col items-center justify-center h-full p-8 text-center bg-transparent">
        <FileText className="w-12 h-12 text-gray-400 mb-3" />
        <h2 className="text-lg font-bold text-gray-800">{selectedPaperId && !paperLoadError ? 'Loading paper details…' : selectedPaperId ? 'Paper details unavailable' : 'No paper selected'}</h2>
        {paperLoadError && <p className="mt-2 max-w-md text-sm text-gray-600">{paperLoadError}</p>}
        <button
          onClick={() => setActivePage('search')}
          className="mt-4 px-4 py-2 bg-blue-600 text-white rounded-xl text-sm font-semibold hover:bg-blue-500 transition-colors"
        >
          Return to Search
        </button>
      </div>
    );
  }

  const isSaved = savedPaperIds.includes(paper.id);
  const isCompared = comparisonPaperIds.includes(paper.id);
  const relatedPapers = allPapers.filter(p => p.id !== paper.id).slice(0, 4);
  const graphLabelById = new Map((paperGraph?.nodes || []).map(node => [node.id, node.label]));
  const paperGraphEdges = paperGraph?.edges || [];

  const collections = [
    'Foundational Reading',
    'Core Architectures',
    'Vision & Multimodal',
    'Benchmarks & Evaluation',
    'To Read This Week'
  ];

  // Formatted citations
  const year = paper.year;
  const venue = paper.venue || paper.source || 'Publication venue unavailable';
  const bibtexKey = paper.id.replace(/[^a-z0-9]/gi, '').slice(-24) || 'paper';

  const citationsRecord: Record<string, string> = {
    bibtex: paper.bibtex || `@article{${bibtexKey},\n  title={${paper.title}},\n  author={${paper.authors.join(' and ')}},\n  journal={${venue}},\n  year={${year}}${paper.doi ? `,\n  doi={${paper.doi}}` : ''}\n}`,
    apa: `${paper.authors.join(', ')} (${year || 'n.d.'}). ${paper.title}. ${venue}.${paper.doi ? ` https://doi.org/${paper.doi}` : paper.url ? ` ${paper.url}` : ''}`,
    mla: `${paper.authors.join(', ')}. "${paper.title}." ${venue}, ${year}.`,
    chicago: `${paper.authors.join(', ')}. "${paper.title}." ${venue} (${year}).`,
    ris: `TY  - JOUR\nTI  - ${paper.title}\nAU  - ${paper.authors.join('\nAU  - ')}\nPY  - ${year}\nJO  - ${venue}\nER  -`
  };

  const handleCopyCitation = () => {
    const textToCopy = citationsRecord[exportFormat];
    navigator.clipboard.writeText(textToCopy);
    setCopiedCitation(true);
    setTimeout(() => setCopiedCitation(false), 2000);
  };

  const handleDownloadCitation = () => {
    const textToDownload = citationsRecord[exportFormat];
    const extension = exportFormat === 'bibtex' ? 'bib' : exportFormat === 'ris' ? 'ris' : 'txt';
    const blob = new Blob([textToDownload], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${paper.id}-citation.${extension}`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const handleAskAI = () => {
    void openPaperChat(`Analyze "${paper.title}" by ${paper.authors.join(', ')} (${paper.year}). Break down its methodology, benchmark results, and limitations.`, [paper.id]);
  };

  const handleAuthorClick = (authorName: string) => {
    setSearchQuery(authorName);
    setActivePage('search');
  };

  const isIndexingActive = ['metadata_available', 'downloading', 'extracting', 'indexing', 'processing', 'uploaded'].includes(
    String(ingestionStatus?.status || paper.ingestionStatus || '').toLowerCase(),
  );
  const methodologyChunks = indexedChunks.filter(chunk =>
    /method|approach|framework|architecture|model|algorithm|design|theoretical|conceptual/i.test(
      `${chunk.section || chunk.metadata?.section || ''} ${chunk.text.slice(0, 260)}`,
    ),
  );
  const resultChunks = indexedChunks.filter(chunk =>
    /result|metric|evaluation|experiment|dataset|accuracy|f1|auc|finding|benchmark/i.test(
      `${chunk.section || chunk.metadata?.section || ''} ${chunk.text.slice(0, 260)}`,
    ),
  );
  const limitationChunks = indexedChunks.filter(chunk =>
    /limitation|future work|open question|constraint|drawback|weakness|challenge|discussion|conclusion/i.test(
      `${chunk.section || chunk.metadata?.section || ''} ${chunk.text.slice(0, 320)}`,
    ),
  );
  const findingGraphItems = paperGraphEdges
    .filter(edge => edge.relation === 'REPORTS_FINDING' && edge.evidence)
    .map(edge => `${graphLabelById.get(edge.target) || 'Finding'}: ${edge.evidence}${edge.page ? ` (page ${edge.page})` : ''}`);
  const activeSummaryText = summaryResponse?.mode === tldrMode
    ? summaryResponse.summary
    : (summaryResponse?.summary || paper.tldr || '');

  const tabs = [
    { id: 'overview', label: 'Overview' },
    { id: 'methodology', label: 'Methodology' },
    { id: 'results', label: 'Results & Metrics' },
    { id: 'citations', label: 'Citations & BibTeX' },
    { id: 'related', label: 'Related Papers' },
    { id: 'graph', label: 'Graph View' }
  ] as const;

  return (
    <div className="relative w-full min-h-[calc(100vh-64px)] overflow-x-hidden px-4 sm:px-6 lg:px-8 py-6 pb-24 bg-transparent">
      <div className="max-w-[1620px] mx-auto space-y-6">

        {/* ── BREADCRUMB HEADER ── */}
        <div className="flex flex-wrap items-center justify-between gap-3 pb-2">
          <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-[13px] text-gray-500 dark:text-gray-400 font-medium">
            <button
              onClick={() => setActivePage('dashboard')}
              className="hover:text-blue-600 transition-colors shrink-0"
            >
              Home
            </button>
            <ChevronRight className="w-3.5 h-3.5 text-gray-400 shrink-0" />
            <button
              onClick={() => setActivePage('search')}
              className="hover:text-blue-600 transition-colors shrink-0"
            >
              Papers
            </button>
            <ChevronRight className="w-3.5 h-3.5 text-gray-400 shrink-0" />
            <span className="min-w-0 text-gray-900 dark:text-white font-semibold max-w-[170px] sm:max-w-[450px] truncate" title={paper.title}>
              {paper.title}
            </span>
          </nav>

          <div className="flex items-center gap-2">
            <button
              onClick={() => setReaderMode(!readerMode)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[12px] font-semibold border transition-all ${
                readerMode
                  ? 'bg-amber-50 dark:bg-amber-950/60 border-amber-200 dark:border-amber-700/60 text-amber-800 dark:text-amber-200'
                  : 'rg-glass-subtle hover:bg-white/80 dark:hover:bg-white/[0.08] text-gray-600 dark:text-slate-200'
              }`}
              title="Toggle distraction-free reader mode"
            >
              <BookOpen className="w-3.5 h-3.5" />
              <span>{readerMode ? 'Exit Reader Mode' : 'Reader Mode'}</span>
            </button>

            <button
              onClick={() => setIsExportModalOpen(true)}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl rg-glass-subtle hover:bg-white/80 dark:hover:bg-white/[0.08] text-gray-700 dark:text-slate-200 text-[12px] font-semibold transition-all shadow-sm"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Cite / Export</span>
            </button>
          </div>
        </div>

        {/* ── PAPER HERO / TITLE CONTAINER ── */}
        <div className="rg-glass-elevated rounded-2xl p-6 sm:p-8 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">

            {/* Field & Venue Badges */}
            <div className="flex flex-wrap items-center gap-2">
              <span className="px-2.5 py-1 rounded-full bg-blue-50 dark:bg-blue-950/60 border border-blue-200 dark:border-blue-800/60 text-blue-700 dark:text-blue-300 font-semibold text-[11px]">
                {paper.field || 'Artificial Intelligence'}
              </span>
              <span className="px-2.5 py-1 rounded-full bg-gray-100 dark:bg-white/[0.08] border border-gray-200 dark:border-white/[0.1] text-gray-700 dark:text-slate-200 font-mono text-[11px]">
                {paper.venue || 'arXiv'} · {paper.year}
              </span>
              <span className="px-2.5 py-1 rounded-full bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800/60 text-emerald-700 dark:text-emerald-300 font-semibold text-[11px]">
                {paper.citations.toLocaleString()} citations
              </span>
            </div>

            {/* Actions: Save, Compare, Ask AI, Original PDF */}
            <div className="flex items-center gap-2 flex-wrap">
              {/* Save with Collections Dropdown */}
              <div className="relative inline-flex items-center shrink-0">
                <button
                  onClick={() => toggleSavedPaper(paper.id)}
                  className={`flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[12px] font-semibold border transition-all ${
                    isSaved
                      ? 'bg-blue-50 dark:bg-blue-950/60 border-blue-300 dark:border-blue-700/60 text-blue-700 dark:text-blue-200 shadow-sm'
                      : 'rg-glass-subtle hover:bg-white/80 dark:hover:bg-white/[0.08] text-gray-700 dark:text-slate-200'
                  }`}
                >
                  <Bookmark className="w-3.5 h-3.5" fill={isSaved ? 'currentColor' : 'none'} />
                  <span>{isSaved ? 'Saved' : 'Save'}</span>
                </button>
                {isSaved && (
                  <button
                    onClick={() => setIsCollectionMenuOpen(!isCollectionMenuOpen)}
                    className="ml-1 px-2.5 py-2 rounded-xl bg-blue-50 dark:bg-blue-950/60 border border-blue-300 dark:border-blue-700/60 text-blue-700 dark:text-blue-200 text-[11px] font-medium hover:bg-blue-100 dark:hover:bg-blue-900/60 transition-colors"
                    title="Change collection"
                  >
                    <Tag className="w-3.5 h-3.5" />
                  </button>
                )}

                {/* Collection selector menu */}
                {isCollectionMenuOpen && (
                  <div className="absolute right-0 top-full mt-2 w-56 rg-glass-elevated rounded-2xl shadow-xl p-2 z-30 space-y-1">
                    <div className="text-[10px] font-bold uppercase tracking-wider text-gray-400 px-3 py-1">
                      Assign Collection
                    </div>
                    {collections.map(col => (
                      <button
                        key={col}
                        onClick={() => {
                          setSelectedCollection(col);
                          setIsCollectionMenuOpen(false);
                        }}
                        className={`w-full text-left px-3 py-1.5 rounded-xl text-[12px] flex items-center justify-between transition-colors ${
                          selectedCollection === col ? 'bg-blue-50 text-blue-700 font-semibold' : 'text-gray-700 dark:text-gray-200 hover:bg-gray-50 dark:bg-white/[0.04]'
                        }`}
                      >
                        <span>{col}</span>
                        {selectedCollection === col && <Check className="w-3.5 h-3.5 text-blue-600" />}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Compare Button */}
              <button
                onClick={() => toggleComparisonPaper(paper.id)}
                className={`flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-[12px] font-semibold border transition-all ${
                  isCompared
                    ? 'bg-purple-50 dark:bg-purple-950/60 border-purple-300 dark:border-purple-700/60 text-purple-700 dark:text-purple-200 shadow-sm'
                    : 'rg-glass-subtle hover:bg-white/80 dark:hover:bg-white/[0.08] border-slate-200/80 dark:border-white/[0.1] text-gray-700 dark:text-slate-200'
                }`}
              >
                <GitCompare className="w-3.5 h-3.5" />
                <span>{isCompared ? `In Compare (${comparisonPaperIds.length}/10)` : 'Compare'}</span>
              </button>

              {/* Ask AI */}
              <button
                onClick={handleAskAI}
                className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-[12px] font-semibold shadow-sm transition-all"
              >
                <MessageSquare className="w-3.5 h-3.5" />
                <span>Ask AI</span>
              </button>

              {paper.accessType === 'private_upload' ? (
                <>
                  <button
                    type="button"
                    disabled={privatePdfBusy}
                    onClick={() => void handleOpenPrivatePdf('inline')}
                    className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-50 dark:bg-emerald-950/60 hover:bg-emerald-100 dark:hover:bg-emerald-900/60 text-emerald-700 dark:text-emerald-300 text-[12px] font-semibold border border-emerald-200 dark:border-emerald-800/60 transition-all disabled:opacity-60"
                  >
                    <FileText className="w-3.5 h-3.5" />
                    <span>{privatePdfBusy ? 'Loading PDF...' : privatePdfUrl ? 'Refresh Private PDF' : 'Preview Private PDF'}</span>
                  </button>
                  <button
                    type="button"
                    disabled={privatePdfBusy}
                    onClick={() => void handleOpenPrivatePdf('attachment')}
                    className="flex items-center gap-1.5 px-3 py-2 rounded-xl rg-glass-subtle hover:bg-white/80 dark:hover:bg-white/[0.08] text-gray-700 dark:text-slate-200 text-[12px] font-semibold transition-all disabled:opacity-60"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>Download PDF</span>
                  </button>
                </>
              ) : (
                paper.pdfUrl && (
                  <a
                    href={paper.pdfUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-gray-50 dark:bg-white/[0.04] hover:bg-gray-100 text-gray-700 dark:text-gray-200 text-[12px] font-semibold border border-gray-200 dark:border-white/[0.06] transition-all"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                    <span>PDF</span>
                  </a>
                )
              )}
            </div>
          </div>

          {privatePdfError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700">
              {privatePdfError}
            </div>
          )}

          {privatePdfUrl && (
            <div className="space-y-2 rounded-2xl border border-emerald-200 dark:border-emerald-800/50 bg-slate-50 dark:bg-slate-900 p-3">
              <div className="flex items-center justify-between text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                <span>Private PDF Preview (Authenticated Stream)</span>
                <button
                  type="button"
                  onClick={() => {
                    URL.revokeObjectURL(privatePdfUrl);
                    setPrivatePdfUrl(null);
                  }}
                  className="text-slate-500 hover:text-slate-800 dark:hover:text-white"
                >
                  Close Preview
                </button>
              </div>
              <iframe
                src={privatePdfUrl}
                title={`PDF preview: ${paper.title}`}
                className="h-[540px] w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white"
              />
            </div>
          )}

          <div>
            <h1 className="text-xl sm:text-2xl lg:text-3xl font-extrabold text-gray-900 dark:text-white leading-snug tracking-tight">
              {paper.title}
            </h1>

            {/* Clickable Authors */}
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 mt-3 text-[13px] text-gray-600 dark:text-gray-300">
              <span className="font-semibold text-gray-500 dark:text-gray-400">Authors:</span>
              {paper.authors.map((author, index) => (
                <span key={author} className="inline-flex items-center">
                  <button
                    onClick={() => handleAuthorClick(author)}
                    className="text-blue-600 hover:text-blue-800 hover:underline font-medium transition-colors"
                    title={`Search papers by ${author}`}
                  >
                    {author}
                  </button>
                  {index < paper.authors.length - 1 && <span className="text-gray-400 ml-2">·</span>}
                </span>
              ))}
            </div>

            {/* Active Collection Tag if saved */}
            {isSaved && (
              <div className="inline-flex items-center gap-1.5 mt-3 px-2.5 py-0.5 rounded-full bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-200 text-[11px] font-medium border border-blue-200 dark:border-blue-800/60">
                <Tag className="w-3 h-3 text-blue-600 dark:text-sky-400" />
                <span>Collection: {selectedCollection}</span>
              </div>
            )}
          </div>

          {/* Navigation Tabs */}
          <div className="flex items-center gap-1 border-t border-gray-200/60 dark:border-white/[0.06] pt-3 overflow-x-auto scrollbar-none">
            {tabs.map(tab => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`px-4 py-2 rounded-xl text-[13px] font-semibold transition-all whitespace-nowrap ${
                  activeTab === tab.id
                    ? 'bg-blue-500/15 text-blue-700 dark:text-blue-200 border border-blue-500/30 shadow-sm'
                    : 'text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:hover:text-white hover:bg-white/60 dark:hover:bg-white/[0.06]'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {/* ── TWO-COLUMN RESEARCH READING LAYOUT ── */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">

          {/* MAIN CONTENT (8 Cols) */}
          <div className="lg:col-span-8 space-y-6">

            {activeTab === 'overview' && (
              <>
                {/* ── USER-TRIGGERED GROUNDED SUMMARY (SIMPLE vs EXPERT) ── */}
                <div className="rg-glass rounded-2xl p-6 border-blue-200/70 dark:border-blue-500/25 space-y-3">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex items-center gap-2">
                      <Sparkles className="w-4 h-4 text-blue-600 dark:text-sky-400" />
                      <h2 className="text-[14px] font-bold text-gray-900 dark:text-white">
                        Grounded Summary &amp; TL;DR
                      </h2>
                      {summaryResponse && (
                        <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200">
                          {summaryResponse.answer_type === 'grounded_generation' ? 'Gemini grounded' : 'Passage grounded'} · {summaryResponse.citations.length} citations
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <div className="rg-glass-subtle flex items-center p-0.5 rounded-xl">
                        <button
                          onClick={() => setTldrMode('simple')}
                          className={`px-3 py-1 rounded-lg text-[11px] font-semibold transition-all ${
                            tldrMode === 'simple'
                              ? 'bg-blue-600 text-white shadow-xs'
                              : 'text-gray-600 dark:text-slate-300 hover:text-gray-900 dark:hover:text-white'
                          }`}
                        >
                          Simple (Intuition)
                        </button>
                        <button
                          onClick={() => setTldrMode('expert')}
                          className={`px-3 py-1 rounded-lg text-[11px] font-semibold transition-all ${
                            tldrMode === 'expert'
                              ? 'bg-blue-600 text-white shadow-xs'
                              : 'text-gray-600 dark:text-slate-300 hover:text-gray-900 dark:hover:text-white'
                          }`}
                        >
                          Expert (Rigorous)
                        </button>
                      </div>
                      <button
                        type="button"
                        onClick={() => void handleGenerateGroundedSummary(tldrMode)}
                        disabled={summaryLoading || isIndexingActive}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
                      >
                        <Sparkles className="w-3.5 h-3.5" />
                        <span>{summaryLoading ? 'Generating summary…' : summaryResponse ? 'Regenerate Grounded Summary' : 'Generate Grounded Summary'}</span>
                      </button>
                    </div>
                  </div>

                  {summaryError && <p role="alert" className="text-xs text-rose-600 dark:text-rose-300">{summaryError}</p>}
                  {activeSummaryText ? (
                    <div className="space-y-3">
                      <p className="text-[13px] text-gray-700 dark:text-slate-200 leading-relaxed font-medium whitespace-pre-wrap">
                        {activeSummaryText}
                      </p>
                      {summaryResponse && summaryResponse.citations.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 pt-1">
                          {summaryResponse.citations.map(c => (
                            <span
                              key={c.index}
                              title={c.supporting_passage}
                              className="rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-800 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-200"
                            >
                              [S{c.index}]{c.page ? ` · p.${c.page}` : ''}{c.section ? ` · ${c.section}` : ''}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ) : (
                    <p className="text-[13px] text-gray-500 dark:text-slate-400 leading-relaxed">
                      {isIndexingActive
                        ? 'This paper is currently being indexed. Summary generation will be available once vector indexing finishes.'
                        : indexedChunks.length > 0
                          ? 'Click "Generate Grounded Summary" to synthesize an evidence-cited overview directly from the indexed passages.'
                          : 'No verified summary is available yet. Index the paper PDF or click Generate Grounded Summary once passages or an abstract are available.'}
                    </p>
                  )}
                </div>

                {/* Abstract Card */}
                <div className={`rg-glass rounded-2xl p-6 space-y-3 ${
                  readerMode ? 'font-serif text-[15px] leading-loose max-w-[68ch] mx-auto' : ''
                }`}>
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-[15px] font-bold text-gray-900 dark:text-white">
                      Abstract
                    </h2>
                    {paper.abstractProvenance && (
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600 dark:bg-white/10 dark:text-slate-300">
                        {paper.abstractProvenance.section || 'Abstract'}{paper.abstractProvenance.page ? ` · Page ${paper.abstractProvenance.page}` : ''}
                      </span>
                    )}
                  </div>
                  <p className="text-[14px] text-gray-700 dark:text-slate-200 leading-relaxed max-w-[72ch]">
                  {paper.abstract && !['Private PDF upload.', 'Abstract not available.', 'Abstract not available in the uploaded metadata.'].includes(paper.abstract.trim())
                    ? paper.abstract
                    : paperMetadataLoading
                      ? 'Loading verified abstract…'
                      : isIndexingActive
                        ? 'PDF extraction and indexing are in progress. Check back shortly.'
                        : 'Not reported in the available source metadata or extracted PDF structure.'}
                  </p>
                </div>

                {/* Key Contributions & Findings */}
                <div className="rg-glass rounded-2xl p-6 space-y-3">
                  <h2 className="text-[15px] font-bold text-gray-900 dark:text-white">
                    Key contributions &amp; findings
                  </h2>
                  <ul className="space-y-2 text-[14px] text-gray-700 dark:text-slate-200 leading-relaxed">
                    {(summaryResponse?.key_findings?.length ? summaryResponse.key_findings : paper.keyFindings?.length ? paper.keyFindings : findingGraphItems).length > 0 ? (
                      (summaryResponse?.key_findings?.length ? summaryResponse.key_findings : paper.keyFindings?.length ? paper.keyFindings : findingGraphItems)!.map((finding, idx) => (
                        <li key={idx} className="flex items-start gap-2.5">
                          <span className="w-1.5 h-1.5 rounded-full bg-blue-600 dark:bg-sky-400 mt-2 shrink-0" />
                          <span>{finding}</span>
                        </li>
                      ))
                    ) : (
                      <li className="text-gray-500 dark:text-slate-400">
                        {chunksLoading ? 'Loading indexed findings…' : isIndexingActive ? 'Paper indexing is still in progress.' : 'No explicit findings extracted yet. Run Generate Grounded Summary or inspect indexed passages below.'}
                      </li>
                    )}
                  </ul>
                </div>

                {/* Methodology & Benchmark Architecture */}
                <div className="rg-glass rounded-2xl p-6 space-y-3">
                  <h2 className="text-[15px] font-bold text-gray-900 dark:text-white">
                    Methodology &amp; framework evidence
                  </h2>
                  {summaryResponse?.methodology && summaryResponse.methodology !== 'Not reported in the selected source' && (
                    <p className="rounded-xl bg-blue-50/70 p-3 text-sm text-gray-800 dark:bg-blue-950/30 dark:text-slate-100">{summaryResponse.methodology}</p>
                  )}
                  <IndexedPassages
                    chunks={methodologyChunks.length > 0 ? methodologyChunks : indexedChunks}
                    loading={chunksLoading}
                    error={chunksError}
                    empty={isIndexingActive ? 'Indexing in progress — passages will appear once completed.' : 'No methodology passages are indexed for this paper yet.'}
                  />
                </div>

                {/* Limitations & Future Directions */}
                <div className="rg-glass rounded-2xl p-6 space-y-3">
                  <h2 className="text-[15px] font-bold text-gray-900 dark:text-white">
                    Limitations &amp; future directions
                  </h2>
                  {summaryResponse?.limitations ? (
                    <p className="text-[14px] text-gray-700 dark:text-gray-200 leading-relaxed">{summaryResponse.limitations}</p>
                  ) : limitationChunks.length > 0 ? (
                    <IndexedPassages chunks={limitationChunks.slice(0, 4)} loading={chunksLoading} error={chunksError} empty="Not reported in the selected source." />
                  ) : (
                    <p className="text-[14px] text-gray-500 dark:text-slate-400 leading-relaxed">
                      {chunksLoading ? 'Checking indexed passages…' : 'Not reported in the selected source passages.'}
                    </p>
                  )}
                </div>
              </>
            )}

            {activeTab === 'methodology' && (
              <div className="bg-white dark:bg-[#111D35] rounded-2xl p-6 border border-gray-200 dark:border-white/[0.06] shadow-sm space-y-4">
                <h2 className="text-[16px] font-bold text-gray-900 dark:text-white">Methodology, concepts &amp; formulation</h2>
                {summaryResponse?.methodology && (
                  <p className="rounded-xl border border-blue-200/70 bg-blue-50/60 p-4 text-sm text-gray-800 dark:border-blue-900/40 dark:bg-blue-950/30 dark:text-slate-100">{summaryResponse.methodology}</p>
                )}
                <IndexedPassages
                  chunks={methodologyChunks.length > 0 ? methodologyChunks : indexedChunks}
                  loading={chunksLoading}
                  error={chunksError}
                  empty={isIndexingActive ? 'Indexing in progress…' : 'Not reported in the selected source.'}
                />
              </div>
            )}

            {activeTab === 'results' && (
              <div className="bg-white dark:bg-[#111D35] rounded-2xl p-6 border border-gray-200 dark:border-white/[0.06] shadow-sm space-y-4">
                <h2 className="text-[16px] font-bold text-gray-900 dark:text-white">Results, metrics &amp; evaluation evidence</h2>
                {summaryResponse?.results_metrics && (
                  <p className="rounded-xl border border-emerald-200/70 bg-emerald-50/60 p-4 text-sm text-gray-800 dark:border-emerald-900/40 dark:bg-emerald-950/30 dark:text-slate-100">{summaryResponse.results_metrics}</p>
                )}
                <IndexedPassages
                  chunks={resultChunks}
                  loading={chunksLoading}
                  error={chunksError}
                  empty={indexedChunks.length > 0 ? 'Not reported in the selected source (conceptual or non-experimental studies may not report numerical evaluation metrics).' : isIndexingActive ? 'Indexing in progress…' : 'No result or evaluation passages are indexed for this paper yet.'}
                />
              </div>
            )}

            {activeTab === 'citations' && (
              <div className="bg-white dark:bg-[#111D35] rounded-2xl p-6 border border-gray-200 dark:border-white/[0.06] shadow-sm space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="text-[16px] font-bold text-gray-900 dark:text-white">BibTeX Citation</h2>
                  <button
                    onClick={handleCopyCitation}
                    className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gray-100 hover:bg-gray-200 text-gray-700 dark:text-gray-200 text-[12px] font-medium transition-colors"
                  >
                    {copiedCitation ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                    <span>{copiedCitation ? 'Copied Citation!' : 'Copy BibTeX'}</span>
                  </button>
                </div>
                <pre className="p-4 rounded-xl bg-gray-900 text-cyan-300 font-mono text-[12px] overflow-x-auto leading-relaxed">
                  {citationsRecord.bibtex}
                </pre>
              </div>
            )}

            {activeTab === 'related' && (
              <div className="bg-white dark:bg-[#111D35] rounded-2xl p-6 border border-gray-200 dark:border-white/[0.06] shadow-sm space-y-3">
                <h2 className="text-[16px] font-bold text-gray-900 dark:text-white">Directly related research</h2>
                <div className="divide-y divide-gray-100">
                  {relatedPapers.map(rel => (
                    <div key={rel.id} className="py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div>
                        <h4
                          onClick={() => setSelectedPaperId(rel.id)}
                          className="text-[14px] font-bold text-gray-900 dark:text-white hover:text-blue-600 cursor-pointer"
                        >
                          {rel.title}
                        </h4>
                        <p className="text-[12px] text-gray-500 dark:text-gray-400 mt-0.5">
                          {rel.authors[0]} et al. · {rel.year} · {rel.citations.toLocaleString()} citations
                        </p>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <button
                          onClick={() => toggleComparisonPaper(rel.id)}
                          className={`px-3 py-1.5 text-[11px] font-semibold rounded-lg border transition-colors ${
                            comparisonPaperIds.includes(rel.id)
                              ? 'bg-purple-50 border-purple-200 text-purple-700'
                              : 'bg-white dark:bg-[#111D35] hover:bg-gray-50 dark:bg-white/[0.04] border-gray-200 dark:border-white/[0.06] text-gray-700 dark:text-gray-200'
                          }`}
                        >
                          {comparisonPaperIds.includes(rel.id) ? 'In Compare' : '+ Compare'}
                        </button>
                        <button
                          onClick={() => setSelectedPaperId(rel.id)}
                          className="px-3 py-1.5 bg-gray-50 dark:bg-white/[0.04] hover:bg-gray-100 text-gray-700 dark:text-gray-200 text-[11px] font-semibold rounded-lg border border-gray-200 dark:border-white/[0.06] transition-colors"
                        >
                          Inspect
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {activeTab === 'graph' && (
              <div className="bg-[#06111F] rounded-2xl p-6 border border-blue-900/40 shadow-xl space-y-4 text-white">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-[16px] font-bold text-white flex items-center gap-2">
                    <Network className="w-4 h-4 text-cyan-400" />
                    Citation &amp; methodology neighborhood
                  </h2>
                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() => void handleRebuildGraph()}
                      disabled={graphRebuildBusy || isIndexingActive}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600/80 px-3 py-1.5 text-[12px] font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${graphRebuildBusy ? 'animate-spin' : ''}`} />
                      <span>{graphRebuildBusy ? 'Rebuilding graph…' : 'Rebuild Graph from Vectors'}</span>
                    </button>
                    <button
                      onClick={() => setActivePage('graph')}
                      className="text-[12px] text-cyan-300 hover:underline"
                    >
                      Open Full Graph Explorer →
                    </button>
                  </div>
                </div>
                {(graphRebuildMessage || graphRebuildError) && (
                  <p className={`text-xs ${graphRebuildError ? 'text-rose-300' : 'text-emerald-300'}`}>
                    {graphRebuildError || graphRebuildMessage}
                  </p>
                )}
                <div className="min-h-56 rounded-xl bg-[#09152E] border border-white/10 p-4">
                  {paperGraphEdges.length ? <div className="space-y-3">
                    {paperGraphEdges.map(edge => <article key={edge.id} className="rounded-lg border border-white/10 bg-white/[0.04] p-3">
                      <div className="flex flex-wrap items-center gap-2 text-sm"><span className="font-semibold text-cyan-200">{paper.title}</span><span className="rounded-full bg-blue-500/20 px-2 py-0.5 text-[10px] font-bold text-blue-200">{edge.relation}</span><span className="font-semibold text-violet-200">{graphLabelById.get(edge.source === paper.id ? edge.target : edge.source) || graphLabelById.get(edge.target) || 'Research entity'}</span></div>
                      {edge.evidence && <p className="mt-2 text-xs leading-relaxed text-gray-300">Evidence: {edge.evidence}{edge.page ? ` · page ${edge.page}` : ''}</p>}
                    </article>)}
                  </div> : <div className="flex min-h-48 flex-col items-center justify-center text-center">
                    <Network className="h-9 w-9 text-cyan-400" />
                    <p className="mt-3 text-sm text-gray-300">{graphLoadError || 'No graph entities have been indexed for this paper yet.'}</p>
                    <button type="button" onClick={() => setActivePage('search')} className="mt-3 rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-500">Find paper in Search</button>
                  </div>}
                </div>
              </div>
            )}

          </div>

          {/* RIGHT PANEL: PAPER INFORMATION & MINI GRAPH (4 Cols) */}
          <div className="lg:col-span-4 space-y-6">

            {/* Paper Information Card */}
            <div className="rg-glass rounded-2xl p-5 space-y-4">
              <h3 className="text-[14px] font-bold text-gray-900 dark:text-white pb-2 border-b border-gray-200/60 dark:border-white/[0.08]">
                Paper information
              </h3>

              <div className="space-y-3 text-[13px]">
                <div className="flex items-center justify-between">
                  <span className="text-gray-500 dark:text-gray-400">Citations</span>
                  <span className="font-bold text-gray-900 dark:text-white">{paper.citationCountAvailable === false ? 'Not provided' : paper.citations.toLocaleString()}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-gray-500 dark:text-gray-400">Publication year</span>
                  <span className="font-semibold text-gray-900 dark:text-white">{paper.year || 'Not provided'}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-gray-500 dark:text-gray-400">Venue / Archive</span>
                  <span className="font-semibold text-gray-900 dark:text-white">{paper.venue || paper.source || 'Not provided'}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-gray-500 dark:text-gray-400">Research field</span>
                  <span className="font-semibold text-blue-600">{paper.field || 'Not provided by source'}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-gray-500 dark:text-gray-400">Open access</span>
                    <span className={`font-bold ${paper.accessType === 'private_upload' ? 'text-violet-600' : paper.openAccess ? 'text-emerald-600' : 'text-gray-500'}`}>
                      {paper.accessType === 'private_upload'
                        ? 'Private Upload'
                        : paper.openAccess
                          ? 'Listed open access'
                          : 'Not listed as open access'}
                    </span>
                </div>
              </div>

              <div className="pt-2">
                <button
                  onClick={() => setIsExportModalOpen(true)}
                  className="w-full py-2 bg-gray-50 dark:bg-white/[0.04] hover:bg-gray-100 text-gray-700 dark:text-gray-200 text-[12px] font-semibold rounded-xl border border-gray-200 dark:border-white/[0.06] flex items-center justify-center gap-1.5 transition-colors"
                >
                  <Copy className="w-3.5 h-3.5" />
                  <span>Export Citation</span>
                </button>
              </div>
            </div>

            {/* Mini Knowledge Graph Connections Card */}
            <div className="rg-glass rounded-2xl p-5 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-[14px] font-bold text-gray-900 dark:text-white flex items-center gap-1.5">
                  <Share2 className="w-4 h-4 text-blue-600 dark:text-sky-400" />
                  Knowledge connections
                </h3>
              </div>

              <div className="space-y-2 pt-1">
                {paperGraphEdges.slice(0, 4).map(edge => <div key={edge.id} className="rg-glass-subtle rounded-xl p-2.5 text-[12px]">
                  <div className="flex items-center justify-between gap-2"><span className="font-medium text-gray-500 dark:text-slate-400">{edge.relation.replaceAll('_', ' ')}</span><span className="text-right font-bold text-gray-900 dark:text-white">{graphLabelById.get(edge.source === paper.id ? edge.target : edge.source) || graphLabelById.get(edge.target) || 'Research entity'}</span></div>
                  {edge.evidence && <p className="mt-1 line-clamp-2 text-[11px] text-gray-500 dark:text-slate-300">{edge.evidence}{edge.page ? ` · page ${edge.page}` : ''}</p>}
                </div>)}
                {!paperGraphEdges.length && <p className="rg-glass-subtle rounded-xl p-3 text-[12px] text-gray-500 dark:text-slate-300">{graphLoadError || 'No indexed graph relationships are available for this paper yet.'}</p>}
              </div>

              <button
                onClick={() => setActivePage('graph')}
                className="w-full mt-2 py-2 bg-blue-50 dark:bg-blue-950/60 hover:bg-blue-100 dark:hover:bg-blue-900/60 text-blue-700 dark:text-sky-300 border border-blue-200/70 dark:border-blue-800/60 text-[12px] font-bold rounded-xl transition-colors flex items-center justify-center gap-1.5"
              >
                <Network className="w-3.5 h-3.5" />
                <span>Explore in Knowledge Graph</span>
              </button>
            </div>

          </div>

        </div>

      </div>

      {/* ── CITATION EXPORT MODAL ── */}
      {isExportModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white dark:bg-[#111D35] rounded-3xl max-w-lg w-full border border-gray-200 dark:border-white/[0.06] shadow-2xl p-6 space-y-4">
            <div className="flex items-center justify-between pb-2 border-b border-gray-100 dark:border-white/[0.04]">
              <h3 className="text-[16px] font-bold text-gray-900 dark:text-white flex items-center gap-2">
                <Download className="w-4 h-4 text-blue-600" />
                Export Citation
              </h3>
              <button
                onClick={() => setIsExportModalOpen(false)}
                className="p-1 rounded-lg hover:bg-gray-100 text-gray-400 hover:text-gray-700 dark:text-gray-200 transition-colors"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Format selection tabs */}
            <div className="flex items-center gap-1 p-1 bg-gray-100 rounded-xl overflow-x-auto">
              {(['bibtex', 'apa', 'mla', 'chicago', 'ris'] as const).map(fmt => (
                <button
                  key={fmt}
                  onClick={() => setExportFormat(fmt)}
                  className={`flex-1 py-1.5 px-2 rounded-lg text-[11px] font-bold uppercase transition-all whitespace-nowrap ${
                    exportFormat === fmt ? 'bg-white dark:bg-[#111D35] text-blue-700 shadow-xs' : 'text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:text-white'
                  }`}
                >
                  {fmt}
                </button>
              ))}
            </div>

            {/* Citation Preview */}
            <div className="relative">
              <pre className="p-4 rounded-xl bg-gray-900 text-cyan-300 font-mono text-[11px] max-h-48 overflow-y-auto leading-relaxed whitespace-pre-wrap">
                {citationsRecord[exportFormat]}
              </pre>
            </div>

            {/* Modal Actions */}
            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                onClick={handleDownloadCitation}
                className="px-4 py-2 rounded-xl bg-gray-100 hover:bg-gray-200 text-gray-700 dark:text-gray-200 text-[12px] font-semibold transition-colors"
              >
                Download File
              </button>
              <button
                onClick={handleCopyCitation}
                className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-[12px] font-semibold flex items-center gap-1.5 transition-colors shadow-sm"
              >
                {copiedCitation ? <Check className="w-3.5 h-3.5 text-white" /> : <Copy className="w-3.5 h-3.5" />}
                <span>{copiedCitation ? 'Copied!' : 'Copy to Clipboard'}</span>
              </button>
            </div>
          </div>
        </div>
      )}

    </div>
  );
};

const IndexedPassages: React.FC<{
  chunks: PaperChunkSummary[];
  loading: boolean;
  error: string | null;
  empty: string;
}> = ({ chunks, loading, error, empty }) => (
  <div className="space-y-3">
    {loading && <p className="text-sm text-gray-500">Loading indexed passages…</p>}
    {error && <p role="alert" className="text-sm text-rose-600">{error}</p>}
    {!loading && !error && chunks.length === 0 && <p className="text-sm text-gray-500">{empty}</p>}
    {chunks.map((chunk, index) => (
      <article key={chunk.chunk_id || chunk.id || index} className="rounded-xl border border-gray-200/70 dark:border-white/10 p-4">
        <p className="text-sm leading-relaxed text-gray-700 dark:text-slate-200">{chunk.text}</p>
        <p className="mt-2 text-xs text-gray-500">
          {[chunk.section || chunk.metadata?.section, (chunk.page ?? chunk.metadata?.page) ? `page ${chunk.page ?? chunk.metadata?.page}` : null].filter(Boolean).join(' · ') || 'Indexed passage'}
        </p>
      </article>
    ))}
  </div>
);
