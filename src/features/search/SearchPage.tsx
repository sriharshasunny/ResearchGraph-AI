import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useApp } from '../../context/AppContext';
import { useFeedback } from '../../context/feedbackStore';
import { getPaperIngestionStatus, ingestPaper, searchPapers, recordActivityEvent } from '../../services/api';
import type { IngestionStatus } from '../../services/api';
import type { Paper } from '../../types';
import {
  ArrowUpRight, BookOpen, Bookmark, Check, ChevronDown, ExternalLink,
  FileSearch, GitCompare, LoaderCircle, MessageSquareText, RotateCcw,
  Search, SlidersHorizontal, Sparkles, X, Database,
} from 'lucide-react';

type SortOrder = 'relevance' | 'newest' | 'citations';

const suggestions = [
  'Self-supervised learning for plant disease detection',
  'Vision Transformers for medical image classification',
  'Graph neural networks for cybersecurity',
  'Retrieval-augmented generation using knowledge graphs',
];

const formatAuthors = (authors: string[]) => authors.length > 5
  ? `${authors.slice(0, 5).join(', ')} et al.`
  : authors.join(', ');

export const SearchPage: React.FC = () => {
  const {
    searchQuery, setSearchQuery, savedPaperIds, toggleSavedPaper,
    setSelectedPaperId, setActivePage, comparisonPaperIds,
    toggleComparisonPaper, clearComparison, addSearchResults,
    activeWorkspace, addPaperToWorkspaceState,
  } = useApp();
  const { notify } = useFeedback();

  const [query, setQuery] = useState(searchQuery);
  const [submittedQuery, setSubmittedQuery] = useState(searchQuery.trim());
  const [year, setYear] = useState('');
  const [author, setAuthor] = useState('');
  const [venue, setVenue] = useState('');
  const [openAccessOnly, setOpenAccessOnly] = useState(false);
  const [sort, setSort] = useState<SortOrder>('relevance');
  const [papers, setPapers] = useState<Paper[]>([]);
  const [totalCount, setTotalCount] = useState<number | undefined>(undefined);
  const [currentPage, setCurrentPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [hasSearched, setHasSearched] = useState(Boolean(searchQuery.trim()));
  const [retryToken, setRetryToken] = useState(0);
  const [ingestion, setIngestion] = useState<Record<string, IngestionStatus>>({});
  const [ingestingId, setIngestingId] = useState<string | null>(null);
  const [ingestionError, setIngestionError] = useState<string | null>(null);
  const pollCount = useRef(0);
  const ingestionNoticeKeys = useRef(new Set<string>());
  const searchIntentKey = useRef(`search-${crypto.randomUUID()}`);
  const recordedSearchIntent = useRef(false);

  const startIngestion = async (paper: Paper, preferredSourceUrl?: string) => {
    setIngestingId(paper.id);
    setIngestionError(null);
    try {
      const status = await ingestPaper(paper.id, preferredSourceUrl ? { preferredSourceUrl } : undefined);
      setIngestion(previous => ({ ...previous, [paper.id]: status }));
      if (status.status === 'ready') {
        notify({
          type: 'success',
          title: status.recovered_from_alternate ? 'PDF recovered & indexed' : 'Paper indexing complete',
          description: status.recovered_from_alternate && status.winning_provider
            ? `Recovered from ${status.winning_provider}. “${paper.title}” is ready for research.`
            : `“${paper.title}” is ready for research.`,
        });
      } else if (status.status === 'abstract_only') {
        notify({
          type: 'warning',
          title: 'Direct PDF unavailable',
          description: status.retrieval_message || 'Full text was unavailable; abstract metadata remains searchable.',
        });
      } else if (status.status === 'failed') {
        notify({
          type: 'error',
          title: 'PDF retrieval failed',
          description: status.retrieval_message || status.error || 'The paper could not be indexed.',
        });
      } else {
        notify({
          type: 'info',
          title: status.retrieval_status === 'trying_alternatives' ? 'Trying alternate PDF sources' : 'Paper indexing started',
          description: status.retrieval_message || 'ResearchGraph is preparing this paper for search.',
        });
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Paper indexing could not be started.';
      setIngestionError(message);
      notify({ type: 'error', title: 'Could not start paper indexing', description: message });
    } finally {
      setIngestingId(null);
    }
  };

  useEffect(() => {
    const activeIds = Object.entries(ingestion).filter(([, value]) => !['ready', 'abstract_only', 'failed', 'discovered'].includes(value.status)).map(([id]) => id);
    if (!activeIds.length) { pollCount.current = 0; return; }
    const timer = window.setInterval(() => {
      pollCount.current += 1;
      if (pollCount.current > 100) { window.clearInterval(timer); return; }
      void Promise.all(activeIds.map(async id => {
        const current = ingestion[id];
        try {
          const next = await getPaperIngestionStatus(current.canonical_paper_id || id);
          setIngestion(previous => ({ ...previous, [id]: next }));
          if (['ready', 'abstract_only', 'failed'].includes(next.status)) {
            const noticeKey = `${next.canonical_paper_id || id}:${next.status}`;
            if (!ingestionNoticeKeys.current.has(noticeKey)) {
              ingestionNoticeKeys.current.add(noticeKey);
              const title = papers.find(paper => paper.id === id)?.title || 'This paper';
              if (next.status === 'ready') {
                notify({ type: 'success', title: 'Paper indexing complete', description: `“${title}” is ready for research.` });
              } else if (next.status === 'abstract_only') {
                notify({ type: 'warning', title: 'Paper partially indexed', description: 'Full text was unavailable; abstract metadata remains searchable.' });
              } else {
                notify({ type: 'error', title: 'Paper indexing failed', description: next.error || `“${title}” could not be indexed.` });
              }
            }
          }
        } catch { /* Keep the last known state. */ }
      }));
    }, 3000);
    return () => window.clearInterval(timer);
  }, [ingestion, notify, papers]);

  // Home and navbar searches arrive through the existing shared query state.
  useEffect(() => {
    if (searchQuery.trim() && searchQuery.trim() !== submittedQuery) {
      searchIntentKey.current = `search-${crypto.randomUUID()}`;
      recordedSearchIntent.current = false;
      setQuery(searchQuery);
      setSubmittedQuery(searchQuery.trim());
      setHasSearched(true);
    }
  }, [searchQuery, submittedQuery]);

  useEffect(() => {
    if (!submittedQuery) {
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(false);
    searchPapers(submittedQuery, {
      year: year ? Number(year) : undefined,
      openAccessOnly,
      sort,
      page: currentPage,
    }, controller.signal)
      .then(({ papers: results, totalCount: count }) => {
        if (controller.signal.aborted) return;
        setPapers(previous => currentPage === 1
          ? results
          : [...previous, ...results.filter(result => !previous.some(paper => paper.id === result.id))]);
        setTotalCount(count);
        addSearchResults(results);
        if (currentPage === 1 && !recordedSearchIntent.current) {
          recordedSearchIntent.current = true;
          void recordActivityEvent({ event_type: 'paper_search_performed', title: 'Searched research papers', metadata: { query: submittedQuery }, idempotency_key: searchIntentKey.current }).catch(() => undefined);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setPapers([]);
          setError(true);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [submittedQuery, year, openAccessOnly, sort, currentPage, retryToken, addSearchResults]);

  const venues = useMemo(() => Array.from(new Set(papers.map(paper => paper.venue).filter((item): item is string => Boolean(item)))).sort(), [papers]);
  const filteredPapers = useMemo(() => papers.filter(paper => {
    const authorMatches = !author.trim() || paper.authors.some(name => name.toLowerCase().includes(author.trim().toLowerCase()));
    const venueMatches = !venue || paper.venue === venue;
    return authorMatches && venueMatches;
  }), [papers, author, venue]);

  const submitSearch = (event?: React.FormEvent) => {
    event?.preventDefault();
    const nextQuery = query.trim();
    searchIntentKey.current = `search-${crypto.randomUUID()}`;
    recordedSearchIntent.current = false;
    setHasSearched(Boolean(nextQuery));
    setSearchQuery(nextQuery);
    setSubmittedQuery(nextQuery);
    setCurrentPage(1);
  };

  const runSuggestion = (suggestion: string) => {
    searchIntentKey.current = `search-${crypto.randomUUID()}`;
    recordedSearchIntent.current = false;
    setQuery(suggestion);
    setSearchQuery(suggestion);
    setSubmittedQuery(suggestion);
    setHasSearched(true);
    setCurrentPage(1);
  };

  const clearSearch = () => {
    setQuery('');
    setSubmittedQuery('');
    setSearchQuery('');
    setHasSearched(false);
    setCurrentPage(1);
    setPapers([]);
    setTotalCount(undefined);
    setLoading(false);
    setError(false);
  };

  const clearFilters = () => {
    setYear('');
    setAuthor('');
    setVenue('');
    setOpenAccessOnly(false);
    setSort('relevance');
    setCurrentPage(1);
  };

  const openPaper = (paper: Paper) => {
    setSelectedPaperId(paper.id);
    setActivePage('details');
  };

  const askAboutPaper = (paper: Paper) => {
    setSelectedPaperId(paper.id);
    const context = [
      `Help me analyze this research paper: ${paper.title}.`,
      paper.authors.length ? `Authors: ${paper.authors.join(', ')}.` : '',
      paper.year ? `Year: ${paper.year}.` : '',
      paper.source ? `Source: ${paper.source}.` : '',
      paper.doi ? `DOI: ${paper.doi}.` : '',
      paper.url ? `Paper URL: ${paper.url}.` : '',
      paper.abstract && paper.abstract !== 'Abstract not available.' ? `Abstract: ${paper.abstract}` : '',
    ].filter(Boolean).join('\n');
    setSearchQuery(context);
    setActivePage('chat');
  };

  const hasFilters = Boolean(year || author || venue || openAccessOnly || sort !== 'relevance');

  return (
    <div className="min-h-full overflow-x-hidden px-4 py-6 sm:px-6 lg:px-8 lg:py-8 bg-transparent transition-colors duration-200">
      <div className="mx-auto max-w-[1620px] space-y-6">
        <header className="rg-glass-elevated rounded-2xl px-6 py-5 flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="mb-2 inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-blue-700 dark:text-blue-400">
              <FileSearch className="h-4 w-4" /> Research library
            </div>
            <h1 className="text-[26px] font-bold tracking-tight text-slate-950 dark:text-white sm:text-[30px]">Research Search</h1>
            <p className="mt-1 max-w-2xl text-sm leading-6 text-slate-600 dark:text-slate-300">Discover academic papers, explore research methods and find connections across published studies.</p>
          </div>
          <div className="rg-glass-subtle inline-flex items-center gap-2 rounded-full px-3.5 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200">
            <span className="h-2 w-2 rounded-full bg-blue-500" /> Indexed by OpenAlex
          </div>
        </header>

        <section className="rg-glass-elevated rounded-2xl p-4 sm:p-5 transition-colors duration-200">
          <form role="search" onSubmit={submitSearch} className="rg-glass-subtle flex min-h-[54px] items-center gap-3 rounded-xl px-3 focus-within:border-blue-400 dark:focus-within:border-blue-500 focus-within:ring-4 focus-within:ring-blue-100/80 dark:focus-within:ring-blue-500/20 sm:px-4 transition-all">
            <Search aria-hidden="true" className="h-[18px] w-[18px] shrink-0 text-slate-400 dark:text-slate-500" />
            <input
              aria-label="Search papers, topics, authors, methods or datasets"
              value={query}
              onChange={event => setQuery(event.target.value)}
              placeholder="Search papers, research topics, authors, methods or datasets..."
              className="min-w-0 flex-1 bg-transparent py-3 text-sm text-slate-900 dark:text-white outline-none placeholder:text-slate-400 dark:placeholder:text-slate-500"
            />
            {query && <button type="button" aria-label="Clear search input" onClick={() => setQuery('')} className="rounded-md p-1 text-slate-400 dark:text-slate-500 hover:bg-slate-200 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-slate-200"><X className="h-4 w-4" /></button>}
            <button type="submit" disabled={!query.trim() || loading} className="inline-flex h-10 shrink-0 items-center gap-2 rounded-lg bg-blue-600 px-4 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-55">
              {loading ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
              <span className="hidden sm:inline">Search</span>
            </button>
          </form>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <span className="mr-1 text-xs font-medium text-slate-500 dark:text-slate-400">Try</span>
            {suggestions.map(suggestion => (
              <button key={suggestion} type="button" onClick={() => runSuggestion(suggestion)} className="rounded-full border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-1.5 text-left text-xs text-slate-600 dark:text-slate-300 transition hover:border-blue-300 dark:hover:border-blue-500 hover:bg-blue-50 dark:hover:bg-slate-700 hover:text-blue-700 dark:hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-400">
                {suggestion}
              </button>
            ))}
          </div>
        </section>

        {hasSearched && <section aria-label="Search filters" className="rg-glass rounded-2xl p-4 sm:p-5 transition-colors duration-200">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-white"><SlidersHorizontal className="h-4 w-4 text-blue-600 dark:text-blue-400" /> Refine results</div>
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex min-w-[130px] flex-col gap-1 text-xs font-medium text-slate-600 dark:text-slate-400">
              Publication year
              <select value={year} onChange={event => { setYear(event.target.value); setCurrentPage(1); }} className="h-10 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 text-sm text-slate-800 dark:text-slate-200 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100">
                <option value="">Any year</option>
                {Array.from({ length: 30 }, (_, index) => new Date().getFullYear() - index).map(value => <option key={value} value={value}>{value}</option>)}
              </select>
            </label>
            <label className="flex min-w-[180px] flex-1 flex-col gap-1 text-xs font-medium text-slate-600 dark:text-slate-400">
              Author
              <input value={author} onChange={event => setAuthor(event.target.value)} placeholder="Filter returned authors" className="h-10 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 text-sm text-slate-800 dark:text-slate-200 outline-none placeholder:text-slate-400 dark:placeholder:text-slate-500 focus:border-blue-400 focus:ring-2 focus:ring-blue-100" />
            </label>
            <label className="flex min-w-[180px] flex-1 flex-col gap-1 text-xs font-medium text-slate-600 dark:text-slate-400">
              Publication / venue
              <select value={venue} onChange={event => setVenue(event.target.value)} disabled={!venues.length} className="h-10 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 text-sm text-slate-800 dark:text-slate-200 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100 disabled:bg-slate-50 dark:disabled:bg-slate-900 disabled:text-slate-400">
                <option value="">All returned venues</option>
                {venues.map(value => <option key={value} value={value}>{value}</option>)}
              </select>
            </label>
            <label className="flex min-w-[150px] flex-col gap-1 text-xs font-medium text-slate-600 dark:text-slate-400">
              Sort by
              <select value={sort} onChange={event => { setSort(event.target.value as SortOrder); setCurrentPage(1); }} className="h-10 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 text-sm text-slate-800 dark:text-slate-200 outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100">
                <option value="relevance">Relevance</option><option value="newest">Newest</option><option value="citations">Citation count</option>
              </select>
            </label>
            <label className="flex h-10 cursor-pointer items-center gap-2 rounded-lg border border-slate-200 dark:border-slate-700 px-3 text-sm text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800">
              <input type="checkbox" checked={openAccessOnly} onChange={event => { setOpenAccessOnly(event.target.checked); setCurrentPage(1); }} className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500" /> Open access
            </label>
            {hasFilters && <button type="button" onClick={clearFilters} className="h-10 px-2 text-sm font-medium text-blue-700 dark:text-blue-400 hover:text-blue-900 dark:hover:text-blue-300">Clear filters</button>}
          </div>
        </section>}

        {!hasSearched ? (
          <section className="rg-glass rounded-2xl border-dashed px-5 py-12 text-center sm:py-16 transition-colors duration-200">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-500/10 text-blue-700 dark:text-blue-300"><Sparkles className="h-6 w-6" /></div>
            <h2 className="mt-4 text-xl font-semibold tracking-tight text-slate-900 dark:text-white">Find your next research breakthrough.</h2>
            <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-slate-600 dark:text-slate-300">Search published studies to explore methods, datasets and discoveries in your field.</p>
          </section>
        ) : <section aria-live="polite" className="space-y-3">
          <div className="flex flex-wrap items-end justify-between gap-3 px-1">
            <div>
              <h2 className="text-lg font-semibold text-slate-900 dark:text-white">Results for <span className="text-blue-700 dark:text-blue-400">“{submittedQuery}”</span></h2>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{loading ? 'Searching academic sources…' : error ? 'Search could not be completed' : `${filteredPapers.length} ${filteredPapers.length === 1 ? 'paper' : 'papers'} loaded from OpenAlex${totalCount !== undefined && !author.trim() && !venue ? ` · ${totalCount.toLocaleString()} total matches` : ''}`}</p>
            </div>
            <button type="button" onClick={clearSearch} className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium text-slate-600 dark:text-slate-400 hover:bg-white dark:hover:bg-slate-800 hover:text-blue-700 dark:hover:text-blue-400"><X className="h-3.5 w-3.5" /> Clear search</button>
          </div>

          {comparisonPaperIds.length > 0 && <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-blue-950 px-4 py-3 text-white border border-blue-800/40">
            <div className="flex items-center gap-2 text-sm"><span className="flex h-6 min-w-6 items-center justify-center rounded-full bg-blue-600 px-1 text-xs font-bold">{comparisonPaperIds.length}</span> papers selected for comparison</div>
            <div className="flex items-center gap-2"><button type="button" onClick={() => setActivePage('compare')} className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold hover:bg-blue-500"><GitCompare className="h-3.5 w-3.5" /> Open comparison</button><button type="button" onClick={clearComparison} className="rounded p-2 text-blue-200 hover:bg-white/10 hover:text-white" aria-label="Clear comparison selection"><X className="h-4 w-4" /></button></div>
          </div>}

          {ingestionError && <div role="alert" className="rounded-xl border border-rose-200 dark:border-rose-900/60 bg-rose-50 dark:bg-rose-950/40 px-4 py-3 text-sm text-rose-800 dark:text-rose-300">{ingestionError}</div>}

          {loading && papers.length === 0 ? Array.from({ length: 3 }, (_, index) => <div key={index} className="animate-pulse rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#0E172A] p-5"><div className="h-4 w-3/5 rounded bg-slate-200 dark:bg-slate-800" /><div className="mt-3 h-3 w-2/5 rounded bg-slate-100 dark:bg-slate-800/60" /><div className="mt-5 h-3 w-full rounded bg-slate-100 dark:bg-slate-800/60" /><div className="mt-2 h-3 w-4/5 rounded bg-slate-100 dark:bg-slate-800/60" /></div>) : error ? <div role="alert" className="rounded-2xl border border-rose-200 dark:border-rose-900/60 bg-white dark:bg-[#0E172A] p-8 text-center">
            <h3 className="font-semibold text-slate-900 dark:text-white">Unable to retrieve papers.</h3><p className="mt-1 text-sm text-slate-600 dark:text-slate-400">Check your connection or try again in a moment.</p><button type="button" onClick={() => setRetryToken(value => value + 1)} className="mt-4 inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"><RotateCcw className="h-4 w-4" /> Try again</button>
          </div> : filteredPapers.length === 0 ? <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#0E172A] px-5 py-12 text-center">
            <Search className="mx-auto h-8 w-8 text-slate-300 dark:text-slate-600" /><h3 className="mt-3 font-semibold text-slate-900 dark:text-white">No papers found.</h3><p className="mt-1 text-sm text-slate-600 dark:text-slate-400">Try different keywords or broaden your filters.</p>{hasFilters && <button type="button" onClick={clearFilters} className="mt-4 rounded-lg border border-blue-200 dark:border-blue-800 px-3 py-2 text-sm font-medium text-blue-700 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-950/50">Clear filters</button>}
          </div> : filteredPapers.map(paper => {
            const saved = savedPaperIds.includes(paper.id);
            const compared = comparisonPaperIds.includes(paper.id);
            const inWorkspace = activeWorkspace.paperIds.includes(paper.id);
            const paperStatus = ingestion[paper.id]?.status;
            const paperIsProcessing = Boolean(paperStatus && ['metadata_available', 'downloading', 'extracting', 'indexing'].includes(paperStatus));
            return <article key={paper.id} className="rg-glass rg-glass-interactive rounded-2xl p-4 sm:p-5">
              <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0 flex-1">
                  <button type="button" onClick={() => openPaper(paper)} className="text-left text-[15px] font-semibold leading-6 text-slate-900 dark:text-white hover:text-blue-700 dark:hover:text-blue-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">{paper.title}</button>
                  <p className="mt-1 text-xs leading-5 text-slate-600 dark:text-slate-400">{paper.authors.length ? formatAuthors(paper.authors) : 'Author details unavailable'}{paper.year ? ` · ${paper.year}` : ''}{paper.venue ? ` · ${paper.venue}` : ''}</p>
                  <p className="mt-3 line-clamp-3 text-sm leading-6 text-slate-600 dark:text-slate-300">{paper.abstract !== 'Abstract not available.' ? paper.abstract : 'Abstract unavailable from the academic source.'}</p>
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {paper.source && <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-600 dark:text-slate-300">{paper.source}</span>}
                    {paper.openAccess === true && <span className="rounded-full bg-emerald-50 dark:bg-emerald-950/60 px-2.5 py-1 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">Open access</span>}
                    {paper.citationCountAvailable !== false && <span className="rounded-full bg-blue-50 dark:bg-blue-950/60 px-2.5 py-1 text-[11px] font-medium text-blue-700 dark:text-blue-300">{paper.citations.toLocaleString()} citations</span>}
                    {paper.doi && <span className="max-w-full truncate rounded-full bg-slate-50 dark:bg-slate-800/60 px-2.5 py-1 font-mono text-[10px] text-slate-500 dark:text-slate-400">DOI: {paper.doi}</span>}
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2 sm:max-w-[230px] sm:justify-end">
                  <button type="button" onClick={() => openPaper(paper)} className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-3 text-xs font-semibold text-white hover:bg-blue-700"><BookOpen className="h-3.5 w-3.5" /> Open paper</button>
                  <button type="button" onClick={() => void startIngestion(paper)} title="Indexes this publicly available scholarly paper for AI research." disabled={ingestingId === paper.id || paperIsProcessing || paperStatus === 'ready'} className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-blue-200 dark:border-blue-800/60 bg-blue-50 dark:bg-blue-950/50 px-3 text-xs font-semibold text-blue-800 dark:text-blue-300 hover:bg-blue-100 dark:hover:bg-blue-900/50 disabled:cursor-not-allowed disabled:opacity-65"><Database className="h-3.5 w-3.5" />{ingestingId === paper.id ? 'Starting…' : paperIsProcessing ? 'Processing…' : paperStatus === 'ready' ? 'Indexed' : paperStatus === 'abstract_only' ? 'Retry full text' : 'Index paper'}</button>
                  <button type="button" onClick={() => toggleSavedPaper(paper.id)} aria-label={saved ? 'Remove from saved papers' : 'Save paper'} className={`inline-flex h-9 items-center gap-1.5 rounded-lg border px-3 text-xs font-medium ${saved ? 'border-blue-200 dark:border-blue-800 bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300' : 'border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800'}`}>{saved ? <Check className="h-3.5 w-3.5" /> : <Bookmark className="h-3.5 w-3.5" />}{saved ? 'Saved' : 'Save'}</button>
                  <button type="button" onClick={() => void addPaperToWorkspaceState(paper).catch(() => undefined)} disabled={inWorkspace} className={`inline-flex h-9 items-center gap-1.5 rounded-lg border px-3 text-xs font-medium ${inWorkspace ? 'border-sky-200 dark:border-sky-800 bg-sky-50 dark:bg-sky-950/50 text-sky-700 dark:text-sky-300' : 'border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800'}`}>{inWorkspace ? 'In Workspace' : '+ Workspace'}</button>
                  <button type="button" onClick={() => toggleComparisonPaper(paper.id)} disabled={!compared && comparisonPaperIds.length >= 10} aria-pressed={compared} title={!compared && comparisonPaperIds.length >= 10 ? 'Remove a paper from the current comparison first (maximum 10)' : undefined} className={`inline-flex h-9 items-center gap-1.5 rounded-lg border px-3 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-45 ${compared ? 'border-violet-200 dark:border-violet-800 bg-violet-50 dark:bg-violet-950/50 text-violet-700 dark:text-violet-300' : 'border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800'}`}><GitCompare className="h-3.5 w-3.5" />{compared ? 'Selected' : 'Compare'}</button>
                  <button type="button" onClick={() => askAboutPaper(paper)} className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 px-3 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800"><MessageSquareText className="h-3.5 w-3.5" /> Ask AI</button>
                  {paper.url && <a href={paper.url} target="_blank" rel="noreferrer" className="inline-flex h-9 items-center gap-1.5 rounded-lg px-2 text-xs font-medium text-slate-500 dark:text-slate-400 hover:text-blue-700 dark:hover:text-blue-400" aria-label="Open original source"><ExternalLink className="h-3.5 w-3.5" /> Source</a>}
                </div>
              </div>
              {ingestion[paper.id] && (() => {
                const st = ingestion[paper.id];
                const retrievalLabel: Record<string, string> = {
                  finding_sources: 'Finding available PDF sources',
                  downloading_primary: 'Downloading from primary source',
                  trying_alternatives: 'Primary source unavailable; trying alternatives',
                  recovered_alternate: 'PDF recovered from an alternate source',
                  downloaded: 'PDF available for ingestion',
                  direct_pdf_unavailable: 'Direct PDF unavailable; source page available',
                  no_source: 'Direct PDF unavailable',
                  failed: 'Download failed; retry available',
                };
                const baseLabel: Record<string, string> = {
                  metadata_available: 'Metadata available',
                  downloading: 'Downloading full text',
                  extracting: 'Extracting text',
                  indexing: 'Creating embeddings and graph',
                  ready: 'Ready for AI research',
                  abstract_only: 'Direct PDF unavailable; abstract indexed',
                  failed: 'Download failed; retry available',
                  discovered: 'Not indexed',
                };
                const headline = (st.retrieval_status && retrievalLabel[st.retrieval_status])
                  || baseLabel[st.status]
                  || 'Queued for processing';
                const detail = st.retrieval_message || st.message || st.error;
                const articleUrl = st.source_article_url || paper.url;
                const repoUrl = st.repository_urls?.[0];
                const altCandidates = (st.pdf_candidates || []).filter(c => c.source_kind === 'direct_pdf');
                const showFallbackActions = st.status === 'failed' || st.status === 'abstract_only' || st.retrieval_status === 'direct_pdf_unavailable';
                return (
                  <div role="status" className={`mt-3 rounded-lg px-3 py-2 text-xs ${st.status === 'failed' ? 'bg-rose-50 dark:bg-rose-950/40 text-rose-800 dark:text-rose-300' : st.status === 'ready' ? 'bg-emerald-50 dark:bg-emerald-950/40 text-emerald-800 dark:text-emerald-300' : st.status === 'abstract_only' ? 'bg-amber-50 dark:bg-amber-950/40 text-amber-800 dark:text-amber-300' : 'bg-blue-50 dark:bg-blue-950/40 text-blue-800 dark:text-blue-300'}`}>
                    <span className="font-semibold">{headline}</span>
                    {detail && <span> — {detail}</span>}
                    {showFallbackActions && (
                      <div className="mt-2 flex flex-wrap items-center gap-2">
                        {articleUrl && (
                          <a href={articleUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-md border border-current/25 px-2 py-1 font-semibold hover:bg-black/5 dark:hover:bg-white/10">
                            <ExternalLink className="h-3 w-3" /> Open source article
                          </a>
                        )}
                        {repoUrl && repoUrl !== articleUrl && (
                          <a href={repoUrl} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 rounded-md border border-current/25 px-2 py-1 font-semibold hover:bg-black/5 dark:hover:bg-white/10">
                            <ExternalLink className="h-3 w-3" /> Open repository page
                          </a>
                        )}
                        <button type="button" onClick={() => void startIngestion(paper)} className="inline-flex items-center gap-1 rounded-md border border-current/25 px-2 py-1 font-semibold hover:bg-black/5 dark:hover:bg-white/10">
                          Retry PDF retrieval
                        </button>
                        {altCandidates.length > 1 && altCandidates.map(cand => (
                          <button
                            key={cand.url}
                            type="button"
                            onClick={() => void startIngestion(paper, cand.url)}
                            className="inline-flex items-center gap-1 rounded-md border border-current/25 px-2 py-1 font-medium hover:bg-black/5 dark:hover:bg-white/10"
                          >
                            Try {cand.provider}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })()}
            </article>;
          })}
          {loading && papers.length > 0 && <p role="status" className="py-3 text-center text-sm text-slate-500 dark:text-slate-400"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" />Loading more papers…</p>}
          {!loading && !error && filteredPapers.length > 0 && totalCount !== undefined && papers.length < totalCount && <div className="flex justify-center py-2"><button type="button" onClick={() => setCurrentPage(page => page + 1)} className="inline-flex items-center gap-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-[#0E172A] px-4 py-2.5 text-sm font-semibold text-slate-700 dark:text-slate-300 transition hover:border-blue-300 dark:hover:border-blue-500 hover:text-blue-700 dark:hover:text-blue-400"><ChevronDown className="h-4 w-4" /> Load more papers</button></div>}
        </section>}

        {hasSearched && !loading && !error && filteredPapers.length > 0 && <p className="flex items-center justify-center gap-1.5 py-2 text-[11px] text-slate-400 dark:text-slate-500"><ArrowUpRight className="h-3 w-3" /> Results and metadata provided by OpenAlex</p>}
      </div>
    </div>
  );
};
