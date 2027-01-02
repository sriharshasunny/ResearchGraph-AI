import { useGeminiConsent } from '../../context/feedbackStore';
import React, { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useApp } from '../../context/AppContext';
import { useAuth } from '../../context/AuthContext';
import { comparePapers, saveWorkflowDeliverable, type CompareResponse, type RagCitation } from '../../services/api';
import {
  AlertTriangle, ArrowLeft, BookOpen, CheckCircle2, Download, GitCompare, LoaderCircle,
  MessageSquare, Network, Plus, RefreshCw, Search, Sparkles, X,
} from 'lucide-react';
import {
  areSamePaper, BACKEND_DUPLICATE_MESSAGE, buildComparisonCacheKey, citationsForPaper,
  COMPARISON_ASPECTS, DUPLICATE_SELECTION_MESSAGE, escapeMarkdownCell,
  formatCompareApiError, getInitialComparisonSelection, hasDuplicatePaperIdentities,
  isObviousImageAsset, resolveExplicitComparisonSelection, SELECT_ONE_MORE_MESSAGE,
} from './compareUtils';

const comparisonCache = new Map<string, CompareResponse>();

export const ComparePage: React.FC = () => {
  const {
    comparisonPaperIds, setComparisonPaperIds, allPapers, activeWorkspace, activeWorkspacePapers,
    setActivePage, openPaperChat, setSelectedPaperId,
  } = useApp();
  const allowGemini = useGeminiConsent();
  const { user } = useAuth();
  const [isAddOpen, setIsAddOpen] = useState(false);
  const [addSearchQuery, setAddSearchQuery] = useState('');
  const [showDiffOnly, setShowDiffOnly] = useState(false);
  const [baselineId, setBaselineId] = useState<string | null>(null);
  const [focusDraft, setFocusDraft] = useState('');
  const [appliedFocus, setAppliedFocus] = useState('');
  const [compareResult, setCompareResult] = useState<CompareResponse | null>(null);
  const [resultCacheKey, setResultCacheKey] = useState('');
  const [retrievalLoading, setRetrievalLoading] = useState(false);
  const [retrievalError, setRetrievalError] = useState<string | null>(null);
  const [synthesisLoading, setSynthesisLoading] = useState(false);
  const [synthesisError, setSynthesisError] = useState<string | null>(null);
  const [inspectedCitation, setInspectedCitation] = useState<RagCitation | null>(null);
  const [saveCmpNotice, setSaveCmpNotice] = useState<string | null>(null);
  const [selectionNotice, setSelectionNotice] = useState<string | null>(null);
  const initializedWorkspaceRef = useRef<string | null>(null);
  const evidenceAbort = useRef<AbortController | null>(null);
  const evidenceRequestKey = useRef('');
  const synthesisAbort = useRef<AbortController | null>(null);
  const retrievalSequence = useRef(0);

  const workspaceKey = activeWorkspace.id || 'no-workspace';

  // Initialize default selections once per workspace when entering Compare with no explicit selection.
  // Never restore defaults after the user manually removes papers.
  useEffect(() => {
    if (initializedWorkspaceRef.current === workspaceKey) return;
    initializedWorkspaceRef.current = workspaceKey;
    if (comparisonPaperIds.length > 0) {
      const { papers: deduped, duplicateCount } = resolveExplicitComparisonSelection(comparisonPaperIds, allPapers);
      if (duplicateCount > 0) {
        setComparisonPaperIds(deduped.map(paper => paper.id));
        setSelectionNotice(DUPLICATE_SELECTION_MESSAGE);
      }
      return;
    }
    const defaults = getInitialComparisonSelection(activeWorkspacePapers, allPapers);
    if (defaults.length > 0) {
      setComparisonPaperIds(defaults);
    }
  }, [activeWorkspacePapers, allPapers, comparisonPaperIds, setComparisonPaperIds, workspaceKey]);

  const { papers: selectedPapers, duplicateCount: staleDuplicateCount } = useMemo(
    () => resolveExplicitComparisonSelection(comparisonPaperIds, allPapers),
    [allPapers, comparisonPaperIds],
  );
  const hasDuplicateSelection = staleDuplicateCount > 0 || hasDuplicatePaperIdentities(selectedPapers);
  const selectedIdsKey = selectedPapers.map(paper => paper.id).join('|');

  // Safely normalize stale persisted duplicate selections without replacing distinct choices.
  useEffect(() => {
    if (staleDuplicateCount > 0) {
      setComparisonPaperIds(selectedPapers.map(paper => paper.id));
      setSelectionNotice(DUPLICATE_SELECTION_MESSAGE);
    }
  }, [selectedPapers, setComparisonPaperIds, staleDuplicateCount]);

  const handleRemovePaper = useCallback((paperId: string) => {
    const target = allPapers.find(paper => paper.id === paperId);
    const nextIds = comparisonPaperIds.filter(id => {
      if (id === paperId) return false;
      if (!target) return true;
      const item = allPapers.find(paper => paper.id === id);
      return !(item && areSamePaper(item, target));
    });
    setComparisonPaperIds(nextIds);
    setBaselineId(prev => (prev === paperId ? null : prev));
    setSelectionNotice(null);
    setRetrievalError(null);
  }, [allPapers, comparisonPaperIds, setComparisonPaperIds]);

  const handleAddPaper = useCallback((paperId: string) => {
    const candidate = allPapers.find(paper => paper.id === paperId);
    if (!candidate || isObviousImageAsset(candidate)) return;
    if (selectedPapers.some(existing => areSamePaper(existing, candidate))) {
      setSelectionNotice(DUPLICATE_SELECTION_MESSAGE);
      return;
    }
    if (selectedPapers.length >= 10) {
      setSelectionNotice('You can compare up to 10 unique papers at a time. Remove a paper to add another.');
      return;
    }
    setComparisonPaperIds([...selectedPapers.map(paper => paper.id), candidate.id]);
    setSelectionNotice(null);
    setRetrievalError(null);
  }, [allPapers, selectedPapers, setComparisonPaperIds]);
  const cacheKey = buildComparisonCacheKey(user?.id, workspaceKey, selectedPapers.map(paper => paper.id), appliedFocus);
  const activeWorkspaceId = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(activeWorkspace.id)
    && activeWorkspace.isBackendSynced ? activeWorkspace.id : undefined;

  const requestEvidence = useCallback(async (force = false) => {
    const paperIds = selectedIdsKey ? selectedIdsKey.split('|') : [];
    if (paperIds.length < 2) return;
    if (hasDuplicateSelection) {
      setRetrievalError(BACKEND_DUPLICATE_MESSAGE);
      return;
    }
    const requestKey = buildComparisonCacheKey(user?.id, workspaceKey, paperIds, appliedFocus);
    if (!force && evidenceRequestKey.current === requestKey && evidenceAbort.current && !evidenceAbort.current.signal.aborted) return;
    if (!force) {
      const cached = comparisonCache.get(requestKey);
      if (cached) {
        setCompareResult(cached);
        setResultCacheKey(requestKey);
        setRetrievalError(null);
        setRetrievalLoading(false);
        return;
      }
    } else {
      comparisonCache.delete(requestKey);
    }

    evidenceAbort.current?.abort();
    synthesisAbort.current?.abort();
    const sequence = ++retrievalSequence.current;
    const controller = new AbortController();
    evidenceAbort.current = controller;
    evidenceRequestKey.current = requestKey;
    setRetrievalLoading(true);
    setRetrievalError(null);
    setSynthesisError(null);
    setSynthesisLoading(false);
    try {
      const result = await comparePapers(paperIds, {
        workspaceId: activeWorkspaceId,
        focusQuestion: appliedFocus || undefined,
        includeSynthesis: false,
      }, controller.signal);
      if (!controller.signal.aborted && sequence === retrievalSequence.current) {
        comparisonCache.set(requestKey, result);
        setCompareResult(result);
        setResultCacheKey(requestKey);
      }
    } catch (error) {
      if (!controller.signal.aborted && sequence === retrievalSequence.current) {
        setRetrievalError(formatCompareApiError(error));
      }
    } finally {
      if (!controller.signal.aborted && sequence === retrievalSequence.current) {
        setRetrievalLoading(false);
        evidenceRequestKey.current = '';
      }
    }
  }, [activeWorkspaceId, appliedFocus, hasDuplicateSelection, selectedIdsKey, user?.id, workspaceKey]);

  useEffect(() => {
    if (selectedPapers.length < 2) {
      evidenceAbort.current?.abort();
      setCompareResult(null);
      setResultCacheKey('');
      setRetrievalLoading(false);
      setRetrievalError(null);
      return;
    }
    void requestEvidence();
    return () => {
      evidenceAbort.current?.abort();
      synthesisAbort.current?.abort();
    };
  }, [cacheKey, requestEvidence, selectedPapers.length]);

  const activeCompareResult = resultCacheKey === cacheKey ? compareResult : null;
  const profilesById = useMemo(() => new Map((activeCompareResult?.papers || []).map(profile => [profile.paper_id, profile])), [activeCompareResult]);
  const citations = activeCompareResult?.citations || [];
  const sharedConnections = activeCompareResult?.shared_connections || [];

  const getCellValue = (paperId: string, aspectKey: string) =>
    activeCompareResult?.matrix?.[paperId]?.[aspectKey] || 'Not reported in the selected source';

  const isDifferentFromBaseline = (paperId: string, aspectKey: string) =>
    Boolean(baselineId && paperId !== baselineId && getCellValue(paperId, aspectKey) !== getCellValue(baselineId, aspectKey));

  const hasDifferencesInRow = (aspectKey: string) =>
    new Set(selectedPapers.map(paper => getCellValue(paper.id, aspectKey))).size > 1;

  const synthesize = async () => {
    if (selectedPapers.length < 2 || synthesisLoading) return;
    const hasPrivatePapers = selectedPapers.some(p => p.accessType === 'private_upload' || p.assetId);
    if (hasPrivatePapers && !(await allowGemini('Send private paper excerpts to Gemini for this request?'))) return;
    synthesisAbort.current?.abort();
    const controller = new AbortController();
    synthesisAbort.current = controller;
    const requestKey = cacheKey;
    setSynthesisLoading(true);
    setSynthesisError(null);
    try {
      const result = await comparePapers(selectedPapers.map(paper => paper.id), {
        workspaceId: activeWorkspaceId,
        focusQuestion: appliedFocus || undefined,
        includeSynthesis: true,
        allowPrivateAi: hasPrivatePapers,
      }, controller.signal);
      if (!controller.signal.aborted && requestKey === cacheKey) {
        comparisonCache.set(requestKey, result);
        setCompareResult(result);
        setResultCacheKey(requestKey);
        if (result.synthesis_status !== 'complete') setSynthesisError('AI synthesis is unavailable. Retrieved evidence and the full comparison remain ready.');
      }
    } catch (error) {
      if (!controller.signal.aborted) setSynthesisError(formatCompareApiError(error));
    } finally {
      if (!controller.signal.aborted) setSynthesisLoading(false);
    }
  };

  const handleAskAIAboutComparison = () => {
    const paperTitles = selectedPapers.map(paper => `"${paper.title}"`).join(' vs ');
    void openPaperChat(`Generate a structured comparative synthesis between ${paperTitles}. Analyze their architectural differences, empirical trade-offs, shared Knowledge Graph concepts, and which to use for specific research workflows.`, selectedPapers.map(paper => paper.id));
  };

  const handleExportComparison = () => {
    const header = `| Aspect | ${selectedPapers.map(paper => escapeMarkdownCell(paper.title)).join(' | ')} |`;
    const divider = `|---|${selectedPapers.map(() => '---').join('|')}|`;
    const body = COMPARISON_ASPECTS.map(aspect =>
      `| ${aspect.label} | ${selectedPapers.map(paper => escapeMarkdownCell(getCellValue(paper.id, aspect.key))).join(' | ')} |`,
    ).join('\n');
    const evidence = citations.length
      ? `\n\n## Supporting RAG Evidence\n${citations.map(citation => `\n### [S${citation.index}] ${citation.title}${citation.page ? ` · page ${citation.page}` : citation.section ? ` · ${citation.section}` : ''}\n\n${citation.supporting_passage}`).join('\n')}`
      : '';
    const markdown = `# ResearchGraph AI — Paper Comparison\n\n${header}\n${divider}\n${body}${evidence}\n`;
    const url = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown;charset=utf-8' }));
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `ResearchGraph-Comparison-${new Date().toISOString().slice(0, 10)}.md`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const candidatePapersToAdd = allPapers
    .filter(paper => {
      if (isObviousImageAsset(paper)) return false;
      if (!addSearchQuery.trim()) return true;
      const query = addSearchQuery.toLowerCase();
      return (
        paper.title.toLowerCase().includes(query)
        || paper.authors.some(author => author.toLowerCase().includes(query))
        || (paper.doi || '').toLowerCase().includes(query)
      );
    })
    .map(paper => ({
      paper,
      alreadySelected: selectedPapers.some(selected => areSamePaper(selected, paper)),
      exactMatch: selectedPapers.some(selected => selected.id === paper.id),
    }));

  const visibleAspects = COMPARISON_ASPECTS.filter(aspect => !showDiffOnly || hasDifferencesInRow(aspect.key));
  const synthesis = activeCompareResult?.synthesis;

  return (
    <div className="relative flex h-full min-h-[calc(100vh-64px)] flex-col overflow-x-hidden bg-transparent px-4 py-6 pb-24 sm:px-6 lg:px-8">
      <div className="mx-auto flex w-full max-w-[1740px] flex-1 flex-col gap-6">
        <header className="rg-glass-elevated shrink-0 space-y-4 rounded-2xl p-6">
          <div className="flex flex-col justify-between gap-4 xl:flex-row xl:items-start">
            <div className="flex items-start gap-3">
              <button onClick={() => setActivePage('dashboard')} className="rounded-xl p-2 text-gray-500 hover:bg-gray-100 dark:hover:bg-white/[0.04]" title="Return to Home"><ArrowLeft className="h-4 w-4" /></button>
              <div>
                <h1 className="flex items-center gap-2 text-xl font-bold tracking-tight text-gray-900 dark:text-white sm:text-2xl"><GitCompare className="h-5 w-5 text-blue-600" />Compare Papers</h1>
                <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">Evidence and verified graph connections load first. AI synthesis is optional.</p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label className="mr-2 flex cursor-pointer items-center gap-2 text-sm text-gray-700 dark:text-gray-200">
                <input type="checkbox" checked={showDiffOnly} onChange={event => setShowDiffOnly(event.target.checked)} className="rounded text-blue-600" />Show differences only
              </label>
              <button onClick={() => void requestEvidence(true)} disabled={retrievalLoading || selectedPapers.length < 2} className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm font-semibold text-gray-700 disabled:opacity-50 dark:border-white/10 dark:bg-[#111D35] dark:text-gray-200">
                <RefreshCw className={`h-4 w-4 ${retrievalLoading ? 'animate-spin' : ''}`} />Refresh evidence
              </button>
              <button onClick={() => setIsAddOpen(open => !open)} className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm font-semibold dark:border-white/10 dark:bg-[#111D35]"><Plus className="h-4 w-4" />Add paper ({selectedPapers.length}/10)</button>
              <button onClick={handleExportComparison} disabled={!activeCompareResult} className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm font-semibold disabled:opacity-50 dark:border-white/10 dark:bg-[#111D35]"><Download className="h-4 w-4" />Export .md</button>
              <button
                onClick={() => {
                  if (!activeCompareResult) return;
                  void saveWorkflowDeliverable({
                    workflow_type: 'paper_comparison',
                    title: `Comparison: ${selectedPapers.map(paper => paper.title).join(' vs ')}`.slice(0, 200),
                    question: appliedFocus || 'Multi-paper structured comparison',
                    status: activeCompareResult.answer_type === 'insufficient_context' ? 'insufficient_evidence' : 'completed',
                    workspace_id: activeWorkspaceId,
                    paper_ids: selectedPapers.map(paper => paper.id),
                    output_payload: activeCompareResult as unknown as Record<string, unknown>,
                    citations: activeCompareResult.citations,
                  }).then(() => setSaveCmpNotice('Saved comparison deliverable to workspace cloud.'))
                    .catch(error => setSaveCmpNotice(error instanceof Error ? error.message : 'Could not save deliverable.'));
                }}
                disabled={!activeCompareResult}
                className="inline-flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm font-semibold text-emerald-800 disabled:opacity-50 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200"
              ><CheckCircle2 className="h-4 w-4" />Save deliverable</button>
            </div>
          </div>
          {saveCmpNotice && <p role="status" className="text-sm text-emerald-700 dark:text-emerald-300">{saveCmpNotice}</p>}

          <form onSubmit={event => { event.preventDefault(); setAppliedFocus(focusDraft.trim()); }} className="flex flex-col gap-2 border-t border-gray-200/70 pt-4 sm:flex-row dark:border-white/10">
            <div className="relative flex-1"><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" /><input value={focusDraft} onChange={event => setFocusDraft(event.target.value)} placeholder="Optional evidence retrieval focus" className="w-full rounded-xl border border-gray-200 bg-white py-2 pl-9 pr-3 text-sm dark:border-white/10 dark:bg-white/[0.04]" /></div>
            <button type="submit" disabled={retrievalLoading || selectedPapers.length < 2} className="rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Apply focus</button>
          </form>

          {selectionNotice && (
            <div role="alert" className="flex items-start justify-between gap-3 rounded-xl border border-amber-300/70 bg-amber-50/90 px-4 py-2.5 text-sm text-amber-900 dark:border-amber-700/60 dark:bg-amber-950/50 dark:text-amber-200">
              <span className="flex items-center gap-2"><AlertTriangle className="h-4 w-4 shrink-0" />{selectionNotice}</span>
              <button type="button" onClick={() => setSelectionNotice(null)} className="rounded p-0.5 hover:bg-amber-200/60 dark:hover:bg-amber-900/60" aria-label="Dismiss selection notice"><X className="h-3.5 w-3.5" /></button>
            </div>
          )}

          {selectedPapers.length > 0 && (
            <div className="space-y-2 border-t border-gray-200/70 pt-4 dark:border-white/10" aria-label="Selected papers for comparison">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                  Selected papers ({selectedPapers.length}/10 unique)
                </p>
                <button
                  type="button"
                  onClick={() => { setComparisonPaperIds([]); setBaselineId(null); setSelectionNotice(null); setRetrievalError(null); }}
                  className="text-xs font-medium text-gray-500 hover:text-rose-600 dark:text-gray-400 dark:hover:text-rose-400"
                >
                  Clear all
                </button>
              </div>
              <div className="flex flex-wrap gap-2">
                {selectedPapers.map(paper => (
                  <span
                    key={paper.id}
                    className="inline-flex max-w-full items-center gap-2 rounded-xl border border-blue-200 bg-blue-50/80 px-3 py-1.5 text-xs font-medium text-blue-950 dark:border-blue-800/60 dark:bg-blue-950/40 dark:text-blue-100"
                  >
                    <span className="truncate max-w-[320px]" title={paper.title}>{paper.title}</span>
                    <button
                      type="button"
                      onClick={() => handleRemovePaper(paper.id)}
                      className="shrink-0 rounded-full p-0.5 text-blue-700 hover:bg-rose-100 hover:text-rose-700 dark:text-blue-300 dark:hover:bg-rose-900/50 dark:hover:text-rose-200"
                      aria-label={`Remove ${paper.title} from comparison`}
                      title="Remove paper from comparison"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </span>
                ))}
              </div>
            </div>
          )}

          {isAddOpen && (
            <div className="space-y-3 border-t border-gray-200/70 pt-4 dark:border-white/10">
              <div className="relative max-w-lg"><Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" /><input value={addSearchQuery} onChange={event => setAddSearchQuery(event.target.value)} placeholder="Filter workspace papers to add" className="w-full rounded-lg border border-gray-200 bg-white py-2 pl-9 pr-3 text-sm dark:border-white/10 dark:bg-white/[0.04]" /></div>
              <div className="flex flex-wrap gap-2">
                {candidatePapersToAdd.map(({ paper, alreadySelected, exactMatch }) => (
                  <button
                    key={paper.id}
                    type="button"
                    disabled={alreadySelected}
                    onClick={() => handleAddPaper(paper.id)}
                    title={alreadySelected ? DUPLICATE_SELECTION_MESSAGE : `Add ${paper.title} to comparison`}
                    className={
                      alreadySelected
                        ? 'cursor-not-allowed rounded-lg border border-gray-200/70 bg-gray-100 px-3 py-1.5 text-left text-xs text-gray-400 dark:border-white/5 dark:bg-white/[0.03] dark:text-gray-500'
                        : 'rounded-lg border border-gray-200 px-3 py-1.5 text-left text-xs hover:border-blue-400 dark:border-white/10'
                    }
                  >
                    {alreadySelected ? `✓ ${paper.title} (${exactMatch ? 'already selected' : 'duplicate identifier'})` : `+ ${paper.title}`}
                  </button>
                ))}
                {!candidatePapersToAdd.length && <span className="text-sm text-gray-500">No eligible papers found.</span>}
              </div>
            </div>
          )}
        </header>

        {selectedPapers.length === 0 ? (
          <div className="rg-glass flex flex-col items-center justify-center gap-4 rounded-2xl p-10 text-center text-gray-600 dark:text-gray-300">
            <GitCompare className="h-8 w-8 text-blue-500/70" />
            <div>
              <p className="font-semibold text-gray-900 dark:text-white">No papers selected for comparison.</p>
              <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">Add at least two unique research papers to compare using RAG and Knowledge Graph. Standalone image assets are excluded.</p>
            </div>
            <button
              type="button"
              onClick={() => setIsAddOpen(true)}
              className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
            >
              <Plus className="h-4 w-4" />Add paper
            </button>
          </div>
        ) : selectedPapers.length === 1 ? (
          <div className="rg-glass flex flex-col items-center justify-center gap-4 rounded-2xl p-10 text-center text-gray-600 dark:text-gray-300">
            <GitCompare className="h-8 w-8 text-blue-500/70" />
            <div>
              <p className="font-semibold text-gray-900 dark:text-white">{SELECT_ONE_MORE_MESSAGE}</p>
              <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">Choose a different research paper to run RAG and Knowledge Graph comparison.</p>
            </div>
            <button
              type="button"
              onClick={() => setIsAddOpen(true)}
              className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
            >
              <Plus className="h-4 w-4" />Add paper
            </button>
          </div>
        ) : (
          <>
            <section className="rg-glass shrink-0 space-y-4 rounded-2xl p-5 sm:p-6">
              <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
                <div>
                  <h2 className="flex items-center gap-2 text-base font-bold text-gray-900 dark:text-white"><Network className="h-4 w-4 text-blue-600" />Retrieval and synthesis status</h2>
                  <p className="mt-1 text-xs text-gray-500">Evidence retrieval and AI synthesis run independently.</p>
                </div>
                <div className="flex flex-wrap gap-2 text-xs">
                  <span className={`rounded-full px-3 py-1.5 ${retrievalLoading ? 'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-200' : activeCompareResult ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200' : 'bg-gray-100 text-gray-600 dark:bg-white/10 dark:text-gray-300'}`}>{retrievalLoading ? 'Retrieving metadata, passages, and graph' : activeCompareResult ? `${citations.length} passages · ${activeCompareResult.graph_evidence.length} graph triples` : 'Retrieval pending'}</span>
                  <span className={`rounded-full px-3 py-1.5 ${synthesisLoading ? 'bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-200' : synthesis ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200' : 'bg-gray-100 text-gray-600 dark:bg-white/10 dark:text-gray-300'}`}>{synthesisLoading ? 'Generating AI synthesis' : synthesis ? 'AI synthesis ready' : 'AI synthesis not requested'}</span>
                </div>
              </div>
              {retrievalError && <p role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200">{retrievalError}</p>}
              <div className="grid gap-3 md:grid-cols-3">
                <SummaryCard title="Recommendation" value={synthesis?.recommendation || activeCompareResult?.summary?.recommendation || 'Indexed evidence is ready. Generate an optional AI synthesis for a cross-paper recommendation.'} />
                <SummaryCard title="Verified graph connections" value={activeCompareResult?.summary?.connections_narrative || 'No shared graph connections were verified for the selected papers.'} icon={<Network className="h-4 w-4 text-blue-600" />} />
                <div className="rounded-xl border border-gray-200 bg-white/70 p-4 dark:border-white/10 dark:bg-[#111D35]/70">
                  <p className="mb-2 flex items-center gap-2 text-sm font-bold text-gray-900 dark:text-white"><AlertTriangle className="h-4 w-4 text-amber-500" />Comparability &amp; conflicts</p>
                  <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-gray-700 dark:text-gray-200">{synthesis?.key_conflicts || activeCompareResult?.summary?.key_conflicts || 'No comparison conclusion is available yet.'}</p>
                  {(activeCompareResult?.contradictions || []).map((item, index) => <p key={`${item.paper_a_id}-${item.paper_b_id}-${index}`} className="mt-3 border-t border-gray-200 pt-3 text-xs leading-relaxed dark:border-white/10"><strong className="uppercase">{item.status.replace(/_/g, ' ')}</strong><br />{item.explanation}<br />{item.paper_a_title}: {item.paper_a_claim}{item.paper_a_citation ? ` [${item.paper_a_citation}]` : ''}<br />{item.paper_b_title}: {item.paper_b_claim}{item.paper_b_citation ? ` [${item.paper_b_citation}]` : ''}</p>)}
                </div>
              </div>
              {synthesisError && <p role="alert" className="text-sm text-amber-700 dark:text-amber-300">{synthesisError}</p>}
              <div className="flex flex-wrap gap-2">
                <button onClick={() => void synthesize()} disabled={!activeCompareResult || synthesisLoading} className="inline-flex items-center gap-2 rounded-xl bg-violet-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"><Sparkles className="h-4 w-4" />{synthesis ? 'Refresh AI synthesis' : 'Generate AI synthesis'}{synthesisLoading && <LoaderCircle className="h-4 w-4 animate-spin" />}</button>
                <button onClick={() => setActivePage('graph')} className="inline-flex items-center gap-2 rounded-xl border border-blue-200 bg-white px-4 py-2 text-sm font-semibold text-blue-800 dark:border-blue-900 dark:bg-[#111D35] dark:text-blue-200"><Network className="h-4 w-4" />Open knowledge graph</button>
                <button onClick={handleAskAIAboutComparison} className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-white px-4 py-2 text-sm font-semibold dark:border-white/10 dark:bg-[#111D35]"><MessageSquare className="h-4 w-4" />Ask AI in chat</button>
              </div>
            </section>

            {sharedConnections.length > 0 && (() => {
              const technicalBridges = activeCompareResult?.shared_technical_connections
                ?? sharedConnections.filter(c => c.entity_type !== 'Concept');
              const conceptualBridges = activeCompareResult?.shared_concepts
                ?? sharedConnections.filter(c => c.entity_type === 'Concept');
              const renderBridge = (connection: typeof sharedConnections[number]) => (
                <article key={`${connection.entity_type}-${connection.entity}`} className="rounded-xl border border-blue-100 bg-white/80 p-4 dark:border-white/10 dark:bg-[#111D35]/80">
                  <h3 className="break-words font-semibold text-gray-900 dark:text-white">{connection.entity} <span className="font-mono text-xs uppercase text-blue-600">{connection.entity_type}</span></h3>
                  <p className="mt-2 whitespace-pre-wrap break-words text-xs leading-relaxed text-gray-600 dark:text-gray-300">Connects {connection.paper_titles.join(' · ')} via {connection.relations.join(', ')}</p>
                  {connection.evidences.map((evidence, index) => <p key={index} className="mt-2 whitespace-pre-wrap break-words border-t border-gray-100 pt-2 text-xs text-gray-600 dark:border-white/10 dark:text-gray-300">{evidence}</p>)}
                </article>
              );
              return (
                <section className="rg-glass shrink-0 space-y-4 rounded-2xl p-5">
                  <h2 className="flex items-center gap-2 text-sm font-bold text-gray-900 dark:text-white"><Network className="h-4 w-4 text-blue-600" />Verified shared Knowledge Graph connections</h2>
                  {technicalBridges.length > 0 && (
                    <div className="space-y-2">
                      <p className="text-xs font-bold uppercase tracking-wider text-blue-700 dark:text-sky-300">Shared technical &amp; methodological bridges ({technicalBridges.length})</p>
                      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{technicalBridges.map(renderBridge)}</div>
                    </div>
                  )}
                  {conceptualBridges.length > 0 && (
                    <div className="space-y-2">
                      <p className="text-xs font-bold uppercase tracking-wider text-violet-700 dark:text-violet-300">Shared conceptual themes ({conceptualBridges.length})</p>
                      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{conceptualBridges.map(renderBridge)}</div>
                    </div>
                  )}
                </section>
              );
            })()}

            <section className="rg-glass-elevated flex min-h-[420px] flex-1 flex-col overflow-hidden rounded-2xl">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-200 p-4 dark:border-white/10">
                <h2 className="flex items-center gap-2 font-bold text-gray-900 dark:text-white"><BookOpen className="h-4 w-4 text-blue-600" />Full-content comparison matrix</h2>
                <p className="text-xs text-gray-500">Scroll horizontally to compare all columns. Rows expand to fit their evidence.</p>
              </div>
              <div className="flex-1 overflow-auto">
                <table className="w-full min-w-max border-collapse text-left">
                  <thead>
                    <tr>
                      <th className="sticky left-0 top-0 z-40 w-[240px] min-w-[240px] border-b border-r border-gray-200 bg-slate-50 p-4 text-xs font-bold uppercase tracking-wide text-gray-600 dark:border-white/10 dark:bg-slate-900 dark:text-gray-300">Evaluation aspect</th>
                      {selectedPapers.map((paper, index) => {
                        const profile = profilesById.get(paper.id);
                        const authors = profile?.authors?.length ? profile.authors : paper.authors;
                        return <th key={paper.id} className={`sticky top-0 z-30 w-[400px] min-w-[380px] max-w-[440px] border-b border-l border-gray-200 bg-white p-5 align-top dark:border-white/10 dark:bg-[#111D35] ${['border-t-blue-500', 'border-t-emerald-500', 'border-t-violet-500', 'border-t-amber-500'][index % 4]} border-t-4`}>
                          <div className="space-y-3">
                            <div className="flex items-start justify-between gap-3">
                              <button onClick={() => { setSelectedPaperId(paper.id); setActivePage('details'); }} className="break-words text-left text-base font-bold leading-snug text-gray-900 hover:text-blue-600 dark:text-white dark:hover:text-blue-300">{profile?.title || paper.title}</button>
                              <button onClick={() => handleRemovePaper(paper.id)} className="shrink-0 rounded p-1 text-gray-400 hover:text-rose-600" aria-label={`Remove ${profile?.title || paper.title} from comparison`} title="Remove paper from comparison"><X className="h-4 w-4" /></button>
                            </div>
                            <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-gray-600 dark:text-gray-300">{authors.length ? authors.join(', ') : 'Authors not reported'}</p>
                            <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs text-gray-600 dark:text-gray-300">
                              <dt>Year</dt><dd className="break-words font-medium">{profile?.year ?? (paper.year || 'Not reported')}</dd>
                              <dt>Venue / archive</dt><dd className="break-words font-medium">{profile?.venue || paper.venue || paper.source || 'Not reported'}</dd>
                              <dt>DOI</dt><dd className="break-all font-medium">{profile?.doi || paper.doi || 'Not reported'}</dd>
      <dt>Source type</dt><dd className="break-words font-medium">{profile?.source_type || paper.source || 'Unknown'}{profile?.access_type ? ` · ${profile.access_type}` : ''}</dd>
                              <dt>Index</dt><dd className="font-medium">{profile?.vector_ready ? 'Indexed' : 'Not indexed'}</dd>
                              <dt>Graph</dt><dd className="font-medium">{profile?.graph_consistent ? 'Consistent' : 'Unavailable / stale'}</dd>
                            </dl>
                            <button onClick={() => setBaselineId(baselineId === paper.id ? null : paper.id)} className={`rounded-lg border px-2.5 py-1 text-xs font-semibold ${baselineId === paper.id ? 'border-blue-300 bg-blue-50 text-blue-800 dark:bg-blue-950 dark:text-blue-200' : 'border-gray-200 dark:border-white/10'}`}>{baselineId === paper.id ? '★ Baseline' : 'Set as baseline'}</button>
                          </div>
                        </th>;
                      })}
                    </tr>
                  </thead>
                  <tbody>
                    {visibleAspects.map((aspect, index) => {
                      const previous = visibleAspects[index - 1];
                      const startsGroup = !previous || previous.group !== aspect.group;
                      return <Fragment key={aspect.key}>
                        {startsGroup && <tr><th colSpan={selectedPapers.length + 1} className="sticky left-0 z-10 border-y border-gray-200 bg-slate-100 px-4 py-2 text-left text-[11px] font-bold uppercase tracking-widest text-slate-700 dark:border-white/10 dark:bg-slate-900 dark:text-slate-200">{aspect.group}</th></tr>}
                        <tr className="align-top">
                          <th className="sticky left-0 z-10 w-[240px] min-w-[240px] border-b border-r border-gray-200 bg-white p-4 text-sm font-semibold text-gray-900 dark:border-white/10 dark:bg-[#111D35] dark:text-white">{aspect.label}</th>
                          {selectedPapers.map(paper => {
                            const value = getCellValue(paper.id, aspect.key);
                            const indices = activeCompareResult?.cell_citations?.[paper.id]?.[aspect.key] || [];
                            const ownCitations = citationsForPaper(citations, paper.id, indices);
                            const differs = isDifferentFromBaseline(paper.id, aspect.key);
                            return <td key={paper.id} className={`w-[400px] min-w-[380px] max-w-[440px] border-b border-l border-gray-200 p-5 text-sm leading-relaxed dark:border-white/10 ${differs ? 'bg-amber-50/70 dark:bg-amber-950/20' : 'bg-white/70 dark:bg-[#0E172A]/40'}`}>
                              <p className={`whitespace-pre-wrap break-words ${value === 'Not reported in the selected source' ? 'italic text-gray-400 dark:text-gray-500' : 'text-gray-800 dark:text-gray-100'}`}>{retrievalLoading && !activeCompareResult ? <span className="block h-4 w-3/4 animate-pulse rounded bg-gray-200 dark:bg-white/10" /> : value}</p>
                              {ownCitations.length > 0 && <div className="mt-3 flex flex-wrap gap-1.5">{ownCitations.map(citation => <button key={citation.index} onClick={() => setInspectedCitation(citation)} className="rounded-md border border-blue-200 bg-blue-50 px-2 py-1 text-[11px] font-semibold text-blue-800 hover:bg-blue-100 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-200">[S{citation.index}]{citation.page ? ` · p.${citation.page}` : citation.section ? ` · ${citation.section}` : ''}</button>)}</div>}
                              {aspect.key === 'problem' && profilesById.get(paper.id)?.abstract_provenance && <p className="mt-2 text-[11px] text-gray-500">Verified PDF abstract{profilesById.get(paper.id)?.abstract_provenance?.page ? ` · page ${profilesById.get(paper.id)?.abstract_provenance?.page}` : ''}</p>}
                              {activeCompareResult && !retrievalLoading && ownCitations.length === 0 && value !== 'Not reported in the selected source' && aspect.key !== 'publication' && <p className="mt-2 text-[11px] text-gray-500">No retrieved passage citation is attached to this value.</p>}
                            </td>;
                          })}
                        </tr>
                      </Fragment>;
                    })}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="rg-glass shrink-0 space-y-4 rounded-2xl p-5 sm:p-6">
              <div className="flex flex-wrap items-baseline justify-between gap-2"><h2 className="flex items-center gap-2 text-base font-bold text-gray-900 dark:text-white"><BookOpen className="h-4 w-4 text-blue-600" />Supporting passages</h2><span className="text-xs text-gray-500">{citations.length} retrieved sources</span></div>
              {retrievalLoading && <CitationSkeleton />}
              {citations.length > 0 && <div className="grid gap-3 lg:grid-cols-2">{citations.map(citation => <article key={`${citation.paper_id}-${citation.chunk_id}`} className="rounded-xl border border-gray-200 bg-white/75 p-4 dark:border-white/10 dark:bg-[#111D35]/70">
                <button onClick={() => setInspectedCitation(citation)} className="mb-2 flex w-full flex-wrap items-baseline justify-between gap-2 text-left">
                  <span className="font-bold text-blue-800 dark:text-blue-200">[S{citation.index}] {citation.title}</span>
                  <span className="text-xs text-gray-500">{citation.page ? `Page ${citation.page}` : citation.section || 'Passage'}</span>
                </button>
                <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-gray-700 dark:text-gray-200">{citation.supporting_passage}</p>
              </article>)}</div>}
              {!retrievalLoading && !citations.length && <p className="text-sm text-gray-500">No RAG passages were retrieved for these selected papers.</p>}
            </section>
          </>
        )}
      </div>

      {inspectedCitation && <div className="fixed inset-0 z-50 bg-black/35" onClick={() => setInspectedCitation(null)}>
        <aside role="dialog" aria-modal="true" aria-label="Comparison evidence inspector" onClick={event => event.stopPropagation()} className="absolute inset-y-0 right-0 w-full max-w-2xl overflow-y-auto border-l border-gray-200 bg-white p-6 shadow-2xl dark:border-white/10 dark:bg-[#111D35]">
          <div className="mb-5 flex items-start justify-between gap-4"><div><p className="text-xs font-bold uppercase tracking-widest text-blue-600">Evidence inspector · [S{inspectedCitation.index}]</p><h2 className="mt-1 break-words text-lg font-bold text-gray-900 dark:text-white">{inspectedCitation.title}</h2><p className="mt-1 text-sm text-gray-500">{inspectedCitation.page ? `Page ${inspectedCitation.page}` : inspectedCitation.section || 'Section not reported'}</p></div><button onClick={() => setInspectedCitation(null)} className="rounded-lg p-2 hover:bg-gray-100 dark:hover:bg-white/10" aria-label="Close evidence inspector"><X className="h-5 w-5" /></button></div>
          <div className="space-y-4"><p className="text-xs text-gray-500">Paper: {inspectedCitation.title}</p><p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-gray-800 dark:text-gray-100">{inspectedCitation.supporting_passage}</p></div>
        </aside>
      </div>}
    </div>
  );
};

const SummaryCard: React.FC<{ title: string; value: string; icon?: React.ReactNode }> = ({ title, value, icon }) => <article className="rounded-xl border border-gray-200 bg-white/70 p-4 dark:border-white/10 dark:bg-[#111D35]/70"><h3 className="mb-2 flex items-center gap-2 text-sm font-bold text-gray-900 dark:text-white">{icon}{title}</h3><p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-gray-700 dark:text-gray-200">{value}</p></article>;

const CitationSkeleton: React.FC = () => <div className="grid gap-3 lg:grid-cols-2" aria-label="Loading evidence"><div className="h-36 animate-pulse rounded-xl bg-gray-200 dark:bg-white/10" /><div className="h-36 animate-pulse rounded-xl bg-gray-200 dark:bg-white/10" /></div>;
