import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useApp } from '../../context/AppContext';
import {
  Activity, ArrowLeft, Search, Sparkles, MessageSquare,
  AlertCircle, Bookmark, Check, ExternalLink,
  ChevronDown, ChevronUp, LoaderCircle, FileText, FolderKanban, RefreshCw
} from 'lucide-react';
import {
  getWorkflowDeliverable,
  listWorkflowDeliverables,
  runResearchWorkflow,
  saveWorkflowDeliverable,
  type ResearchWorkflowResponse,
  type WorkflowDeliverableItem,
  type WorkflowGapCandidate,
} from '../../services/api';
import { gapCitations } from './gapCitations';

const OPEN_DELIVERABLE_STORAGE_KEY = 'researchgraph.openDeliverableId';

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const STATUS_BADGE_MAP: Record<WorkflowGapCandidate['gap_status'], { label: string; badgeClass: string }> = {
  author_reported_open_problem: {
    label: 'Author-Reported Open Problem',
    badgeClass: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/60 dark:text-blue-300 dark:border-blue-800/60',
  },
  corpus_observed_underexplored_combination: {
    label: 'Corpus-Observed Underexplored Combination',
    badgeClass: 'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800/60',
  },
  cross_domain_research_hypothesis: {
    label: 'Cross-Domain Research Hypothesis',
    badgeClass: 'bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-950/60 dark:text-purple-300 dark:border-purple-800/60',
  },
  requires_external_literature_validation: {
    label: 'Requires External Literature Validation',
    badgeClass: 'bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-950/50 dark:text-purple-300 dark:border-purple-800/60',
  },
  insufficient_corpus_evidence: {
    label: 'Insufficient Corpus Evidence',
    badgeClass: 'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
  },
};

export const ResearchGapsPage: React.FC = () => {
  const { activeWorkspace } = useApp();
  return <WorkspaceGaps key={activeWorkspace.id} />;
};

