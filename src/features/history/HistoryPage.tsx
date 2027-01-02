import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  ArrowLeft,
  BookOpen,
  BookmarkCheck,
  Clock,
  ExternalLink,
  FileText,
  GitCompare,
  History,
  Layers3,
  MessageSquare,
  RefreshCw,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { useApp } from '../../context/AppContext';
import { useFeedback } from '../../context/feedbackStore';
import {
  backfillActivityHistory,
  clearActivityEvents,
  deleteActivityEvent,
  deleteWorkflowDeliverable,
  getActivitySummary,
  getWorkflowDeliverable,
  listActivityEvents,
  listWorkflowDeliverables,
  type RagCitation,
  type ResearchActivityEvent,
  type ResearchActivitySummary,
  type WorkflowDeliverableItem,
  type WorkflowGapCandidate,
} from '../../services/api';
import { gapCitations } from '../gaps/gapCitations';

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const OPEN_DELIVERABLE_STORAGE_KEY = 'researchgraph.openDeliverableId';

const categories = ['All', 'workspace', 'paper', 'search', 'chat', 'research', 'organization'] as const;
const categoryTitle: Record<string, string> = {
  workspace: 'Workspaces',
  paper: 'Papers',
  search: 'Searches',
  chat: 'Chat',
  research: 'Research',
  organization: 'Organization',
};
const workflowTypeLabel: Record<string, string> = {
  research_gap_analysis: 'Gap Analysis',
  literature_review: 'Literature Review',
  paper_comparison: 'Paper Comparison',
  research_question_analysis: 'Question Analysis',
  methodology_discovery: 'Methodology Discovery',
  dataset_discovery: 'Dataset Discovery',
  model_analysis: 'Model Analysis',
};

const iconFor = (category: string) => {
  const cls = 'h-4 w-4';
  if (category === 'paper') return <FileText className={`${cls} text-blue-600`} />;
  if (category === 'chat') return <MessageSquare className={`${cls} text-emerald-600`} />;
  if (category === 'research') return <GitCompare className={`${cls} text-violet-600`} />;
  if (category === 'search') return <Search className={`${cls} text-cyan-600`} />;
  if (category === 'workspace') return <Layers3 className={`${cls} text-amber-600`} />;
  return <BookOpen className={`${cls} text-gray-500`} />;
};

const extractDeliverableId = (event: ResearchActivityEvent): string | null => {
  const metaId = event.metadata?.deliverable_id;
  if (typeof metaId === 'string' && UUID_REGEX.test(metaId.trim())) {
    return metaId.trim();
  }
  if (event.entity_type === 'deliverable' && typeof event.entity_id === 'string' && UUID_REGEX.test(event.entity_id.trim())) {
    return event.entity_id.trim();
  }
  return null;
};

