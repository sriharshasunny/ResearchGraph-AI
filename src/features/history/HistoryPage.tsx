import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Activity, ArrowLeft, BookOpen, Clock, FileText, GitCompare, History, Layers3, MessageSquare, Search, Trash2 } from 'lucide-react';
import { useApp } from '../../context/AppContext';
import { useFeedback } from '../../context/feedbackStore';
import {
  backfillActivityHistory,
  clearActivityEvents,
  deleteActivityEvent,
  getActivitySummary,
  listActivityEvents,
  type ResearchActivityEvent,
  type ResearchActivitySummary,
} from '../../services/api';

const categories = ['All', 'workspace', 'paper', 'search', 'chat', 'research', 'organization'] as const;
const categoryTitle: Record<string, string> = {
  workspace: 'Workspaces',
  paper: 'Papers',
  search: 'Searches',
  chat: 'Chat',
  research: 'Research',
  organization: 'Organization',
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

export const HistoryPage: React.FC = () => {
  const { setActivePage, setSearchQuery, setSelectedPaperId, setActiveWorkspaceId } = useApp();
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
    setLoading(true); setError('');
    try {
      const result = await listActivityEvents({
        limit: 50,
        cursor: append ? cursor.current || undefined : undefined,
        category: category === 'All' ? undefined : category,
        search: search.trim() || undefined,
        from: dateFrom || undefined,
        to: dateTo || undefined,
      });
      setEvents(previous => append ? [...previous, ...result.events] : result.events);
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

  useEffect(() => {
    cursor.current = null;
    const timer = window.setTimeout(() => { void load(false); }, search ? 250 : 0);
    return () => window.clearTimeout(timer);
  }, [category, search, dateFrom, dateTo, load]);

  const groups = useMemo(() => {
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const yesterday = new Date(today); yesterday.setDate(today.getDate() - 1);
    const week = new Date(today); week.setDate(today.getDate() - 7);
    const grouped = new Map<string, ResearchActivityEvent[]>();
    events.forEach(event => {
      const date = new Date(event.created_at); const day = new Date(date); day.setHours(0, 0, 0, 0);
      const key = day >= today ? 'Today' : day >= yesterday ? 'Yesterday' : date >= week ? 'Last 7 days' : 'Older';
      grouped.set(key, [...(grouped.get(key) || []), event]);
    });
    return [...grouped.entries()];
  }, [events]);

  const remove = async (id: string) => {
    setBusy(true); setError('');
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

  const clear = async () => {
    await confirm({
      title: 'Clear research activity history?',
      description: 'This removes timeline events only. Your papers, workspaces, sessions, and messages will remain.',
      confirmLabel: 'Clear history',
      variant: 'destructive',
      onConfirm: async () => {
        setBusy(true); setError('');
        try {
          await clearActivityEvents();
          setEvents([]); cursor.current = null; setHasMore(false);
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
    setBackfilling(true); setError('');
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
    if (event.paper_id) { setSelectedPaperId(event.paper_id); setActivePage('details'); }
    else if (event.workspace_id) { setActiveWorkspaceId(event.workspace_id); setActivePage('workspace'); }
    else if (event.session_id) { sessionStorage.setItem('researchgraph.resumeSessionId', event.session_id); setActivePage('chat'); }
    else if ((event.event_type === 'paper_search_performed') && typeof event.metadata.query === 'string') { setSearchQuery(event.metadata.query); setActivePage('search'); }
    else if (event.event_type === 'graph_opened' || event.event_type === 'graph_search_performed' || event.event_type === 'graph_exploration_performed') { setActivePage('graph'); }
  };

  const existingRecordTotal = summary ? summary.paper_count + summary.workspace_count + summary.session_count : 0;
  const showBackfillOffer = !loading && !hasFilters && existingRecordTotal > 0 && (summary?.total_activities ?? events.length) === 0;

  return <main className="w-full min-h-[calc(100vh-64px)] overflow-x-hidden px-4 sm:px-6 lg:px-8 py-6 pb-24">
    <div className="max-w-[1420px] mx-auto space-y-5">
      <header className="rg-glass-elevated rounded-2xl p-5 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <button onClick={() => setActivePage('dashboard')} className="p-2 rounded-xl hover:bg-gray-100 dark:hover:bg-white/10" aria-label="Back"><ArrowLeft className="w-4 h-4" /></button>
            <div>
              <h1 className="text-xl sm:text-2xl font-bold text-gray-900 dark:text-white flex items-center gap-2"><Clock className="w-5 h-5 text-blue-600" />Research Activity</h1>
              <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">A timeline of actions recorded across your research workspace.</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {existingRecordTotal > 0 && (
              <button disabled={busy || backfilling} onClick={() => void handleBackfill()} className="inline-flex items-center gap-2 rounded-xl border border-blue-200 dark:border-blue-500/30 px-3 py-2 text-sm font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-blue-500/10 disabled:opacity-50">
                <History className="w-4 h-4" />
                {backfilling ? 'Importing…' : 'Sync creation history'}
              </button>
            )}
            {(events.length > 0 || (summary?.total_activities ?? 0) > 0) && (
              <button disabled={busy} onClick={() => void clear()} className="inline-flex items-center gap-2 rounded-xl border border-red-200 px-3 py-2 text-sm font-semibold text-red-600 hover:bg-red-50 disabled:opacity-50"><Trash2 className="w-4 h-4" />Clear history</button>
            )}
          </div>
        </div>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {[
            ['Total activities', summary ? summary.total_activities : events.length, hasFilters && summary ? `${summary.filtered_activities} matching filters` : `${events.length} shown`],
            ['Papers', summary ? summary.paper_count : '—', 'In your library'],
            ['Workspaces', summary ? summary.workspace_count : '—', 'Active workspaces'],
            ['Research sessions', summary ? summary.session_count : '—', 'Saved conversations'],
          ].map(([label, count, hint]) => (
            <div key={String(label)} className="rounded-xl border border-gray-200/70 dark:border-white/10 p-3">
              <div className="text-xs text-gray-500">{label}</div>
              <div className="text-xl font-bold text-gray-900 dark:text-white">{count}</div>
              <div className="text-[11px] text-gray-400 mt-0.5">{hint}</div>
            </div>
          ))}
        </div>
        <div className="flex flex-col lg:flex-row gap-3 lg:items-center">
          <label className="relative flex-1"><Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" /><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search activity" className="w-full pl-9 pr-3 py-2 rounded-xl bg-white/70 dark:bg-white/5 border border-gray-200 dark:border-white/10 text-sm" /></label>
          <div className="flex items-center gap-2 text-xs text-gray-500"><input aria-label="From date" type="date" value={dateFrom} onChange={e => setDateFrom(e.target.value)} className="rounded-lg border border-gray-200 bg-white/70 px-2 py-2 dark:border-white/10 dark:bg-white/5" /><span>to</span><input aria-label="To date" type="date" value={dateTo} onChange={e => setDateTo(e.target.value)} className="rounded-lg border border-gray-200 bg-white/70 px-2 py-2 dark:border-white/10 dark:bg-white/5" /></div>
          <div className="flex gap-1 overflow-x-auto">{categories.map(item => {
            const catCount = item === 'All' ? summary?.total_activities : summary?.by_category?.[item];
            return <button key={item} onClick={() => setCategory(item)} className={`px-3 py-2 rounded-lg text-xs font-semibold whitespace-nowrap ${category === item ? 'bg-blue-600 text-white' : 'hover:bg-gray-100 dark:hover:bg-white/10 text-gray-600 dark:text-gray-300'}`}>
              {item === 'All' ? item : categoryTitle[item]}
              {typeof catCount === 'number' && <span className="ml-1.5 opacity-75">{catCount}</span>}
            </button>;
          })}</div>
        </div>
      </header>
      {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div>}
      {loading && events.length === 0 ? <div className="rg-glass rounded-2xl p-8 text-sm text-gray-500">Loading activity…</div> : groups.length === 0 ? (
        <div className="rg-glass rounded-2xl p-12 text-center">
          <Activity className="w-8 h-8 text-gray-400 mx-auto mb-3" />
          <h2 className="font-semibold text-gray-900 dark:text-white">{hasFilters ? 'No matching activity' : 'No activity yet'}</h2>
          <p className="mt-1 text-sm text-gray-500">
            {showBackfillOffer
              ? 'Your existing papers, workspaces, and sessions have original creation timestamps that can be imported as clearly-labeled snapshots.'
              : 'Completed research actions will appear here automatically.'}
          </p>
          {showBackfillOffer && (
            <button disabled={backfilling} onClick={() => void handleBackfill()} className="mt-4 inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50">
              <History className="w-4 h-4" />
              {backfilling ? 'Importing…' : 'Import creation history'}
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-5">{groups.map(([group, rows]) => <section key={group}><h2 className="px-1 mb-2 text-xs font-bold uppercase tracking-wider text-gray-500">{group}</h2><div className="rg-glass rounded-2xl divide-y divide-gray-200/60 dark:divide-white/10 overflow-hidden">{rows.map(event => {
          const deleted = event.event_type === 'research_session_deleted' || event.event_type === 'workspace_deleted' || event.event_type === 'paper_removed_from_workspace' || event.event_type === 'workspace_folder_deleted' || event.event_type === 'workspace_milestone_deleted';
          const isBackfill = event.metadata?.source === 'backfill';
          const canNavigate = !deleted && Boolean(event.paper_id || event.workspace_id || event.session_id || (event.event_type === 'paper_search_performed' && event.metadata.query) || event.event_type.startsWith('graph_'));
          return <article key={event.id} className="p-4 flex items-start gap-3">
            <div className="h-9 w-9 rounded-xl bg-gray-100 dark:bg-white/5 flex items-center justify-center shrink-0">{iconFor(event.category)}</div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-semibold text-sm text-gray-900 dark:text-white">{event.title}</h3>
                <span className="text-[11px] text-gray-500">{categoryTitle[event.category] || event.category}</span>
                {event.status && <span className={`text-[11px] ${event.status === 'failed' ? 'text-red-600 dark:text-red-400 font-medium' : 'text-gray-500'}`}>{event.status}</span>}
                {isBackfill && <span className="rounded-full bg-amber-100 dark:bg-amber-500/15 px-2 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-300">Reconstructed snapshot</span>}
              </div>
              {event.description && <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">{event.description}</p>}
              {deleted && <p className="mt-1 text-xs text-gray-400">This item is no longer available.</p>}
              <time className="block mt-1 text-xs text-gray-400" dateTime={event.created_at}>{new Date(event.created_at).toLocaleString()}</time>
            </div>
            <div className="flex gap-1 shrink-0">
              {canNavigate && <button onClick={() => navigate(event)} className="rounded-lg px-3 py-1.5 text-xs font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-blue-500/10">Open</button>}
              <button disabled={busy} onClick={() => void remove(event.id)} className="p-2 rounded-lg text-gray-400 hover:text-red-600 hover:bg-red-50 disabled:opacity-50" title="Remove event" aria-label="Remove activity"><Trash2 className="w-4 h-4" /></button>
            </div>
          </article>;
        })}</div></section>)}</div>
      )}
      {hasMore && <div className="text-center"><button disabled={loading} onClick={() => void load(true)} className="rounded-xl border border-gray-200 dark:border-white/10 px-4 py-2 text-sm font-semibold disabled:opacity-50">{loading ? 'Loading…' : 'Load more'}</button></div>}
    </div>
  </main>;
};
