import React, { useCallback, useEffect, useState } from 'react';
import { useApp } from '../../context/AppContext';
import { comparePapers, type CompareResponse } from '../../services/api';
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  Download,
  GitCompare,
  LayoutPanelLeft,
  LoaderCircle,
  MessageSquare,
  Network,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from 'lucide-react';

export const ComparePage: React.FC = () => {
  const {
    comparisonPaperIds,
    toggleComparisonPaper,
    allPapers,
    activeWorkspace,
    activeWorkspacePapers,
    setActivePage,
    setSearchQuery,
    setSelectedPaperId,
  } = useApp();

  const [isAddOpen, setIsAddOpen] = useState(false);
  const [addSearchQuery, setAddSearchQuery] = useState('');
  const [showDiffOnly, setShowDiffOnly] = useState(false);
  const [baselineId, setBaselineId] = useState<string | null>(null);
  const [focusQuestion, setFocusQuestion] = useState('');
  const [compareResult, setCompareResult] = useState<CompareResponse | null>(null);
  const [compareLoading, setCompareLoading] = useState(false);
  const [compareError, setCompareError] = useState<string | null>(null);

  const selectedPapers = comparisonPaperIds.length >= 2
    ? allPapers.filter(p => comparisonPaperIds.includes(p.id)).slice(0, 10)
    : activeWorkspacePapers.length >= 2
      ? activeWorkspacePapers.slice(0, 10)
      : allPapers.slice(0, Math.min(3, allPapers.length));

  const selectedIdsKey = selectedPapers.map(p => p.id).join('|');

  const aspects = [
    { key: 'year', label: 'Publication Year', group: 'Overview' },
    { key: 'problem', label: 'Research Problem', group: 'Problem & Method' },
    { key: 'method', label: 'Core Method', group: 'Problem & Method' },
    { key: 'architecture', label: 'Network Architecture', group: 'Architecture' },
    { key: 'dataset', label: 'Primary Datasets', group: 'Data & Training' },
    { key: 'training', label: 'Training Objective', group: 'Data & Training' },
    { key: 'metrics', label: 'Key Evaluation Metrics', group: 'Results & Metrics' },
    { key: 'results', label: 'Empirical Results', group: 'Results & Metrics' },
    { key: 'strengths', label: 'Key Strengths', group: 'Overview' },
    { key: 'limitations', label: 'Limitations & Bottlenecks', group: 'Limitations' },
    { key: 'reproducibility', label: 'Reproducibility', group: 'Limitations' },
  ];

  const runComparison = useCallback(async (questionOverride?: string, signal?: AbortSignal) => {
    const ids = selectedIdsKey ? selectedIdsKey.split('|') : [];
    if (ids.length < 2) {
      return;
    }
    setCompareLoading(true);
    setCompareError(null);
    try {
      const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(activeWorkspace.id);
      const backendWsId = activeWorkspace.isBackendSynced && isUuid ? activeWorkspace.id : undefined;
      const result = await comparePapers(
        ids,
        { workspaceId: backendWsId, focusQuestion: (questionOverride ?? focusQuestion).trim() || undefined },
        signal,
      );
      if (!signal?.aborted) {
        setCompareResult(result);
      }
    } catch (error) {
      if (!signal?.aborted) {
        setCompareResult(null);
        setCompareError(
          error instanceof Error
            ? error.message
            : 'RAG + Knowledge Graph comparison could not be loaded.',
        );
      }
    } finally {
      if (!signal?.aborted) {
        setCompareLoading(false);
      }
    }
  }, [activeWorkspace.id, activeWorkspace.isBackendSynced, focusQuestion, selectedIdsKey]);

  useEffect(() => {
    const ids = selectedIdsKey ? selectedIdsKey.split('|') : [];
    if (ids.length < 2) {
      return;
    }
    const controller = new AbortController();
    const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(activeWorkspace.id);
    const backendWsId = activeWorkspace.isBackendSynced && isUuid ? activeWorkspace.id : undefined;
    comparePapers(ids, { workspaceId: backendWsId }, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) {
          setCompareResult(result);
          setCompareError(null);
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted) {
          setCompareResult(null);
          setCompareError(
            error instanceof Error
              ? error.message
              : 'RAG + Knowledge Graph comparison could not be loaded.',
          );
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setCompareLoading(false);
        }
      });
    return () => controller.abort();
  }, [activeWorkspace.id, activeWorkspace.isBackendSynced, selectedIdsKey]);

  const activeCompareResult = selectedPapers.length >= 2 && compareResult?.paper_ids.join('|') === selectedIdsKey
    ? compareResult
    : null;

  const handleAskAIAboutComparison = () => {
    const paperTitles = selectedPapers.map(p => `"${p.title}"`).join(' vs ');
    setSearchQuery(
      `Generate a structured comparative synthesis between ${paperTitles}. Analyze their architectural differences, empirical trade-offs, shared Knowledge Graph concepts, and which to use for specific research workflows.`,
    );
    setActivePage('chat');
  };

  const getCellValue = (paperId: string, aspectKey: string) => {
    const backendValue = activeCompareResult?.matrix?.[paperId]?.[aspectKey];
    if (backendValue) return backendValue;

    const paper = selectedPapers.find(p => p.id === paperId);
    if (!paper) return 'Not available.';
    if (aspectKey === 'year') return paper.year ? `${paper.year}${paper.venue ? ` (${paper.venue})` : ''}` : (paper.venue || 'N/A');
    if (aspectKey === 'problem') return paper.abstract ? `${paper.abstract.slice(0, 140)}${paper.abstract.length > 140 ? '...' : ''}` : 'Abstract not indexed yet.';
    if (aspectKey === 'method') return paper.field || 'Index paper to extract methodology from text & graph.';
    if (aspectKey === 'results') return paper.citationCountAvailable ? `${paper.citations.toLocaleString()} citations recorded.` : 'Index full text to inspect empirical metrics.';
    if (aspectKey === 'strengths') return paper.keyFindings?.[0] || 'Index paper for RAG & Knowledge Graph breakdown.';
    if (aspectKey === 'reproducibility') return paper.doi ? `DOI: ${paper.doi}` : (paper.url || 'Source metadata record');
    return 'Index paper to extract from ChromaDB & Neo4j.';
  };

  const isDifferentFromBaseline = (paperId: string, aspectKey: string) => {
    if (!baselineId || paperId === baselineId) return false;
    return getCellValue(paperId, aspectKey) !== getCellValue(baselineId, aspectKey);
  };

  const hasDifferencesInRow = (aspectKey: string) => {
    const values = selectedPapers.map(p => getCellValue(p.id, aspectKey));
    return new Set(values).size > 1;
  };

  const handleExportComparison = () => {
    const headerRow = `| Aspect | ${selectedPapers.map(p => p.title.replace(/\|/g, '/')).join(' | ')} |`;
    const sepRow = `|---|${selectedPapers.map(() => '---').join('|')}|`;
    const bodyRows = aspects.map(a =>
      `| ${a.label} | ${selectedPapers.map(p => getCellValue(p.id, a.key).replace(/\n/g, ' ').replace(/\|/g, '/')).join(' | ')} |`,
    );
    const sharedSection = (activeCompareResult?.shared_connections || []).length > 0
      ? `\n\n## Shared Knowledge Graph Connections\n${activeCompareResult!.shared_connections.map(c =>
        `- **${c.entity}** (${c.entity_type}): connects ${c.paper_titles.join(', ')} via ${c.relations.join(', ')}`,
      ).join('\n')}`
      : '';
    const citationsSection = (activeCompareResult?.citations || []).length > 0
      ? `\n\n## Supporting RAG Passages\n${activeCompareResult!.citations.map(c =>
        `- **[S${c.index}] ${c.title}**: ${c.supporting_passage}`,
      ).join('\n')}`
      : '';
    const md = `# ResearchGraph AI — Paper Comparison\n\n${headerRow}\n${sepRow}\n${bodyRows.join('\n')}${sharedSection}${citationsSection}\n`;
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `ResearchGraph-Comparison-${new Date().toISOString().slice(0, 10)}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const candidatePapersToAdd = allPapers.filter(p => {
    if (selectedPapers.some(sp => sp.id === p.id)) return false;
    if (!addSearchQuery.trim()) return true;
    const q = addSearchQuery.toLowerCase();
    return p.title.toLowerCase().includes(q) || p.authors.some(a => a.toLowerCase().includes(q));
  });

  const sharedConnections = activeCompareResult?.shared_connections || [];
  const citations = activeCompareResult?.citations || [];

  return (
    <div className="relative w-full h-full min-h-[calc(100vh-60px)] flex flex-col p-4 sm:p-6 lg:p-8 pb-24 bg-transparent">
      <div className="max-w-[1440px] w-full mx-auto space-y-6 flex-1 flex flex-col">
        {/* ── HEADER ── */}
        <div className="bg-white dark:bg-[#111D35] rounded-2xl p-6 border border-gray-200 dark:border-white/[0.06] shadow-sm space-y-4 shrink-0">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <button
                onClick={() => setActivePage('dashboard')}
                className="p-2 rounded-xl text-gray-400 dark:text-gray-500 hover:text-gray-900 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-white/[0.04] transition-colors"
                title="Return to Home"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
              <div>
                <h1 className="text-xl sm:text-2xl font-bold text-gray-900 dark:text-white tracking-tight flex items-center gap-2">
                  <GitCompare className="w-5 h-5 text-blue-600 dark:text-blue-400" />
                  Compare Papers (RAG + Knowledge Graph)
                </h1>
                <p className="text-[13px] text-gray-500 dark:text-gray-400 mt-0.5">
                  Side-by-side comparison grounded in indexed ChromaDB passages and shared Neo4j entity connections (up to 10 papers).
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-2 mr-3 text-[13px] font-medium text-gray-700 dark:text-gray-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={showDiffOnly}
                  onChange={(e) => setShowDiffOnly(e.target.checked)}
                  className="rounded text-blue-600 focus:ring-blue-500 bg-gray-100 border-gray-300"
                />
                Show differences only
              </label>

              <button
                onClick={() => void runComparison()}
                disabled={compareLoading || selectedPapers.length < 2}
                className="px-3.5 py-1.5 rounded-xl border border-gray-200 dark:border-white/[0.06] text-gray-700 dark:text-gray-200 bg-white dark:bg-[#111D35] hover:bg-gray-50 dark:hover:bg-white/[0.04] disabled:opacity-50 font-semibold text-[12px] flex items-center gap-1.5 shadow-sm transition-all"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${compareLoading ? 'animate-spin' : ''}`} />
                <span>Refresh Synthesis</span>
              </button>

              <button
                onClick={() => setIsAddOpen(!isAddOpen)}
                className="px-3.5 py-1.5 rounded-xl border border-gray-200 dark:border-white/[0.06] text-gray-700 dark:text-gray-200 bg-white dark:bg-[#111D35] hover:bg-gray-50 dark:hover:bg-white/[0.04] font-semibold text-[12px] flex items-center gap-1.5 shadow-sm transition-all"
              >
                <Plus className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
                <span>Add ({selectedPapers.length}/10)</span>
              </button>

              <button
                onClick={handleExportComparison}
                className="px-3.5 py-1.5 rounded-xl border border-gray-200 dark:border-white/[0.06] text-gray-700 dark:text-gray-200 bg-white dark:bg-[#111D35] hover:bg-gray-50 dark:hover:bg-white/[0.04] font-semibold text-[12px] flex items-center gap-1.5 shadow-sm transition-all"
              >
                <Download className="w-3.5 h-3.5" />
                <span>Export .md</span>
              </button>
            </div>
          </div>

          {/* Focus Question Bar */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void runComparison(focusQuestion);
            }}
            className="flex flex-col sm:flex-row gap-2 pt-2 border-t border-gray-100 dark:border-white/[0.04]"
          >
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
              <input
                type="text"
                value={focusQuestion}
                onChange={(e) => setFocusQuestion(e.target.value)}
                placeholder="Optional comparison focus (e.g., How do their training objectives and datasets compare?)..."
                className="w-full pl-9 pr-3 py-2 text-sm bg-gray-50 dark:bg-white/[0.04] border border-gray-200 dark:border-white/[0.06] rounded-xl text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 transition-all"
              />
            </div>
            <button
              type="submit"
              disabled={compareLoading || selectedPapers.length < 2}
              className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-[12px] font-semibold flex items-center justify-center gap-1.5 shadow-sm transition-colors"
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>Compare via RAG + Graph</span>
            </button>
          </form>

          {/* Add Paper Quick Selector Dropdown */}
          {isAddOpen && (
            <div className="pt-3 border-t border-gray-100 dark:border-white/[0.04] flex flex-col gap-3">
              <div className="relative w-full max-w-md">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
                <input
                  type="text"
                  value={addSearchQuery}
                  onChange={(e) => setAddSearchQuery(e.target.value)}
                  placeholder="Filter workspace papers to add..."
                  className="w-full pl-9 pr-3 py-2 text-sm bg-gray-50 dark:bg-white/[0.04] border border-gray-200 dark:border-white/[0.06] rounded-lg text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 transition-all"
                />
              </div>
              <div className="flex flex-wrap gap-2 items-center">
                <span className="text-[11px] font-bold text-gray-400 dark:text-gray-500 uppercase tracking-wider">Available:</span>
                {candidatePapersToAdd.slice(0, 12).map(p => (
                  <button
                    key={p.id}
                    onClick={() => toggleComparisonPaper(p.id)}
                    className="px-3 py-1 bg-gray-50 dark:bg-white/[0.04] hover:bg-blue-50 dark:hover:bg-blue-950/50 hover:text-blue-700 dark:hover:text-blue-300 border border-gray-200 dark:border-white/[0.06] rounded-lg text-[11px] font-medium text-gray-700 dark:text-gray-200 transition-colors"
                  >
                    + {p.title.slice(0, 40)}{p.title.length > 40 ? '...' : ''}
                  </button>
                ))}
                {candidatePapersToAdd.length === 0 && (
                  <span className="text-[12px] text-gray-500 dark:text-gray-400">
                    No matching additional papers in workspace. Search & index more papers first.
                  </span>
                )}
              </div>
            </div>
          )}
        </div>

        {/* ── KNOWLEDGE GRAPH CONNECTIONS + RAG SYNTHESIS BOX ── */}
        {selectedPapers.length >= 2 && (
          <div className="bg-gradient-to-r from-blue-50 dark:from-blue-900/20 to-indigo-50 dark:to-indigo-900/20 rounded-2xl p-6 border border-blue-100 dark:border-blue-900/30 shadow-sm shrink-0 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 flex-wrap">
                <h2 className="text-[14px] font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  {compareLoading ? <LoaderCircle className="w-4 h-4 text-blue-600 animate-spin" /> : <Sparkles className="w-4 h-4 text-blue-600" />}
                  RAG + Knowledge Graph Synthesis
                </h2>
                {activeCompareResult && (
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-white/80 dark:bg-slate-900/70 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800/60">
                    {activeCompareResult.answer_type === 'grounded_generation'
                      ? 'Grounded LLM + RAG + Graph'
                      : activeCompareResult.answer_type === 'retrieval_only'
                        ? 'Retrieved Passages + Graph'
                        : 'Pending Paper Indexing'}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setActivePage('graph')}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white dark:bg-slate-900/80 border border-blue-200 dark:border-blue-800/60 text-blue-700 dark:text-blue-300 hover:bg-blue-50 text-[12px] font-semibold transition-colors shadow-sm"
                >
                  <Network className="w-3.5 h-3.5" />
                  <span>Open Knowledge Graph</span>
                </button>
                <button
                  onClick={handleAskAIAboutComparison}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-[12px] font-semibold transition-colors shadow-sm"
                >
                  <MessageSquare className="w-3.5 h-3.5" />
                  <span>Ask AI About Comparison</span>
                </button>
              </div>
            </div>

            {compareError && (
              <div className="rounded-xl bg-amber-50/90 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800/50 px-3.5 py-2.5 text-[12px] text-amber-800 dark:text-amber-200">
                Showing local workspace metadata: {compareError}
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-5 text-[13px] text-gray-700 dark:text-gray-200">
              <div className="space-y-3">
                <div className="flex items-start gap-2">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                  <p>
                    <strong>Synthesis & Recommendation:</strong>{' '}
                    {activeCompareResult?.summary?.recommendation || 'Select & index papers via Search to unlock grounded cross-paper RAG synthesis.'}
                  </p>
                </div>
                <div className="flex items-start gap-2">
                  <LayoutPanelLeft className="w-4 h-4 text-blue-600 shrink-0 mt-0.5" />
                  <p>
                    <strong>Graph Connections:</strong>{' '}
                    {activeCompareResult?.summary?.connections_narrative || 'Shared concepts, methods, models, datasets, and authors will appear once indexed into Neo4j.'}
                  </p>
                </div>
              </div>
              <div className="bg-white/80 dark:bg-[#111D35]/70 p-3.5 rounded-xl border border-white dark:border-white/[0.06]">
                <p className="font-medium text-gray-900 dark:text-white mb-1 flex items-center gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-500" />
                  <span>Key Trade-offs & Conflicts:</span>
                </p>
                <p className="text-[12.5px] leading-relaxed">
                  {activeCompareResult?.summary?.key_conflicts || 'Comparison highlights architectural and empirical differences directly from retrieved excerpts.'}
                </p>
              </div>
            </div>

            {/* Shared Knowledge Graph Entity Bridges */}
            {sharedConnections.length > 0 && (
              <div className="pt-3 border-t border-blue-200/60 dark:border-blue-800/40 space-y-2.5">
                <div className="flex items-center gap-2 text-[12px] font-bold uppercase tracking-wider text-blue-800 dark:text-blue-300">
                  <Network className="w-3.5 h-3.5" />
                  <span>Shared Knowledge Graph Bridges ({sharedConnections.length})</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                  {sharedConnections.slice(0, 6).map((conn) => (
                    <div
                      key={`${conn.entity_type}-${conn.entity}`}
                      className="rounded-xl bg-white/90 dark:bg-[#0E172A]/90 border border-blue-100 dark:border-slate-700/80 p-3 text-[12px] space-y-1 shadow-xs"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-gray-900 dark:text-white truncate">{conn.entity}</span>
                        <span className="px-2 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 text-[10px] font-mono uppercase shrink-0">
                          {conn.entity_type}
                        </span>
                      </div>
                      <p className="text-[11px] text-gray-500 dark:text-slate-400">
                        Connects {conn.paper_ids.length} papers via <span className="font-mono text-blue-600 dark:text-blue-400">{conn.relations.join(', ')}</span>
                      </p>
                      <p className="text-[11px] text-gray-600 dark:text-slate-300 line-clamp-2">
                        {conn.paper_titles.join(' · ')}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* ── STRUCTURED COMPARISON TABLE ── */}
        <div className="bg-white dark:bg-[#111D35] rounded-2xl border border-gray-200 dark:border-white/[0.06] shadow-sm flex-1 overflow-hidden flex flex-col">
          <div className="overflow-auto flex-1 relative">
            <table className="w-full text-left border-collapse min-w-max">
              <thead className="sticky top-0 z-20 bg-white dark:bg-[#111D35] shadow-[0_1px_0_0_var(--border,#e5e7eb)]">
                <tr>
                  <th className="p-4 sm:p-5 w-48 min-w-[200px] text-[12px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400 sticky left-0 z-30 bg-white dark:bg-[#111D35] border-r border-gray-100 dark:border-white/[0.04] shadow-[1px_0_0_0_var(--border,#e5e7eb)]">
                    Evaluation Aspect
                  </th>
                  {selectedPapers.map((paper, idx) => (
                    <th key={paper.id} className="p-4 sm:p-5 w-72 min-w-[280px] max-w-[320px] text-[14px] font-bold text-gray-900 dark:text-white border-l border-gray-200 dark:border-white/[0.06] align-top relative bg-white dark:bg-[#111D35] group">
                      <div className="flex flex-col h-full justify-between gap-3">
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <div className={`w-3 h-3 rounded-full ${['bg-blue-500', 'bg-emerald-500', 'bg-purple-500', 'bg-amber-500', 'bg-pink-500', 'bg-cyan-500', 'bg-rose-500'][idx % 7]}`} />
                            <span className="text-[10px] font-mono font-bold text-blue-600 dark:text-blue-400 uppercase bg-blue-50 dark:bg-blue-950/60 px-2 py-0.5 rounded">
                              {paper.venue || paper.source || 'Paper'}
                            </span>
                          </div>
                          {selectedPapers.length > 2 && (
                            <button
                              onClick={() => toggleComparisonPaper(paper.id)}
                              className="text-gray-400 dark:text-gray-500 hover:text-red-600 p-1"
                              title="Remove from comparison"
                            >
                              <X className="w-4 h-4" />
                            </button>
                          )}
                        </div>
                        <div>
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedPaperId(paper.id);
                              setActivePage('details');
                            }}
                            className="text-left leading-snug line-clamp-2 text-[14px] hover:text-blue-600 dark:hover:text-blue-400 transition-colors"
                          >
                            {paper.title}
                          </button>
                          <p className="text-[12px] font-normal text-gray-500 dark:text-gray-400 mt-1">
                            {paper.authors[0] ? `${paper.authors[0]}${paper.authors.length > 1 ? ' et al.' : ''}` : 'Author unavailable'}
                          </p>
                        </div>
                        <button
                          onClick={() => setBaselineId(baselineId === paper.id ? null : paper.id)}
                          className={`self-start text-[11px] font-medium px-2 py-1 rounded border transition-colors ${baselineId === paper.id ? 'bg-blue-50 dark:bg-blue-950/60 border-blue-200 dark:border-blue-700 text-blue-700 dark:text-blue-300' : 'bg-transparent border-gray-200 dark:border-white/[0.06] text-gray-500 dark:text-gray-400 hover:bg-gray-50 dark:hover:bg-white/[0.04]'}`}
                        >
                          {baselineId === paper.id ? '★ Baseline' : 'Set as baseline'}
                        </button>
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border,#f3f4f6)] text-[13px] text-gray-700 dark:text-gray-200 relative z-0">
                {aspects.filter(a => !showDiffOnly || hasDifferencesInRow(a.key)).map(aspect => (
                  <tr key={aspect.key} className="hover:bg-gray-50 dark:hover:bg-white/[0.04] transition-colors group/row">
                    <td className="p-4 sm:p-5 font-bold text-gray-900 dark:text-white bg-white dark:bg-[#111D35] border-r border-gray-100 dark:border-white/[0.04] text-[12px] uppercase tracking-wider sticky left-0 z-10 shadow-[1px_0_0_0_var(--border,#e5e7eb)]">
                      <div className="flex flex-col gap-1">
                        <span className="text-[9px] text-gray-400 dark:text-gray-500 font-mono">{aspect.group}</span>
                        <span>{aspect.label}</span>
                      </div>
                    </td>
                    {selectedPapers.map(paper => {
                      const val = getCellValue(paper.id, aspect.key);
                      const isDiff = isDifferentFromBaseline(paper.id, aspect.key);

                      return (
                        <td key={paper.id} className={`p-4 sm:p-5 border-l border-gray-100 dark:border-white/[0.04] leading-relaxed font-sans relative group/cell ${isDiff ? 'bg-amber-50/30 dark:bg-amber-900/10' : ''}`}>
                          <div className="flex flex-col gap-2">
                            <span>{val}</span>
                            <button
                              type="button"
                              onClick={() => {
                                setSearchQuery(`Explain the "${aspect.label}" of "${paper.title}" in simple, intuitive terms grounded in indexed excerpts.`);
                                setActivePage('chat');
                              }}
                              className="hidden group-hover/cell:flex items-center gap-1 text-[11px] font-medium text-blue-600 bg-blue-50 dark:bg-blue-950/80 dark:text-blue-300 px-2 py-1 rounded w-fit mt-1 absolute bottom-2 right-2 shadow-sm"
                            >
                              <Sparkles className="w-3 h-3" />
                              Explain simply
                            </button>
                          </div>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* ── SUPPORTING RAG PASSAGES ── */}
        {citations.length > 0 && (
          <div className="bg-white dark:bg-[#111D35] rounded-2xl p-6 border border-gray-200 dark:border-white/[0.06] shadow-sm space-y-3 shrink-0">
            <h2 className="text-[14px] font-bold text-gray-900 dark:text-white flex items-center gap-2">
              <BookOpen className="w-4 h-4 text-blue-600" />
              Supporting RAG Evidence ({citations.length})
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {citations.map((cit) => (
                <div
                  key={`${cit.index}-${cit.chunk_id}`}
                  className="rounded-xl bg-gray-50 dark:bg-white/[0.03] border border-gray-200 dark:border-white/[0.06] p-3.5 text-[12px] space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-blue-700 dark:text-blue-300">
                      [S{cit.index}] {cit.title}
                    </span>
                    {cit.page !== null && cit.page !== undefined && (
                      <span className="text-[10px] font-mono text-gray-500 dark:text-gray-400">p.{cit.page}</span>
                    )}
                  </div>
                  <p className="text-gray-600 dark:text-gray-300 leading-relaxed line-clamp-3">
                    {cit.supporting_passage}
                  </p>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