export const HistoryPage: React.FC = () => {
  const { activeWorkspace, setActivePage, setSearchQuery, setSelectedPaperId, setActiveWorkspaceId } = useApp();
  const { confirm, notify } = useFeedback();
  const [events, setEvents] = useState<ResearchActivityEvent[]>([]);
  const [summary, setSummary] = useState<ResearchActivitySummary | null>(null);
  const [category, setCategory] = useState<string>('All');
  const [search, setSearch] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const cursor = useRef<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [backfilling, setBackfilling] = useState(false);
  const [error, setError] = useState('');

  // Saved workflow deliverables state
  const [deliverableScope, setDeliverableScope] = useState<'all' | 'workspace'>('all');
  const [deliverables, setDeliverables] = useState<WorkflowDeliverableItem[]>([]);
  const [deliverablesLoading, setDeliverablesLoading] = useState(true);
  const [deliverablesError, setDeliverablesError] = useState('');
  const [activeDeliverable, setActiveDeliverable] = useState<WorkflowDeliverableItem | null>(null);
  const [openingDeliverableId, setOpeningDeliverableId] = useState<string | null>(null);

  const backendWsId = activeWorkspace.isBackendSynced && UUID_REGEX.test(activeWorkspace.id)
    ? activeWorkspace.id
    : undefined;

  const hasFilters = Boolean(category !== 'All' || search.trim() || dateFrom || dateTo);

  const loadSummary = useCallback(async () => {
    try {
      const next = await getActivitySummary({
        category: category === 'All' ? undefined : category,
        search: search.trim() || undefined,
        from: dateFrom || undefined,
        to: dateTo || undefined,
      });
      setSummary(next);
    } catch {
      // Keep page usable even if summary endpoint is temporarily unavailable.
    }
  }, [category, search, dateFrom, dateTo]);

  const load = useCallback(async (append = false) => {
    setLoading(true);
    setError('');
    try {
      const result = await listActivityEvents({
        limit: 50,
        cursor: append ? cursor.current || undefined : undefined,
        category: category === 'All' ? undefined : category,
        search: search.trim() || undefined,
        from: dateFrom || undefined,
        to: dateTo || undefined,
      });
      setEvents(previous => (append ? [...previous, ...result.events] : result.events));
      cursor.current = result.next_cursor;
      setHasMore(result.has_more);
      if (!append) {
        void loadSummary();
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load research activity.');
    } finally {
      setLoading(false);
    }
  }, [category, search, dateFrom, dateTo, loadSummary]);

  const loadDeliverables = useCallback(async () => {
    setDeliverablesLoading(true);
    setDeliverablesError('');
    try {
      const scopeWsId = deliverableScope === 'workspace' ? backendWsId : undefined;
      if (deliverableScope === 'workspace' && !scopeWsId) {
        setDeliverables([]);
        return;
      }
      const res = await listWorkflowDeliverables(scopeWsId);
      setDeliverables(res.deliverables || []);
    } catch (cause) {
      setDeliverablesError(cause instanceof Error ? cause.message : 'Could not load saved deliverables.');
    } finally {
      setDeliverablesLoading(false);
    }
  }, [backendWsId, deliverableScope]);

  useEffect(() => {
    cursor.current = null;
    const timer = window.setTimeout(() => {
      void load(false);
    }, search ? 250 : 0);
    return () => window.clearTimeout(timer);
  }, [category, search, dateFrom, dateTo, load]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadDeliverables();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [loadDeliverables]);

  const groups = useMemo(() => {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const yesterday = new Date(today);
    yesterday.setDate(today.getDate() - 1);
    const week = new Date(today);
    week.setDate(today.getDate() - 7);
    const grouped = new Map<string, ResearchActivityEvent[]>();
    events.forEach(event => {
      const date = new Date(event.created_at);
      const day = new Date(date);
      day.setHours(0, 0, 0, 0);
      const key = day >= today ? 'Today' : day >= yesterday ? 'Yesterday' : date >= week ? 'Last 7 days' : 'Older';
      grouped.set(key, [...(grouped.get(key) || []), event]);
    });
    return [...grouped.entries()];
  }, [events]);

  const remove = async (id: string) => {
    setBusy(true);
    setError('');
    try {
      await deleteActivityEvent(id);
      setEvents(items => items.filter(item => item.id !== id));
      void loadSummary();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not remove activity.');
    } finally {
      setBusy(false);
    }
  };

  const removeDeliverable = async (deliverable: WorkflowDeliverableItem) => {
    await confirm({
      title: 'Delete saved deliverable?',
      description: `This permanently removes "${deliverable.title}". Your underlying papers and workspace remain intact.`,
      confirmLabel: 'Delete deliverable',
      variant: 'destructive',
      onConfirm: async () => {
        setBusy(true);
        setDeliverablesError('');
        try {
          await deleteWorkflowDeliverable(deliverable.id);
          setDeliverables(prev => prev.filter(item => item.id !== deliverable.id));
          if (activeDeliverable?.id === deliverable.id) {
            setActiveDeliverable(null);
          }
          notify({ type: 'success', title: 'Deliverable deleted', description: 'Saved workflow result removed.' });
        } catch (cause) {
          const message = cause instanceof Error ? cause.message : 'Could not delete deliverable.';
          setDeliverablesError(message);
          throw cause;
        } finally {
          setBusy(false);
        }
      },
    });
  };

  const openDeliverableById = useCallback(async (deliverableId: string) => {
    setOpeningDeliverableId(deliverableId);
    setDeliverablesError('');
    try {
      const full = await getWorkflowDeliverable(deliverableId);
      setActiveDeliverable(full);
    } catch (cause) {
      setDeliverablesError(cause instanceof Error ? cause.message : 'Could not open saved deliverable.');
    } finally {
      setOpeningDeliverableId(null);
    }
  }, []);

  const reopenInGapAnalysis = (deliverable: WorkflowDeliverableItem) => {
    if (typeof window !== 'undefined') {
      window.sessionStorage.setItem(OPEN_DELIVERABLE_STORAGE_KEY, deliverable.id);
    }
    if (deliverable.workspace_id) {
      setActiveWorkspaceId(deliverable.workspace_id);
    }
    setActiveDeliverable(null);
    setActivePage('gaps');
  };

  const clear = async () => {
    await confirm({
      title: 'Clear research activity history?',
      description: 'This removes timeline events only. Your saved deliverables, papers, workspaces, sessions, and messages will remain.',
      confirmLabel: 'Clear history',
      variant: 'destructive',
      onConfirm: async () => {
        setBusy(true);
        setError('');
        try {
          await clearActivityEvents();
          setEvents([]);
          cursor.current = null;
          setHasMore(false);
          void loadSummary();
          notify({ type: 'success', title: 'Activity history cleared', description: 'Your research timeline is now empty.' });
        } catch (cause) {
          const message = cause instanceof Error ? cause.message : 'Could not clear activity.';
          setError(message);
          throw cause;
        } finally {
          setBusy(false);
        }
      },
    });
  };

  const handleBackfill = async () => {
    setBackfilling(true);
    setError('');
    try {
      const result = await backfillActivityHistory();
      notify({
        type: 'success',
        title: result.total_created > 0 ? 'Creation history imported' : 'Already up to date',
        description: result.total_created > 0
          ? `Added ${result.total_created} verified creation snapshot${result.total_created === 1 ? '' : 's'} from existing records.`
          : 'All existing papers, workspaces, and sessions already have snapshots.',
      });
      cursor.current = null;
      await load(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not import creation history.');
    } finally {
      setBackfilling(false);
    }
  };

  const navigate = (event: ResearchActivityEvent) => {
    const deliverableId = extractDeliverableId(event);
    if (deliverableId) {
      void openDeliverableById(deliverableId);
      return;
    }
    if (event.paper_id) {
      setSelectedPaperId(event.paper_id);
      setActivePage('details');
    } else if (event.event_type === 'research_gap_analysis_completed' || event.event_type === 'workflow_completed' || event.event_type === 'deliverable_saved') {
      // Historical workflow summary events without a saved deliverable must not redirect to Workspace.
      return;
    } else if (event.workspace_id) {
      setActiveWorkspaceId(event.workspace_id);
      setActivePage('workspace');
    } else if (event.session_id) {
      sessionStorage.setItem('researchgraph.resumeSessionId', event.session_id);
      setActivePage('chat');
    } else if (event.event_type === 'paper_search_performed' && typeof event.metadata.query === 'string') {
      setSearchQuery(event.metadata.query);
      setActivePage('search');
    } else if (
      event.event_type === 'graph_opened' ||
      event.event_type === 'graph_search_performed' ||
      event.event_type === 'graph_exploration_performed'
    ) {
      setActivePage('graph');
    }
  };

  const existingRecordTotal = summary ? summary.paper_count + summary.workspace_count + summary.session_count : 0;
  const showBackfillOffer = !loading && !hasFilters && existingRecordTotal > 0 && (summary?.total_activities ?? events.length) === 0;

  const activePayload = activeDeliverable?.output_payload as
    | {
        key_findings?: string[];
        gap_candidates?: WorkflowGapCandidate[];
        sections?: Array<{ title: string; content: string; citation_ids?: string[] }>;
        limitations?: string[];
        authorized_scope?: { paper_ids?: string[] };
        model_metadata?: { ranking?: string };
        scope_coverage?: { contributing_paper_count?: number; selected_paper_count?: number; evidence_item_count?: number };
        citations?: RagCitation[];
      }
    | undefined;

  const activeCitations: RagCitation[] = useMemo(() => {
    if (!activeDeliverable) return [];
    const fromPayload = Array.isArray(activePayload?.citations) ? activePayload.citations : [];
    return fromPayload.length > 0 ? fromPayload : activeDeliverable.citations || [];
  }, [activeDeliverable, activePayload]);

  const activeCitationsById = useMemo(() => {
    if (!activeDeliverable) return new Map<string, RagCitation>();
    const scopedIds = activePayload?.authorized_scope?.paper_ids || activeDeliverable.scoped_paper_ids || [];
    return gapCitations({
      citations: activeCitations,
      authorized_scope: { paper_ids: scopedIds },
    });
  }, [activeCitations, activeDeliverable, activePayload]);

  const validatedActiveCitations = useMemo(
    () => Array.from(activeCitationsById.values()),
    [activeCitationsById],
  );
  const omittedCitationCount = Math.max(0, activeCitations.length - validatedActiveCitations.length);

  return (
    <div className="w-full min-h-[calc(100vh-64px)] overflow-x-hidden px-4 sm:px-6 lg:px-8 py-6 pb-24">
      <div className="max-w-[1420px] mx-auto space-y-5">
        <header className="rg-glass-elevated rounded-2xl p-5 sm:p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setActivePage('dashboard')}
                className="p-2 rounded-xl hover:bg-gray-100 dark:hover:bg-white/10"
                aria-label="Back"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
              <div>
                <h1 className="text-xl sm:text-2xl font-bold text-gray-900 dark:text-white flex items-center gap-2">
                  <Clock className="w-5 h-5 text-blue-600" />
                  Research Activity
                </h1>
                <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
                  Timeline of recorded actions and saved workflow results across your research spaces.
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              {existingRecordTotal > 0 && (
                <button
                  type="button"
                  disabled={busy || backfilling}
                  onClick={() => void handleBackfill()}
                  className="inline-flex items-center gap-2 rounded-xl border border-blue-200 dark:border-blue-500/30 px-3 py-2 text-sm font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-blue-500/10 disabled:opacity-50"
                >
                  <History className="w-4 h-4" />
                  {backfilling ? 'Importing…' : 'Sync creation history'}
                </button>
              )}
              {(events.length > 0 || (summary?.total_activities ?? 0) > 0) && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void clear()}
                  className="inline-flex items-center gap-2 rounded-xl border border-red-200 px-3 py-2 text-sm font-semibold text-red-600 hover:bg-red-50 disabled:opacity-50"
                >
                  <Trash2 className="w-4 h-4" />
                  Clear history
                </button>
              )}
            </div>
          </div>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            {[
              ['Total activities', summary ? summary.total_activities : events.length, hasFilters && summary ? `${summary.filtered_activities} matching filters` : `${events.length} shown`],
              ['Saved deliverables', deliverables.length, deliverableScope === 'workspace' ? `In ${activeWorkspace.name}` : 'Across all spaces'],
              ['Papers', summary ? summary.paper_count : '—', 'In your library'],
              ['Workspaces', summary ? summary.workspace_count : '—', 'Active workspaces'],
            ].map(([label, count, hint]) => (
              <div key={String(label)} className="rounded-xl border border-gray-200/70 dark:border-white/10 p-3">
                <div className="text-xs text-gray-500">{label}</div>
                <div className="text-xl font-bold text-gray-900 dark:text-white">{count}</div>
                <div className="text-[11px] text-gray-400 mt-0.5">{hint}</div>
              </div>
            ))}
          </div>
          <div className="flex flex-col lg:flex-row gap-3 lg:items-center">
            <label className="relative flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
              <input
                value={search}
                onChange={e => setSearch(e.target.value)}
                placeholder="Search activity"
                className="w-full pl-9 pr-3 py-2 rounded-xl bg-white/70 dark:bg-white/5 border border-gray-200 dark:border-white/10 text-sm"
              />
            </label>
            <div className="flex items-center gap-2 text-xs text-gray-500">
              <input
                aria-label="From date"
                type="date"
                value={dateFrom}
                onChange={e => setDateFrom(e.target.value)}
                className="rounded-lg border border-gray-200 bg-white/70 px-2 py-2 dark:border-white/10 dark:bg-white/5"
              />
              <span>to</span>
              <input
                aria-label="To date"
                type="date"
                value={dateTo}
                onChange={e => setDateTo(e.target.value)}
                className="rounded-lg border border-gray-200 bg-white/70 px-2 py-2 dark:border-white/10 dark:bg-white/5"
              />
            </div>
            <div className="flex gap-1 overflow-x-auto">
              {categories.map(item => {
                const catCount = item === 'All' ? summary?.total_activities : summary?.by_category?.[item];
                return (
                  <button
                    type="button"
                    key={item}
                    onClick={() => setCategory(item)}
                    className={`px-3 py-2 rounded-lg text-xs font-semibold whitespace-nowrap ${
                      category === item ? 'bg-blue-600 text-white' : 'hover:bg-gray-100 dark:hover:bg-white/10 text-gray-600 dark:text-gray-300'
                    }`}
                  >
                    {item === 'All' ? item : categoryTitle[item]}
                    {typeof catCount === 'number' && <span className="ml-1.5 opacity-75">{catCount}</span>}
                  </button>
                );
              })}
            </div>
          </div>
        </header>

        {/* Saved Workflow Deliverables */}
        <section aria-label="Saved workflow deliverables" className="rg-glass rounded-2xl p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                <BookmarkCheck className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                Saved Workflow Results
              </h2>
              <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">
                Durable Gap Analysis, Literature Review, and Comparison outputs saved to your account.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <div className="inline-flex rounded-lg border border-gray-200 dark:border-white/10 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setDeliverableScope('all')}
                  className={`rounded-md px-2.5 py-1 font-semibold ${
                    deliverableScope === 'all' ? 'bg-blue-600 text-white' : 'text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-white/10'
                  }`}
                >
                  All spaces
                </button>
                <button
                  type="button"
                  onClick={() => setDeliverableScope('workspace')}
                  className={`rounded-md px-2.5 py-1 font-semibold ${
                    deliverableScope === 'workspace' ? 'bg-blue-600 text-white' : 'text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-white/10'
                  }`}
                >
                  {activeWorkspace.name}
                </button>
              </div>
              <button
                type="button"
                onClick={() => void loadDeliverables()}
                disabled={deliverablesLoading}
                className="inline-flex items-center gap-1 rounded-lg border border-gray-200 dark:border-white/10 px-2.5 py-1.5 text-xs font-semibold text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-white/10 disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${deliverablesLoading ? 'animate-spin' : ''}`} />
                Refresh
              </button>
            </div>
          </div>

          {deliverablesError && (
            <div role="alert" className="rounded-xl border border-red-200 bg-red-50 dark:border-red-900/60 dark:bg-red-950/40 p-3 text-xs text-red-700 dark:text-red-300 flex items-center justify-between gap-2">
              <span>{deliverablesError}</span>
              <button type="button" onClick={() => void loadDeliverables()} className="font-semibold underline">Retry</button>
            </div>
          )}

          {deliverablesLoading && deliverables.length === 0 ? (
            <p className="text-xs text-gray-500">Loading saved workflow results…</p>
          ) : deliverables.length === 0 ? (
            <div className="rounded-xl border border-dashed border-gray-200 dark:border-white/15 p-5 text-center space-y-1.5">
              <p className="text-sm font-semibold text-gray-800 dark:text-gray-200">No saved workflow deliverables yet</p>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                Completed Gap Analysis runs in cloud-synced spaces are saved automatically. Older runs recorded only as summary events cannot be reconstructed.
              </p>
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {deliverables.map(deliv => {
                const payload = deliv.output_payload as { scope_coverage?: { evidence_item_count?: number } } | undefined;
                const evidenceCount = payload?.scope_coverage?.evidence_item_count ?? deliv.citations?.length ?? 0;
                return (
                  <article
                    key={deliv.id}
                    className="rounded-xl border border-gray-200/80 dark:border-white/10 bg-white/70 dark:bg-white/5 p-4 space-y-2.5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded-full bg-indigo-500/10 px-2 py-0.5 text-[10px] font-bold text-indigo-700 dark:text-indigo-300">
                            {workflowTypeLabel[deliv.workflow_type] || deliv.workflow_type}
                          </span>
                          <span className="rounded-full bg-gray-100 dark:bg-white/10 px-2 py-0.5 text-[10px] font-semibold text-gray-600 dark:text-gray-300">
                            {deliv.status}
                          </span>
                        </div>
                        <h3 className="mt-1.5 truncate text-sm font-bold text-gray-900 dark:text-white">{deliv.title}</h3>
                      </div>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void removeDeliverable(deliv)}
                        className="p-1.5 rounded-lg text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950/40 disabled:opacity-50"
                        aria-label={`Delete ${deliv.title}`}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                    {deliv.question && (
                      <p className="line-clamp-2 text-xs text-gray-500 dark:text-gray-400">{deliv.question}</p>
                    )}
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-[11px] text-gray-400">
                      <span>
                        {deliv.scoped_paper_ids.length} paper{deliv.scoped_paper_ids.length === 1 ? '' : 's'}
                        {' · '}
                        {evidenceCount} evidence item{evidenceCount === 1 ? '' : 's'}
                        {deliv.created_at ? ` · ${new Date(deliv.created_at).toLocaleString()}` : ''}
                      </span>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => setActiveDeliverable(deliv)}
                          className="rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-blue-700"
                        >
                          View result
                        </button>
                        {deliv.workflow_type === 'research_gap_analysis' && (
                          <button
                            type="button"
                            onClick={() => reopenInGapAnalysis(deliv)}
                            className="rounded-lg border border-blue-200 dark:border-blue-500/30 px-2.5 py-1 text-[11px] font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-blue-500/10"
                          >
                            Open in Gaps
                          </button>
                        )}
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div>}
        {loading && events.length === 0 ? (
          <div className="rg-glass rounded-2xl p-8 text-sm text-gray-500">Loading activity…</div>
        ) : groups.length === 0 ? (
          <div className="rg-glass rounded-2xl p-12 text-center">
            <Activity className="w-8 h-8 text-gray-400 mx-auto mb-3" />
            <h2 className="font-semibold text-gray-900 dark:text-white">{hasFilters ? 'No matching activity' : 'No activity yet'}</h2>
            <p className="mt-1 text-sm text-gray-500">
              {showBackfillOffer
                ? 'Your existing papers, workspaces, and sessions have original creation timestamps that can be imported as clearly-labeled snapshots.'
                : 'Completed research actions will appear here automatically.'}
            </p>
            {showBackfillOffer && (
              <button
                type="button"
                disabled={backfilling}
                onClick={() => void handleBackfill()}
                className="mt-4 inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
              >
                <History className="w-4 h-4" />
                {backfilling ? 'Importing…' : 'Import creation history'}
              </button>
            )}
          </div>
        ) : (
          <div className="space-y-5">
            {groups.map(([group, rows]) => (
              <section key={group}>
                <h2 className="px-1 mb-2 text-xs font-bold uppercase tracking-wider text-gray-500">{group}</h2>
                <div className="rg-glass rounded-2xl divide-y divide-gray-200/60 dark:divide-white/10 overflow-hidden">
                  {rows.map(event => {
                    const deleted =
                      event.event_type === 'research_session_deleted' ||
                      event.event_type === 'workspace_deleted' ||
                      event.event_type === 'paper_removed_from_workspace' ||
                      event.event_type === 'workspace_folder_deleted' ||
                      event.event_type === 'workspace_milestone_deleted';
                    const isBackfill = event.metadata?.source === 'backfill';
                    const isWorkflowEvent =
                      event.event_type === 'research_gap_analysis_completed' ||
                      event.event_type === 'workflow_completed' ||
                      event.event_type === 'deliverable_saved';
                    const deliverableId = extractDeliverableId(event);
                    const isSummaryOnlyWorkflow = isWorkflowEvent && !deliverableId;
                    const canNavigate =
                      !deleted &&
                      !isSummaryOnlyWorkflow &&
                      Boolean(
                        deliverableId ||
                        event.paper_id ||
                        event.workspace_id ||
                        event.session_id ||
                        (event.event_type === 'paper_search_performed' && event.metadata.query) ||
                        event.event_type.startsWith('graph_'),
                      );
                    return (
                      <article key={event.id} className="p-4 flex items-start gap-3">
                        <div className="h-9 w-9 rounded-xl bg-gray-100 dark:bg-white/5 flex items-center justify-center shrink-0">
                          {iconFor(event.category)}
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <h3 className="font-semibold text-sm text-gray-900 dark:text-white">{event.title}</h3>
                            <span className="text-[11px] text-gray-500">{categoryTitle[event.category] || event.category}</span>
                            {event.status && (
                              <span className={`text-[11px] ${event.status === 'failed' ? 'text-red-600 dark:text-red-400 font-medium' : 'text-gray-500'}`}>
                                {event.status}
                              </span>
                            )}
                            {isBackfill && (
                              <span className="rounded-full bg-amber-100 dark:bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-300">
                                Reconstructed snapshot
                              </span>
                            )}
                            {isSummaryOnlyWorkflow && (
                              <span className="rounded-full bg-slate-100 dark:bg-white/10 px-2 py-0.5 text-[10px] font-medium text-slate-600 dark:text-slate-300">
                                Summary only — full result not saved
                              </span>
                            )}
                          </div>
                          {event.description && <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">{event.description}</p>}
                          {deleted && <p className="mt-1 text-xs text-gray-400">This item is no longer available.</p>}
                          <time className="block mt-1 text-xs text-gray-400" dateTime={event.created_at}>
                            {new Date(event.created_at).toLocaleString()}
                          </time>
                        </div>
                        <div className="flex gap-1 shrink-0">
                          {canNavigate && (
                            <button
                              type="button"
                              disabled={openingDeliverableId === deliverableId}
                              onClick={() => navigate(event)}
                              className="rounded-lg px-3 py-1.5 text-xs font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-blue-500/10 disabled:opacity-50"
                            >
                              {deliverableId ? (openingDeliverableId === deliverableId ? 'Opening…' : 'View result') : 'Open'}
                            </button>
                          )}
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void remove(event.id)}
                            className="p-2 rounded-lg text-gray-400 hover:text-red-600 hover:bg-red-50 disabled:opacity-50"
                            title="Remove event"
                            aria-label="Remove activity"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </article>
                    );
                  })}
                </div>
              </section>
            ))}
          </div>
        )}
        {hasMore && (
          <div className="text-center">
            <button
              type="button"
              disabled={loading}
              onClick={() => void load(true)}
              className="rounded-xl border border-gray-200 dark:border-white/10 px-4 py-2 text-sm font-semibold disabled:opacity-50"
            >
              {loading ? 'Loading…' : 'Load more'}
            </button>
          </div>
        )}
      </div>

      {/* Deliverable detail viewer modal */}
      {activeDeliverable && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={activeDeliverable.title}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm"
          onClick={() => setActiveDeliverable(null)}
        >
          <div
            className="flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl dark:border-white/10 dark:bg-[#0d182d]"
            onClick={e => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-5 py-4 dark:border-white/10">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-[11px]">
                  <span className="rounded-full bg-indigo-500/10 px-2 py-0.5 font-bold text-indigo-700 dark:text-indigo-300">
                    {workflowTypeLabel[activeDeliverable.workflow_type] || activeDeliverable.workflow_type}
                  </span>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 font-semibold text-slate-600 dark:bg-white/10 dark:text-slate-300">
                    {activeDeliverable.status}
                  </span>
                  {activeDeliverable.created_at && (
                    <span className="text-slate-400">{new Date(activeDeliverable.created_at).toLocaleString()}</span>
                  )}
                </div>
                <h2 className="mt-1.5 text-lg font-bold text-slate-900 dark:text-white">{activeDeliverable.title}</h2>
                {activeDeliverable.workflow_execution_id && (
                  <p className="mt-0.5 font-mono text-[10.5px] text-slate-400">
                    Execution ID: {activeDeliverable.workflow_execution_id}
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setActiveDeliverable(null)}
                aria-label="Close deliverable viewer"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-white/10 dark:hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4 text-xs">
              {activeDeliverable.question && (
                <div className="rounded-xl bg-slate-50 p-3 dark:bg-white/5">
                  <span className="block text-[10px] font-bold uppercase tracking-wider text-slate-400">Research Question</span>
                  <p className="mt-1 text-slate-800 dark:text-slate-200">{activeDeliverable.question}</p>
                </div>
              )}

              <div className="flex flex-wrap gap-2 text-[11px] text-slate-600 dark:text-slate-300">
                <span className="rounded-lg border border-slate-200 px-2.5 py-1 dark:border-white/10">
                  Papers scoped: {activeDeliverable.scoped_paper_ids.length}
                </span>
                <span className="rounded-lg border border-slate-200 px-2.5 py-1 dark:border-white/10">
                  Citations: {validatedActiveCitations.length}
                </span>
                {typeof activePayload?.scope_coverage?.evidence_item_count === 'number' && (
                  <span className="rounded-lg border border-slate-200 px-2.5 py-1 dark:border-white/10">
                    Evidence items: {activePayload.scope_coverage.evidence_item_count}
                  </span>
                )}
                {typeof activePayload?.model_metadata?.ranking === 'string' && (
                  <span className="rounded-lg border border-slate-200 px-2.5 py-1 dark:border-white/10">
                    Ranking: {activePayload.model_metadata.ranking === 'gemini' ? 'Gemini (consented)' : 'Local'}
                  </span>
                )}
              </div>

              {Array.isArray(activePayload?.gap_candidates) && activePayload.gap_candidates.length > 0 && (
                <div className="space-y-2.5">
                  <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-400">Findings &amp; Classifications</h3>
                  {activePayload.gap_candidates.map(gap => {
                    const independentPapers = Array.isArray(gap.supporting_papers) ? gap.supporting_papers.length : 0;
                    const passageCount = Array.isArray(gap.citation_ids) ? gap.citation_ids.length : 0;
                    return (
                      <div key={gap.gap_id} className="rounded-xl border border-slate-200 p-3.5 space-y-1.5 dark:border-white/10">
                        <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                          <span className="rounded-full bg-blue-500/10 px-2 py-0.5 font-bold text-blue-700 dark:text-blue-300">
                            {gap.gap_status.replace(/_/g, ' ')}
                          </span>
                          <span className="rounded-full bg-slate-100 px-2 py-0.5 font-semibold uppercase text-slate-600 dark:bg-white/10 dark:text-slate-300">
                            Strength: {gap.evidence_strength}
                          </span>
                          {passageCount > 0 && (
                            <span className="text-slate-400">
                              {passageCount} passage{passageCount === 1 ? '' : 's'} · {independentPapers} independent paper{independentPapers === 1 ? '' : 's'}
                            </span>
                          )}
                        </div>
                        <p className="font-bold text-slate-900 dark:text-white">{gap.title}</p>
                        <p className="leading-relaxed text-slate-600 dark:text-slate-300">{gap.description}</p>
                        {gap.citation_ids?.length > 0 && (
                          <div className="space-y-1 pt-1">
                            {gap.citation_ids.map((cid, idx) => {
                              const cit = activeCitationsById.get(cid);
                              const aligned = Boolean(
                                cit &&
                                gap.supporting_papers?.includes(cit.paper_id) &&
                                (!Array.isArray(gap.supporting_passages) || gap.supporting_passages[idx] === cit.supporting_passage),
                              );
                              if (!aligned || !cit) {
                                return (
                                  <p key={cid} className="text-[10.5px] text-amber-700 dark:text-amber-300">
                                    [{cid}] Citation could not be verified against stored source passages.
                                  </p>
                                );
                              }
                              return (
                                <p key={cid} className="text-[10.5px] text-slate-500 dark:text-slate-400">
                                  [{cid}] {cit.title}{cit.year ? ` (${cit.year})` : ''}
                                  {cit.page != null ? ` · Page ${cit.page}` : ''}
                                  {cit.section ? ` · ${cit.section}` : ''}
                                  {` · Passage ${cit.chunk_id}`}
                                </p>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              {(validatedActiveCitations.length > 0 || omittedCitationCount > 0) && (
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-[11px] font-bold uppercase tracking-wider text-slate-400">Evidence Passages &amp; Citations</h3>
                    {omittedCitationCount > 0 && (
                      <span className="text-[10.5px] font-medium text-amber-700 dark:text-amber-300">
                        {omittedCitationCount} unverified citation{omittedCitationCount === 1 ? '' : 's'} omitted
                      </span>
                    )}
                  </div>
                  {validatedActiveCitations.map(cit => (
                    <div key={`${cit.paper_id}-${cit.chunk_id}-${cit.index}`} className="rounded-xl border border-blue-100 bg-blue-50/50 p-3 space-y-1 dark:border-blue-900/60 dark:bg-blue-950/30">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-bold text-blue-800 dark:text-blue-300">
                          [S{cit.index}] {cit.title}{cit.year ? ` (${cit.year})` : ''}
                        </span>
                        <div className="flex items-center gap-2 text-[10.5px]">
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedPaperId(cit.paper_id);
                              setActiveDeliverable(null);
                              setActivePage('details');
                            }}
                            className="font-semibold text-blue-600 hover:underline dark:text-blue-400"
                          >
                            Open paper
                          </button>
                          {(cit.doi_url || cit.url) && (
                            <a
                              href={cit.doi_url || cit.url || undefined}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 text-blue-600 hover:underline dark:text-blue-400"
                            >
                              <ExternalLink className="h-3 w-3" /> Source
                            </a>
                          )}
                        </div>
                      </div>
                      <p className="break-all text-[10.5px] text-slate-500 dark:text-slate-400">
                        {cit.page != null && `Page ${cit.page} · `}{cit.section && `${cit.section} · `}Passage {cit.chunk_id}
                      </p>
                      <p className="whitespace-pre-wrap break-words leading-relaxed text-slate-700 dark:text-slate-200">&ldquo;{cit.supporting_passage}&rdquo;</p>
                    </div>
                  ))}
                </div>
              )}

              {Array.isArray(activePayload?.limitations) && activePayload.limitations.length > 0 && (
                <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-3 dark:border-amber-800/60 dark:bg-amber-950/30">
                  <span className="block text-[10px] font-bold uppercase tracking-wider text-amber-800 dark:text-amber-300">Limitations</span>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4 text-amber-900 dark:text-amber-200">
                    {activePayload.limitations.map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-slate-200 px-5 py-3 dark:border-white/10">
              {activeDeliverable.workflow_type === 'research_gap_analysis' && (
                <button
                  type="button"
                  onClick={() => reopenInGapAnalysis(activeDeliverable)}
                  className="rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-blue-700"
                >
                  Open in Gap Analysis
                </button>
              )}
              <button
                type="button"
                onClick={() => setActiveDeliverable(null)}
                className="rounded-xl border border-slate-200 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-white/10 dark:text-slate-200 dark:hover:bg-white/10"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
