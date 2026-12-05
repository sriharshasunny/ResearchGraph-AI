import React, { useState } from 'react';
import { motion } from 'framer-motion';
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  Bookmark,
  ChevronRight,
  Clock3,
  FileSearch,
  FileText,
  FolderKanban,
  FolderOpen,
  GitCompare,
  Layers3,
  MessageSquareText,
  Network,
  Search,
  Sparkles,
  Upload,
} from 'lucide-react';
import { useApp } from '../../context/AppContext';
import type { PageType } from '../../types';
import { ResearchKnowledgeCore } from '../../components/ResearchKnowledgeCore';

const shortcuts: Array<{ title: string; description: string; icon: typeof Search; page: PageType; tone: string }> = [
  { title: 'Workspaces', description: 'Manage projects, uploads & AI chat', icon: FolderKanban, page: 'workspace', tone: 'bg-sky-50 dark:bg-sky-950/60 text-sky-700 dark:text-sky-300' },
  { title: 'Search Papers', description: 'Discover relevant research', icon: FileSearch, page: 'search', tone: 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300' },
  { title: 'AI Research Assistant', description: 'Ask questions across papers', icon: MessageSquareText, page: 'chat', tone: 'bg-violet-50 dark:bg-violet-950/60 text-violet-700 dark:text-violet-300' },
  { title: 'Knowledge Graph', description: 'Explore connected ideas', icon: Network, page: 'graph', tone: 'bg-cyan-50 dark:bg-cyan-950/60 text-cyan-700 dark:text-cyan-300' },
  { title: 'Compare Papers', description: 'Review methods side by side', icon: GitCompare, page: 'compare', tone: 'bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300' },
  { title: 'Literature Review', description: 'Build a focused literature review', icon: BookOpen, page: 'literature', tone: 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300' },
  { title: 'Research Gaps', description: 'Find open questions and directions', icon: Sparkles, page: 'gaps', tone: 'bg-violet-50 dark:bg-violet-950/60 text-violet-700 dark:text-violet-300' },
  { title: 'Saved Library', description: 'Review bookmarked publications', icon: Bookmark, page: 'saved', tone: 'bg-rose-50 dark:bg-rose-950/60 text-rose-700 dark:text-rose-300' },
];

const suggestedQueries = [
  'Vision Transformers',
  'Graph Neural Networks',
  'Self-supervised Learning',
  'Research gaps in medical imaging',
  'Compare DINOv2 and MAE',
  'Climate Change',
];

export const Dashboard: React.FC = () => {
  const {
    theme,
    setActivePage,
    setSearchQuery,
    savedPaperIds,
    allPapers,
    recentlyViewed,
    setSelectedPaperId,
    paperReadingStatus,
    activeProject,
    workspaces,
    activeWorkspace,
    activeWorkspacePapers,
    setActiveWorkspaceId,
    comparisonPaperIds,
    toggleSavedPaper,
    toggleComparisonPaper,
  } = useApp();
  const [query, setQuery] = useState('');

  const recentPapers = recentlyViewed
    .map(id => allPapers.find(paper => paper.id === id))
    .filter((paper): paper is (typeof allPapers)[number] => Boolean(paper))
    .slice(0, 4);
  const workspaceSourcePapers = activeWorkspacePapers.length > 0 ? activeWorkspacePapers : allPapers;
  const readingQueue = workspaceSourcePapers.filter(paper =>
    paperReadingStatus[paper.id] === 'reading' || paperReadingStatus[paper.id] === 'to_read'
  );
  const readingNowCount = workspaceSourcePapers.filter(paper => paperReadingStatus[paper.id] === 'reading').length;

  const openSearch = (searchTerm = query) => {
    const trimmed = searchTerm.trim();
    if (!trimmed) return;
    setSearchQuery(trimmed);
    setActivePage('search');
  };

  const openPaper = (paperId: string) => {
    setSelectedPaperId(paperId);
    setActivePage('details');
  };

  const stats: Array<{ label: string; value: number; icon: typeof Search; tone: string; page: PageType }> = [
    { label: 'Saved papers', value: savedPaperIds.length, icon: Bookmark, tone: 'bg-cyan-50 dark:bg-cyan-950/60 text-cyan-700 dark:text-cyan-300', page: 'saved' },
    { label: 'Papers in workspace', value: activeWorkspacePapers.length, icon: Layers3, tone: 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300', page: 'workspace' },
    { label: 'Reading now', value: readingNowCount, icon: BookOpen, tone: 'bg-violet-50 dark:bg-violet-950/60 text-violet-700 dark:text-violet-300', page: 'workspace' },
    { label: 'Comparisons', value: comparisonPaperIds.length, icon: GitCompare, tone: 'bg-indigo-50 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300', page: 'compare' },
  ];

  return (
    <div className="min-h-full bg-[#F5F7FB] dark:bg-[#080E1A] px-4 py-3 sm:px-6 lg:px-7 lg:py-4 transition-colors duration-200">
      <div className="mx-auto max-w-[1520px] space-y-3.5">
        <motion.section
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.35 }}
          aria-labelledby="dashboard-search-title"
          className="relative isolate min-h-[420px] lg:min-h-[446px] overflow-hidden rounded-[26px] border border-blue-200/60 dark:border-indigo-500/30 bg-gradient-to-r from-sky-100/30 via-slate-50/20 to-[#0b193d] dark:from-[#080E1A] dark:to-[#0B132B] px-5 py-4 sm:px-7 sm:py-5 lg:px-8 lg:py-5 shadow-[0_12px_45px_-12px_rgba(15,23,42,0.12)] dark:shadow-[0_16px_50px_-10px_rgba(2,6,23,0.85)] transition-all duration-300"
          style={{
            backgroundImage: theme === 'dark'
              ? `
                linear-gradient(90deg, rgba(8, 14, 26, 0.30) 0%, rgba(11, 20, 38, 0.18) 36%, rgba(15, 23, 42, 0.06) 60%, rgba(8, 14, 26, 0.12) 100%),
                url(/hero_academic_bg.jpg)
              `
              : `
                linear-gradient(90deg, rgba(255, 255, 255, 0.52) 0%, rgba(255, 255, 255, 0.38) 36%, rgba(255, 255, 255, 0.08) 58%, transparent 75%),
                url(/hero_academic_bg.jpg)
              `,
            backgroundPosition: 'center',
            backgroundSize: 'cover',
            backgroundRepeat: 'no-repeat',
          }}
        >
          {/* Full-bleed 3D Interactive Stage: Bird and UFO roam across the ENTIRE hero banner */}
          <div className="absolute inset-0 z-0 overflow-hidden" aria-label="Interactive research knowledge core">
            <ResearchKnowledgeCore />
          </div>

          <div className="relative z-10 grid min-h-[343px] lg:min-h-[363px] items-center gap-3 lg:grid-cols-[minmax(0,0.96fr)_minmax(0,1.04fr)] xl:gap-5 pointer-events-none">
            <div className="relative max-w-[610px] lg:-translate-y-1 pointer-events-auto">
              {/* Badge */}
              <div className="mb-2.5 inline-flex items-center gap-1.5 rounded-full border border-blue-200/90 dark:border-indigo-400/40 bg-white/90 dark:bg-slate-900/90 px-3 py-1 text-[9.5px] font-bold tracking-[0.12em] text-[#4F46E5] dark:text-indigo-300 shadow-[0_2px_10px_rgba(37,99,235,0.12)] dark:shadow-[0_2px_14px_rgba(99,102,241,0.25)] backdrop-blur-md transition-colors duration-200">
                <Sparkles className="h-3 w-3 text-[#4F46E5] dark:text-indigo-300" />
                <span>RESEARCH INTELLIGENCE, REIMAGINED</span>
              </div>

              {/* Title */}
              <h1 id="dashboard-search-title" className="text-[27px] font-black leading-[1.1] tracking-[-0.035em] text-[#0F172A] dark:text-white sm:text-[30px] lg:text-[34px] xl:text-[36px] drop-shadow-[0_1px_2px_rgba(255,255,255,0.85)] dark:drop-shadow-[0_2px_12px_rgba(0,0,0,0.8)] transition-colors duration-200">
                Discover. Connect. Advance<br />
                <span className="bg-gradient-to-r from-[#2563EB] to-[#7C3AED] dark:from-blue-400 dark:to-indigo-300 bg-clip-text text-transparent">Research</span> with AI.
              </h1>

              {/* Subtitle */}
              <p className="mt-2.5 max-w-[505px] text-[13px] leading-relaxed text-[#1E293B] dark:text-slate-300 sm:text-[13.5px] font-semibold drop-shadow-[0_1px_1px_rgba(255,255,255,0.9)] dark:drop-shadow-none transition-colors duration-200">
                Search papers, explore knowledge graphs, get AI insights and find new research directions.
              </p>

              {/* Search Bar */}
              <form
                role="search"
                onSubmit={event => {
                  event.preventDefault();
                  openSearch();
                }}
                className="mt-4 flex h-[50px] max-w-[570px] items-center gap-2 rounded-full border border-blue-200/70 dark:border-slate-700/80 bg-white/95 dark:bg-[#0B132B]/90 p-1 pl-4 shadow-[0_6px_25px_rgba(30,60,120,0.1)] dark:shadow-[0_8px_30px_rgba(0,0,0,0.5)] backdrop-blur-xl focus-within:border-blue-500 dark:focus-within:border-indigo-400 focus-within:ring-4 focus-within:ring-blue-500/20 dark:focus-within:ring-indigo-500/30 transition-all duration-200"
              >
                <Search aria-hidden="true" className="h-4 w-4 shrink-0 text-slate-400 dark:text-slate-500" />
                <input
                  aria-label="Search academic papers, authors, and topics"
                  value={query}
                  onChange={event => setQuery(event.target.value)}
                  placeholder="Ask anything about academic research..."
                  className="min-w-0 flex-1 bg-transparent py-1.5 text-[12.5px] font-medium text-slate-900 dark:text-white outline-none placeholder:text-slate-400 dark:placeholder:text-slate-500 sm:text-[13px]"
                />
                <button
                  type="submit"
                  className="inline-flex h-full shrink-0 items-center gap-1.5 rounded-full bg-[#2563EB] dark:bg-gradient-to-r dark:from-blue-600 dark:to-indigo-600 px-5 text-xs font-bold text-white shadow-md shadow-blue-500/25 dark:shadow-indigo-500/30 transition hover:bg-[#1D4ED8] dark:hover:from-blue-500 dark:hover:to-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 sm:text-xs"
                >
                  Search <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </form>

              {/* Try Queries */}
              <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[10.5px] sm:text-[11px]">
                <span className="font-semibold text-slate-600 dark:text-slate-400 mr-0.5">Try:</span>
                {suggestedQueries.map(term => (
                  <button
                    key={term}
                    type="button"
                    onClick={() => openSearch(term)}
                    className="rounded-full border border-slate-200/80 dark:border-slate-700 bg-white/85 dark:bg-slate-800/80 px-2.5 py-0.5 font-medium text-slate-700 dark:text-slate-300 shadow-xs backdrop-blur-md transition hover:border-blue-300 dark:hover:border-indigo-400 hover:bg-white dark:hover:bg-slate-700 hover:text-blue-700 dark:hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
                  >
                    {term}
                  </button>
                ))}
              </div>

            </div>

            {/* Right Side Spacer maintaining layout clearance on desktop and mobile */}
            <div className="min-h-[280px] lg:min-h-[343px] pointer-events-none" />
          </div>
        </motion.section>

        <section aria-label="Research overview">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
            {stats.map(({ label, value, icon: Icon, tone, page }, index) => (
              <motion.button
                key={label}
                type="button"
                onClick={() => setActivePage(page)}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.25, delay: index * 0.04 }}
                className="group flex min-h-[88px] items-center gap-3 rounded-xl border border-slate-200/80 dark:border-slate-800/80 bg-white dark:bg-[#0E172A] px-3.5 py-3.5 text-left shadow-[0_3px_14px_-12px_rgba(15,23,42,0.25)] dark:shadow-[0_4px_20px_-10px_rgba(0,0,0,0.5)] transition hover:-translate-y-0.5 hover:border-blue-200 dark:hover:border-slate-700 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 sm:min-h-[98px] sm:px-4"
              >
                <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tone}`}><Icon className="h-5 w-5" /></span>
                <span className="min-w-0">
                  <span className="block text-[25px] font-bold leading-none tracking-tight text-slate-900 dark:text-white">{value}</span>
                  <span className="mt-1.5 block truncate text-[11px] font-medium text-slate-500 dark:text-slate-400 sm:text-xs">{label}</span>
                </span>
                <ChevronRight aria-hidden="true" className="ml-auto h-4 w-4 shrink-0 text-slate-300 dark:text-slate-600 transition group-hover:translate-x-0.5 group-hover:text-blue-600 dark:group-hover:text-blue-400" />
              </motion.button>
            ))}
          </div>
        </section>

        <section className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.58fr)_minmax(360px,1fr)]">
          <div className="overflow-hidden rounded-xl border border-slate-200/80 dark:border-slate-800/80 bg-white dark:bg-[#0E172A] shadow-[0_4px_18px_-14px_rgba(15,23,42,0.25)] dark:shadow-[0_4px_20px_-10px_rgba(0,0,0,0.5)]">
            <div className="flex items-center justify-between gap-3 border-b border-slate-100 dark:border-slate-800 px-4 py-3.5 sm:px-5">
              <div className="flex items-start gap-2.5">
                <Clock3 aria-hidden="true" className="mt-0.5 h-[18px] w-[18px] shrink-0 text-slate-700 dark:text-slate-300" />
                <div>
                  <h2 className="text-[15px] font-bold text-slate-900 dark:text-white">Continue your research</h2>
                  <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">Pick up where you left off.</p>
                </div>
              </div>
              <button type="button" onClick={() => setActivePage('history')} className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-blue-700 dark:text-blue-400 hover:text-blue-900 dark:hover:text-blue-300">
                View history <ArrowUpRight className="h-3.5 w-3.5" />
              </button>
            </div>
            {recentPapers.length > 0 ? (
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {recentPapers.map(paper => {
                  const isSaved = savedPaperIds.includes(paper.id);
                  const isComparing = comparisonPaperIds.includes(paper.id);
                  const readingStatus = paperReadingStatus[paper.id];
                  return (
                    <article key={paper.id} className="group flex items-center gap-3 px-4 py-3 transition hover:bg-slate-50/80 dark:hover:bg-slate-800/50 sm:px-5">
                      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-500 dark:text-slate-400"><FileText className="h-4 w-4" /></span>
                      <button type="button" onClick={() => openPaper(paper.id)} className="min-w-0 flex-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50">
                        <span className="block truncate text-[12px] font-semibold text-slate-800 dark:text-slate-200 group-hover:text-blue-700 dark:group-hover:text-blue-400 sm:text-[13px]">{paper.title}</span>
                        <span className="mt-1 block truncate text-[10px] text-slate-500 dark:text-slate-400 sm:text-[11px]">
                          {paper.authors.slice(0, 2).join(', ')}{paper.authors.length > 2 ? ' et al.' : ''} · {paper.year || 'Year unavailable'}{paper.venue ? ` · ${paper.venue}` : ''}
                        </span>
                        <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          {paper.field && <span className="rounded-full bg-blue-50 dark:bg-blue-950/60 px-2 py-0.5 text-[9px] font-medium text-blue-800 dark:text-blue-300">{paper.field}</span>}
                          {readingStatus && <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[9px] font-medium capitalize text-slate-600 dark:text-slate-400">{readingStatus.replace('_', ' ')}</span>}
                        </span>
                      </button>
                      <div className="flex shrink-0 items-center gap-1">
                        <button type="button" onClick={() => openPaper(paper.id)} className="hidden rounded-lg bg-blue-50 dark:bg-blue-900/40 px-3 py-1.5 text-[11px] font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-100 dark:hover:bg-blue-900/60 sm:inline-flex">Open</button>
                        <button type="button" aria-label={isSaved ? 'Remove saved paper' : 'Save paper'} title={isSaved ? 'Remove saved paper' : 'Save paper'} onClick={() => toggleSavedPaper(paper.id)} className={`rounded-lg p-2 transition hover:bg-slate-100 dark:hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 ${isSaved ? 'text-blue-700 dark:text-blue-400' : 'text-slate-400'}`}>
                          <Bookmark className="h-4 w-4" fill={isSaved ? 'currentColor' : 'none'} />
                        </button>
                        <button type="button" aria-label={isComparing ? 'Remove from comparison' : 'Add to comparison'} title={isComparing ? 'Remove from comparison' : 'Add to comparison'} onClick={() => toggleComparisonPaper(paper.id)} className={`rounded-lg p-2 transition hover:bg-slate-100 dark:hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 ${isComparing ? 'text-blue-700 dark:text-blue-400' : 'text-slate-400'}`}>
                          <GitCompare className="h-4 w-4" />
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="flex min-h-[224px] flex-col items-center justify-center px-5 py-7 text-center">
                <span className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-50 dark:bg-blue-900/40 text-blue-600 dark:text-blue-400"><FileSearch className="h-6 w-6" /></span>
                <p className="text-sm font-semibold text-slate-800 dark:text-slate-200">Your research journey starts here.</p>
                <p className="mt-1 max-w-[360px] text-xs text-slate-500 dark:text-slate-400">Explore academic papers or open a workspace to upload and organize studies.</p>
                <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                  <button type="button" onClick={() => setActivePage('search')} className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-700">Search Papers <ArrowRight className="h-3.5 w-3.5" /></button>
                  <button type="button" onClick={() => setActivePage('workspace')} className="inline-flex items-center gap-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3.5 py-2 text-xs font-semibold text-slate-700 dark:text-slate-200 transition hover:border-blue-300">Open Workspace</button>
                </div>
              </div>
            )}
          </div>

          <div className="overflow-hidden rounded-xl border border-slate-200/80 dark:border-slate-800/80 bg-white dark:bg-[#0E172A] shadow-[0_4px_18px_-14px_rgba(15,23,42,0.25)] dark:shadow-[0_4px_20px_-10px_rgba(0,0,0,0.5)]">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 px-4 py-3.5 sm:px-5">
              <div className="flex items-start gap-2.5">
                <Layers3 aria-hidden="true" className="mt-0.5 h-[18px] w-[18px] shrink-0 text-blue-600 dark:text-blue-400" />
                <div>
                  <h2 className="text-[15px] font-bold text-slate-900 dark:text-white">Active workspace</h2>
                  <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{workspaces.length} {workspaces.length === 1 ? 'workspace' : 'workspaces'} available.</p>
                </div>
              </div>
              <button type="button" onClick={() => setActivePage('workspace')} className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-blue-700 dark:text-blue-400 hover:text-blue-900 dark:hover:text-blue-300">Manage all <ArrowUpRight className="h-3.5 w-3.5" /></button>
            </div>
            <div className="p-4 sm:p-5">
              <div className="rounded-xl border border-slate-100 dark:border-slate-800 bg-[linear-gradient(135deg,#f8fbff,#f1f6ff)] dark:bg-[linear-gradient(135deg,#131D31,#0F172A)] p-4">
                <div className="flex items-start gap-3">
                  <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl border border-white dark:border-slate-700 bg-white dark:bg-slate-800 text-blue-700 dark:text-blue-400 shadow-sm"><FolderOpen className="h-7 w-7" /></span>
                  <div className="min-w-0 pt-0.5">
                    <h3 className="truncate text-[14px] font-bold leading-5 text-slate-900 dark:text-white">{activeWorkspace.name || activeProject || 'Research workspace'}</h3>
                    <p className="mt-1 line-clamp-2 text-[11px] leading-4 text-slate-500 dark:text-slate-400">{activeWorkspace.description || 'Organize papers, uploads, graph evidence, and chatbot Q&A around your current focus.'}</p>
                  </div>
                </div>
                <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-[11px] text-slate-500 dark:text-slate-400">
                  <span className="inline-flex items-center gap-1.5"><FileText className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />{activeWorkspacePapers.length} papers</span>
                  <span className="inline-flex items-center gap-1.5"><Clock3 className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />{readingQueue.length} in reading queue</span>
                </div>
                {workspaces.length > 1 && (
                  <div className="mt-3 flex flex-wrap gap-1.5 border-t border-slate-200/70 dark:border-slate-700/70 pt-2.5">
                    {workspaces.slice(0, 4).map(ws => (
                      <button
                        key={ws.id}
                        type="button"
                        onClick={() => setActiveWorkspaceId(ws.id)}
                        className={`rounded-lg px-2 py-1 text-[10px] font-semibold transition ${
                          ws.id === activeWorkspace.id
                            ? 'bg-blue-600 text-white'
                            : 'bg-white/80 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-blue-50 dark:hover:bg-slate-700'
                        }`}
                      >
                        {ws.name} ({ws.paperIds.length})
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2">
                <button type="button" onClick={() => setActivePage('workspace')} className="col-span-2 flex w-full items-center gap-2 rounded-lg border border-blue-100 dark:border-blue-900/50 bg-blue-50/80 dark:bg-blue-950/40 px-3.5 py-2.5 text-xs font-semibold text-blue-700 dark:text-blue-300 transition hover:border-blue-200 dark:hover:border-blue-800 hover:bg-blue-100/70 dark:hover:bg-blue-900/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40">
                  <FolderKanban className="h-4 w-4" /> Open workspace, upload &amp; chatbot <ArrowRight className="ml-auto h-3.5 w-3.5" />
                </button>
                <button type="button" onClick={() => setActivePage('workspace')} className="flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800/80 px-3 py-2 text-[11px] font-semibold text-slate-700 dark:text-slate-200 hover:border-blue-300">
                  <Upload className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" /> Upload / Add
                </button>
                <button type="button" onClick={() => setActivePage('compare')} className="flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800/80 px-3 py-2 text-[11px] font-semibold text-slate-700 dark:text-slate-200 hover:border-blue-300">
                  <GitCompare className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" /> Compare
                </button>
              </div>

              <div className="mt-4 rounded-lg border border-slate-100 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/40 p-3">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <h4 className="text-[11px] font-semibold text-slate-800 dark:text-slate-200">Related research network</h4>
                    <p className="mt-0.5 text-[10px] text-slate-500 dark:text-slate-400">
                      {activeWorkspacePapers.length > 0
                        ? 'Inspect concepts, methods, and shared links across this workspace.'
                        : 'Add or index papers to explore entities and relationships.'}
                    </p>
                  </div>
                  <Network className="h-4 w-4 shrink-0 text-blue-600 dark:text-blue-400" />
                </div>
                <button type="button" onClick={() => setActivePage('graph')} className="mt-3 flex w-full items-center justify-center gap-2 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-[10px] font-semibold text-slate-700 dark:text-slate-300 transition hover:border-blue-200 dark:hover:border-slate-600 hover:text-blue-700 dark:hover:text-blue-400">
                  Explore knowledge graph <ArrowRight className="h-3 w-3" />
                </button>
              </div>
            </div>
          </div>
        </section>

        <section aria-labelledby="explore-tools-title">
          <div className="mb-3 flex items-end justify-between gap-3">
            <div>
              <h2 id="explore-tools-title" className="text-sm font-bold text-slate-900 dark:text-white">Explore research tools</h2>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">Tools to accelerate your research workflow.</p>
            </div>
          </div>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {shortcuts.map(({ title, description, icon: Icon, page, tone }) => (
              <button
                key={title}
                type="button"
                onClick={() => setActivePage(page)}
                className="group flex min-h-[74px] items-center gap-3 rounded-xl border border-slate-200/80 dark:border-slate-800/80 bg-white dark:bg-[#0E172A] p-3 text-left shadow-[0_4px_15px_-13px_rgba(15,23,42,0.25)] dark:shadow-[0_4px_20px_-10px_rgba(0,0,0,0.5)] transition hover:-translate-y-0.5 hover:border-blue-200 dark:hover:border-slate-700 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40"
              >
                <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${tone}`}><Icon className="h-4 w-4" /></span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[11px] font-semibold text-slate-800 dark:text-slate-200 group-hover:text-blue-700 dark:group-hover:text-blue-400">{title}</span>
                  <span className="mt-1 block line-clamp-2 text-[10px] leading-4 text-slate-500 dark:text-slate-400">{description}</span>
                </span>
                <ArrowRight className="h-3.5 w-3.5 shrink-0 text-slate-300 dark:text-slate-600 transition group-hover:translate-x-0.5 group-hover:text-blue-600 dark:group-hover:text-blue-400" />
              </button>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
};