const WorkspaceGaps: React.FC = () => {
  const {
    activeWorkspace,
    activeWorkspacePapers,
    workspaces,
    setActiveWorkspaceId,
    setActivePage,
    setSearchQuery, openPaperChat,
    setSelectedPaperId,
  } = useApp();

  const [topicInput, setTopicInput] = useState('Open research problems, empirical limitations, and dataset coverage asymmetries');
  const [selectedPaperIds, setSelectedPaperIds] = useState<string[]>([]);
  const [filterStrength, setFilterStrength] = useState<'all' | 'strong' | 'moderate' | 'limited' | 'insufficient'>('all');
  const [filterStatus, setFilterStatus] = useState<'all' | WorkflowGapCandidate['gap_status']>('all');

  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [workflowResult, setWorkflowResult] = useState<ResearchWorkflowResponse | null>(null);
  const [expandedGapId, setExpandedGapId] = useState<string | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [isSavingDeliverable, setIsSavingDeliverable] = useState(false);
  const [deliverablesError, setDeliverablesError] = useState<string | null>(null);
  const [savedDeliverables, setSavedDeliverables] = useState<WorkflowDeliverableItem[]>([]);
  const [showDeliverables, setShowDeliverables] = useState(false);

  const backendWsId = activeWorkspace.isBackendSynced && UUID_REGEX.test(activeWorkspace.id)
    ? activeWorkspace.id
    : undefined;

  const targetPaperIds = useMemo(() => {
    const valid = selectedPaperIds.filter(id => activeWorkspacePapers.some(p => p.id === id));
    return (selectedPaperIds.length > 0 ? valid : activeWorkspacePapers.map(p => p.id)).filter(id => !id.startsWith('upload-'));
  }, [activeWorkspacePapers, selectedPaperIds]);

  const executeGapAnalysis = useCallback(async (allowExternal = false, overrideTopic?: string) => {
    const query = (overrideTopic ?? topicInput).trim() || 'Identify author-reported limitations and corpus-observed open research directions';
    if (isAnalyzing || isSavingDeliverable || !targetPaperIds.length) return;
    setIsAnalyzing(true);
    setWorkflowResult(null);
    setFilterStrength('all');
    setFilterStatus('all');
    setAnalysisError(null);
    setSavedNotice(null);
    setSaveError(null);
    try {
      const response = await runResearchWorkflow({
        workflow_type: 'research_gap_analysis',
        question: query,
        workspace_id: backendWsId,
        paper_ids: targetPaperIds,
        allow_external_gap_ranking: allowExternal,
        detail_level: 'standard',
        save_deliverable: Boolean(backendWsId),
        deliverable_title: `Gap Analysis: ${query.slice(0, 80)}`,
      });
      setWorkflowResult(response);
      if (response.gap_candidates.length > 0) {
        setExpandedGapId(response.gap_candidates[0].gap_id);
      }
      if (response.deliverable_id) {
        setSavedNotice('Automatically saved to History and workspace deliverables.');
        if (backendWsId) {
          listWorkflowDeliverables(backendWsId, 'research_gap_analysis')
            .then(res => {
              setSavedDeliverables(res.deliverables || []);
              setDeliverablesError(null);
            })
            .catch(() => {
              setDeliverablesError('Saved successfully, but the list could not refresh. Reopen History to retrieve the result.');
            });
        }
      } else if (backendWsId && response.status !== 'failed') {
        setSaveError('Analysis completed, but cloud deliverable persistence did not finish. Click Save Deliverable to retry.');
      }
    } catch (error) {
      setWorkflowResult(null);
      setAnalysisError(error instanceof Error ? error.message : 'Research gap analysis failed.');
    } finally {
      setIsAnalyzing(false);
    }
  }, [backendWsId, targetPaperIds, topicInput, isAnalyzing, isSavingDeliverable]);

  useEffect(() => {
    if (!backendWsId) return;
    let cancelled = false;
    listWorkflowDeliverables(backendWsId, 'research_gap_analysis')
      .then(res => {
        if (!cancelled) {
          setSavedDeliverables(res.deliverables || []);
          setDeliverablesError(null);
        }
      })
      .catch(cause => {
        if (!cancelled) {
          setSavedDeliverables([]);
          setDeliverablesError(cause instanceof Error ? cause.message : 'Could not load saved deliverables.');
        }
      });
    return () => {
      cancelled = true;
    };
  }, [backendWsId]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const pendingId = window.sessionStorage.getItem(OPEN_DELIVERABLE_STORAGE_KEY);
    if (!pendingId) return;
    const clearPending = () => {
      if (window.sessionStorage.getItem(OPEN_DELIVERABLE_STORAGE_KEY) === pendingId) {
        window.sessionStorage.removeItem(OPEN_DELIVERABLE_STORAGE_KEY);
      }
    };
    let cancelled = false;
    getWorkflowDeliverable(pendingId)
      .then(deliv => {
        if (cancelled) return;
        clearPending();
        if (deliv.workflow_type !== 'research_gap_analysis' || (deliv.workspace_id && deliv.workspace_id !== backendWsId)) {
          setAnalysisError('Open this analysis from its original workspace.');
          return;
        }
        const restored = deliv.output_payload as unknown as ResearchWorkflowResponse;
        if (restored && Array.isArray(restored.gap_candidates)) {
          setWorkflowResult({
            ...restored,
            citations: Array.isArray(restored.citations) && restored.citations.length > 0 ? restored.citations : deliv.citations,
            deliverable_id: deliv.id,
            workflow_execution_id: deliv.workflow_execution_id || restored.workflow_execution_id,
          });
          setTopicInput(deliv.question || deliv.title);
          if (restored.gap_candidates.length > 0) {
            setExpandedGapId(restored.gap_candidates[0].gap_id);
          }
          if (deliv.workspace_id) {
            setActiveWorkspaceId(deliv.workspace_id);
          }
          if (Array.isArray(deliv.scoped_paper_ids) && deliv.scoped_paper_ids.length > 0) {
            setSelectedPaperIds(deliv.scoped_paper_ids);
          }
          setSavedNotice(`Reopened saved deliverable: ${deliv.title}`);
          setSaveError(null);
        } else {
          setAnalysisError('The saved deliverable does not contain structured gap analysis results.');
        }
      })
      .catch(cause => {
        if (!cancelled) {
          clearPending();
          setAnalysisError(cause instanceof Error ? cause.message : 'Could not reopen saved gap analysis deliverable.');
        }
      });
    return () => {
      cancelled = true;
    };
  }, [backendWsId, setActiveWorkspaceId]);

  const citationsById = useMemo(() => gapCitations(workflowResult), [workflowResult]);

  const visibleCandidates = useMemo(() => {
    return (workflowResult?.gap_candidates || []).filter(c => {
      if (filterStrength !== 'all' && c.evidence_strength !== filterStrength) return false;
      if (filterStatus !== 'all' && c.gap_status !== filterStatus) return false;
      return true;
    });
  }, [filterStatus, filterStrength, workflowResult]);

  const handleSaveDeliverable = async () => {
    if (!workflowResult || isSavingDeliverable) return;
    if (workflowResult.deliverable_id) {
      setSavedNotice('Already saved to History and workspace deliverables.');
      setSaveError(null);
      return;
    }
    setIsSavingDeliverable(true);
    setSavedNotice(null);
    setSaveError(null);
    try {
      const created = await saveWorkflowDeliverable({
        workflow_type: 'research_gap_analysis',
        title: `Gap Analysis: ${workflowResult.question.slice(0, 80)}`,
        question: workflowResult.question,
        status: workflowResult.status,
        workspace_id: workflowResult.authorized_scope.workspace_id ?? undefined,
        paper_ids: workflowResult.authorized_scope.paper_ids,
        output_payload: workflowResult as unknown as Record<string, unknown>,
        citations: workflowResult.citations,
        workflow_execution_id: workflowResult.workflow_execution_id || undefined,
      });
      setWorkflowResult(prev => (prev === workflowResult ? { ...prev, deliverable_id: created.id, workflow_execution_id: created.workflow_execution_id || prev.workflow_execution_id } : prev));
      setSavedDeliverables(prev => [created, ...prev.filter(d => d.id !== created.id)]);
      setSavedNotice('Saved research gap analysis deliverable to History and cloud workspace.');
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : 'Could not save deliverable.');
    } finally {
      setIsSavingDeliverable(false);
    }
  };

  const handleTogglePaper = (pid: string) => {
    setSelectedPaperIds(prev => (prev.includes(pid) ? prev.filter(id => id !== pid) : [...prev, pid]));
  };

  return (
    <div className="relative w-full min-h-[calc(100vh-64px)] overflow-x-hidden px-4 sm:px-6 lg:px-8 py-6 pb-24 bg-transparent">
      <div className="max-w-[1620px] mx-auto space-y-6">

        {/* HEADER */}
        <div className="rg-glass-elevated rounded-2xl p-6 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setActivePage('dashboard')}
                className="p-2 rounded-xl text-gray-400 hover:text-gray-900 dark:text-slate-400 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-slate-800 transition-colors"
                title="Return to Home"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
              <div>
                <h1 className="text-xl sm:text-2xl font-bold text-gray-900 dark:text-white tracking-tight flex items-center gap-2">
                  <Activity className="w-5 h-5 text-blue-600 dark:text-blue-400" />
                  Preliminary Research Gap Analysis
                </h1>
                <p className="text-[13px] text-gray-500 dark:text-slate-400 mt-0.5">
                  Corpus-scoped identification of author-reported limitations and underexplored methodological/dataset combinations grounded in ChromaDB &amp; Neo4j.
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Active workspace scope"
                value={activeWorkspace.id}
                onChange={e => {
                  setActiveWorkspaceId(e.target.value);
                  setSelectedPaperIds([]);
                }}
                className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-700 dark:text-slate-200 outline-none"
              >
                {workspaces.map(ws => (
                  <option key={ws.id} value={ws.id}>
                    {ws.name} ({ws.paperIds.length})
                  </option>
                ))}
              </select>

              {savedDeliverables.length > 0 && (
                <button
                  type="button"
                  onClick={() => setShowDeliverables(!showDeliverables)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 dark:border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
                >
                  <FolderKanban className="w-3.5 h-3.5 text-blue-600" />
                  Saved ({savedDeliverables.length})
                </button>
              )}

              {workflowResult && (
                <button
                  type="button"
                  disabled={isSavingDeliverable || Boolean(workflowResult.deliverable_id)}
                  onClick={() => void handleSaveDeliverable()}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 dark:border-emerald-800/60 bg-emerald-50 dark:bg-emerald-950/40 px-3 py-1.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300 disabled:opacity-70"
                >
                  {isSavingDeliverable ? <LoaderCircle className="w-3.5 h-3.5 animate-spin" /> : workflowResult.deliverable_id ? <Check className="w-3.5 h-3.5" /> : <Bookmark className="w-3.5 h-3.5" />}
                  {isSavingDeliverable ? 'Saving...' : workflowResult.deliverable_id ? 'Saved' : 'Save Deliverable'}
                </button>
              )}
              {workflowResult?.deliverable_id && (
                <button
                  type="button"
                  onClick={() => setActivePage('history')}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-blue-200 dark:border-blue-800/60 bg-blue-50 dark:bg-blue-950/40 px-3 py-1.5 text-xs font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-100 dark:hover:bg-blue-950/60"
                >
                  View in History
                </button>
              )}
            </div>
          </div>

          {savedNotice && (
            <p className="text-xs font-medium text-emerald-700 dark:text-emerald-300">{savedNotice}</p>
          )}
          {saveError && (
            <p role="alert" className="text-xs font-medium text-rose-700 dark:text-rose-300">{saveError}</p>
          )}
          {deliverablesError && (
            <p role="alert" className="text-xs font-medium text-amber-700 dark:text-amber-300">Saved deliverables unavailable: {deliverablesError}</p>
          )}

          {/* EPISTEMIC SCOPE NOTICE */}
          <div className="rounded-xl border border-amber-200 dark:border-amber-800/60 bg-amber-50/70 dark:bg-amber-950/30 p-3.5 text-xs text-amber-900 dark:text-amber-200 flex items-start gap-2.5">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
            <div>
              <span className="font-bold">Epistemic Boundary (Global Novelty Not Verified): </span>
              Absence of an entity or dataset link in the selected workspace ({targetPaperIds.length} paper(s)) does not prove a research problem has never been studied globally. Every candidate below requires external literature verification.
            </div>
          </div>

          {/* SAVED DELIVERABLES DRAWER */}
          {showDeliverables && savedDeliverables.length > 0 && (
            <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/70 p-3 space-y-2">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">Reopen Saved Gap Analysis</span>
              <div className="grid gap-2 sm:grid-cols-2">
                {savedDeliverables.map(deliv => (
                  <button
                    key={deliv.id}
                    disabled={isAnalyzing || isSavingDeliverable}
                    type="button"
                    onClick={() => {
                      const restored = deliv.output_payload as unknown as ResearchWorkflowResponse;
                      if (restored && Array.isArray(restored.gap_candidates) && (!backendWsId || deliv.workspace_id === backendWsId)) {
                        setWorkflowResult({
                          ...restored,
                          citations: Array.isArray(restored.citations) && restored.citations.length > 0 ? restored.citations : deliv.citations,
                          deliverable_id: deliv.id,
                          workflow_execution_id: deliv.workflow_execution_id || restored.workflow_execution_id,
                        });
                        setSelectedPaperIds(deliv.scoped_paper_ids);
                        setFilterStrength('all');
                        setFilterStatus('all');
                        setAnalysisError(null);
                        setTopicInput(deliv.question || deliv.title);
                        if (restored.gap_candidates.length > 0) {
                          setExpandedGapId(restored.gap_candidates[0].gap_id);
                        }
                        setSavedNotice(`Reopened saved deliverable: ${deliv.title}`);
                        setSaveError(null);
                        setShowDeliverables(false);
                      }
                    }}
                    className="text-left rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#111D35] p-2.5 text-xs hover:border-blue-400"
                  >
                    <p className="font-bold text-slate-800 dark:text-slate-100 truncate">{deliv.title}</p>
                    <p className="text-[10.5px] text-slate-400">{deliv.scoped_paper_ids.length} papers · {deliv.status}</p>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* QUERY + SCOPED PAPER CHIPS */}
          <form
            onSubmit={e => {
              e.preventDefault();
              const consent = e.currentTarget.elements.namedItem('externalRanking') as HTMLInputElement | null;
              const approved = Boolean(consent?.checked);
              if (consent) consent.checked = false;
              void executeGapAnalysis(approved);
            }}
            className="flex flex-col sm:flex-row sm:flex-wrap gap-2.5"
          >
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={topicInput}
                onChange={e => setTopicInput(e.target.value)}
                placeholder="Ask about open research problems, uncompared baselines, or dataset gaps..."
                className="w-full pl-9 pr-3 py-2.5 rounded-xl bg-gray-50 dark:bg-slate-900 border border-gray-200 dark:border-slate-700 text-sm text-gray-900 dark:text-white outline-none focus:border-blue-500"
              />
            </div>
            <button
              type="submit"
              disabled={isAnalyzing || isSavingDeliverable || targetPaperIds.length === 0}
              className="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-xs font-bold flex items-center justify-center gap-2 shadow-sm"
            >
              {isAnalyzing ? <LoaderCircle className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
              <span>{isAnalyzing ? 'Analyzing Corpus...' : `Analyze ${targetPaperIds.length} Paper(s)`}</span>
            </button>
            <label className="flex w-full items-start gap-2 text-xs text-slate-600 dark:text-slate-300">
              <input
                key={JSON.stringify([backendWsId, targetPaperIds, topicInput, isAnalyzing, isSavingDeliverable])}
                type="checkbox"
                name="externalRanking"
                autoComplete="off"
                disabled={isAnalyzing}
              />
              Allow Gemini to receive my question and findings, including private paper excerpts, for this run only.
              Leave unchecked for local ranking.
            </label>
          </form>

          {activeWorkspacePapers.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 pt-1 text-[11px]">
              <span className="font-bold uppercase tracking-wider text-slate-400 mr-1">
                Scope ({selectedPaperIds.length === 0 ? 'All Workspace Papers' : `${selectedPaperIds.length} Selected`}):
              </span>
              {activeWorkspacePapers.slice(0, 12).map(paper => {
                const isSelected = selectedPaperIds.includes(paper.id);
                return (
                  <button
                    key={paper.id}
                    type="button"
                    onClick={() => handleTogglePaper(paper.id)}
                    className={`rounded-lg border px-2.5 py-1 font-medium transition ${
                      isSelected
                        ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300'
                        : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-blue-300'
                    }`}
                  >
                    {isSelected ? <Check className="inline w-3 h-3 mr-1" /> : null}
                    {paper.title.slice(0, 34)}{paper.title.length > 34 ? '...' : ''}
                  </button>
                );
              })}
              {selectedPaperIds.length > 0 && (
                <button type="button" onClick={() => setSelectedPaperIds([])} className="text-blue-600 dark:text-blue-400 font-semibold hover:underline ml-1">
                  Reset to all
                </button>
              )}
            </div>
          )}
        </div>

        {/* FILTER & COVERAGE BAR */}
        {workflowResult && (
          <div className="rg-glass rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-bold text-slate-800 dark:text-slate-100">
                Status: {workflowResult.status.replace(/_/g, ' ').toUpperCase()}
              </span>
              <span className="text-slate-500 dark:text-slate-400">
                · Contributing papers: {workflowResult.scope_coverage.contributing_paper_count}/{workflowResult.scope_coverage.selected_paper_count}
                {' · '}Evidence items: {workflowResult.scope_coverage.evidence_item_count}
                {typeof workflowResult.model_metadata?.ranking === 'string' && (
                  <> · Ranking: {workflowResult.model_metadata.ranking === 'gemini' ? 'Gemini (consented)' : 'Local'}</>
                )}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={filterStatus}
                onChange={e => setFilterStatus(e.target.value as typeof filterStatus)}
                aria-label="Filter by gap status"
                className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-2.5 py-1 text-xs outline-none"
              >
                <option value="all">All gap classifications</option>
                <option value="author_reported_open_problem">Author-Reported Open Problem</option>
                <option value="corpus_observed_underexplored_combination">Corpus-Observed Asymmetry</option>
                <option value="requires_external_literature_validation">Requires External Validation</option>
                <option value="cross_domain_research_hypothesis">Cross-Domain Research Hypothesis</option>
                <option value="insufficient_corpus_evidence">Insufficient Evidence</option>
              </select>

              <select
                value={filterStrength}
                onChange={e => setFilterStrength(e.target.value as typeof filterStrength)}
                aria-label="Filter by evidence strength"
                className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-2.5 py-1 text-xs outline-none"
              >
                <option value="all">All evidence strengths</option>
                <option value="strong">Strong evidence</option>
                <option value="moderate">Moderate evidence</option>
                <option value="limited">Limited evidence</option>
                <option value="insufficient">Insufficient evidence</option>
              </select>
            </div>
          </div>
        )}

        {/* ERROR / EMPTY STATE */}
        {analysisError && (
          <div className="rounded-2xl border border-rose-200 dark:border-rose-800/60 bg-rose-50 dark:bg-rose-950/30 p-5 text-xs text-rose-800 dark:text-rose-200 flex items-center justify-between gap-3">
            <span>{analysisError}</span>
            <button type="button" onClick={() => void executeGapAnalysis()} className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 font-semibold text-white">
              <RefreshCw className="w-3 h-3" /> Retry
            </button>
          </div>
        )}

        {!workflowResult && !isAnalyzing && !analysisError && (
          <div className="rg-glass rounded-2xl p-10 text-center space-y-3">
            <Activity className="w-8 h-8 mx-auto text-blue-600 dark:text-blue-400" />
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              {activeWorkspacePapers.length === 0
                ? 'Add or upload papers to your active workspace first'
                : 'Ready to analyze your workspace corpus'}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 max-w-lg mx-auto">
              Select papers above and run Gap Analysis to extract author-reported limitations, cross-study dataset asymmetries, and recommended literature verification queries backed by ChromaDB and Neo4j.
            </p>
            {activeWorkspacePapers.length === 0 && (
              <button type="button" onClick={() => setActivePage('workspace')} className="rounded-xl bg-blue-600 px-4 py-2 text-xs font-bold text-white">
                Open Workspace
              </button>
            )}
          </div>
        )}

        {/* GAP CANDIDATE CARDS */}
        {visibleCandidates.length > 0 && (
          <div className="space-y-4">
            {visibleCandidates.map(gap => {
              const badge = STATUS_BADGE_MAP[gap.gap_status] || STATUS_BADGE_MAP.requires_external_literature_validation;
              const isOpen = expandedGapId === gap.gap_id;
              return (
                <div key={gap.gap_id} className="rg-glass rg-glass-interactive rounded-2xl p-5 space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className={`rounded-full border px-2.5 py-0.5 text-[10.5px] font-bold ${badge.badgeClass}`}>
                          {badge.label}
                        </span>
                        <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:text-slate-300 uppercase">
                          Strength: {gap.evidence_strength}
                        </span>
                        <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-medium text-slate-500 dark:text-slate-400">
                          Global novelty verified: {gap.verified_global_novelty ? 'Yes' : 'No'}
                        </span>
                      </div>
                      <h3 className="text-base font-bold text-gray-900 dark:text-white pt-1">{gap.title}</h3>
                    </div>

                    <button
                      type="button"
                      onClick={() => setExpandedGapId(isOpen ? null : gap.gap_id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1 text-xs font-semibold text-slate-600 dark:text-slate-300"
                    >
                      {isOpen ? 'Less' : 'Evidence & Details'}
                      {isOpen ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                    </button>
                  </div>

                  <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-200">{gap.description}</p>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400">
                    <strong>Corpus coverage:</strong> {gap.observed_corpus_coverage}
                  </p>

                  {isOpen && (
                    <div className="pt-3 border-t border-slate-100 dark:border-slate-800 space-y-3 text-xs">
                      <div className="grid gap-3 md:grid-cols-2">
                        <div className="rounded-xl bg-slate-50 dark:bg-slate-900/70 p-3">
                          <span className="block text-[10px] font-bold uppercase text-slate-400 mb-1">Why Investigate</span>
                          <p className="text-slate-700 dark:text-slate-300">{gap.reason_to_investigate}</p>
                        </div>
                        <div className="rounded-xl bg-slate-50 dark:bg-slate-900/70 p-3">
                          <span className="block text-[10px] font-bold uppercase text-slate-400 mb-1">Alternative Explanations</span>
                          <p className="text-slate-700 dark:text-slate-300">{gap.alternative_explanations}</p>
                        </div>
                      </div>

                      {gap.citation_ids.length > 0 && (
                        <div className="space-y-2">
                          <span className="block text-[10px] font-bold uppercase text-slate-400">Supporting Citations &amp; Passages</span>
                          {gap.citation_ids.map((cid, index) => {
                            const cit = citationsById.get(cid);
                            if (
                              !cit ||
                              !gap.supporting_papers?.includes(cit.paper_id) ||
                              gap.supporting_passages?.[index] !== cit.supporting_passage
                            ) {
                              return (
                                <p key={cid} className="rounded-xl border border-amber-200 bg-amber-50/70 p-2.5 text-xs text-amber-800 dark:border-amber-800/60 dark:bg-amber-950/30 dark:text-amber-200">
                                  [{cid}] Evidence could not be verified. Rerun the analysis.
                                </p>
                              );
                            }
                            return (
                              <div key={cid} className="rounded-xl border border-blue-100 dark:border-blue-900/60 bg-blue-50/50 dark:bg-blue-950/30 p-3 space-y-1">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <span className="font-bold text-blue-800 dark:text-blue-300">
                                    [{cid}] {cit.title}{cit.year ? ` (${cit.year})` : ''}
                                  </span>
                                  <div className="flex items-center gap-2 text-[10.5px]">
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setSelectedPaperId(cit.paper_id);
                                        setActivePage('details');
                                      }}
                                      className="font-semibold text-blue-600 dark:text-blue-400 hover:underline inline-flex items-center gap-1"
                                    >
                                      <FileText className="w-3 h-3" /> Open Paper
                                    </button>
                                    {(cit.doi_url || cit.url) && (
                                      <a href={cit.doi_url || cit.url || undefined} target="_blank" rel="noreferrer" className="text-blue-600 dark:text-blue-400 hover:underline inline-flex items-center gap-1">
                                        <ExternalLink className="w-3 h-3" /> Source
                                      </a>
                                    )}
                                  </div>
                                </div>
                                <p className="break-all text-xs text-slate-500 dark:text-slate-400">
                                  {cit.page != null && `Page ${cit.page} · `}{cit.section && `${cit.section} · `}Passage {cit.chunk_id}
                                </p>
                                <p className="whitespace-pre-wrap break-words text-slate-700 dark:text-slate-200 leading-relaxed">&ldquo;{cit.supporting_passage}&rdquo;</p>
                              </div>
                            );
                          })}
                        </div>
                      )}

                      {gap.recommended_searches.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[10px] font-bold uppercase text-slate-400">Recommended External Literature Checks:</span>
                          {gap.recommended_searches.map((q, idx) => (
                            <button
                              key={idx}
                              type="button"
                              onClick={() => {
                                setSearchQuery(q);
                                setActivePage('search');
                              }}
                              className="rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1 text-[11px] font-medium text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-slate-800"
                            >
                              {q}
                            </button>
                          ))}
                        </div>
                      )}

                      <div className="flex justify-end">
                        <button
                          type="button"
                          onClick={() => {
                            void openPaperChat(`Explore candidate research direction grounded in this corpus: "${gap.title}". Separate corpus evidence from open hypotheses requiring external verification.`, gap.supporting_papers);
                          }}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 px-3.5 py-2 text-xs font-bold text-white"
                        >
                          <MessageSquare className="w-3.5 h-3.5" /> Investigate in Research Chat
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
