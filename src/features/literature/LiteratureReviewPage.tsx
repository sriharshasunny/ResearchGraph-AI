import { useGeminiConsent } from '../../context/feedbackStore';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  BookmarkCheck,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Copy,
  Download,
  Edit3,
  ExternalLink,
  FileText,
  FolderKanban,
  Lightbulb,
  Network,
  NotebookPen,
  Printer,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from 'lucide-react';
import { useApp } from '../../context/AppContext';
import { useAuth } from '../../context/AuthContext';
import { recordActivityEvent } from '../../services/api';
import {
  createEmptyLiteratureDraft,
  loadLiteratureDraftForUser,
  saveLiteratureDraftForUser,
  type LiteratureDraftData,
  type LiteratureReviewSection,
} from '../../context/workspaceIsolation';
import { normalizeAuthenticatedUserId } from '../../lib/userStorage';
import {
  generateLiteratureReview,
  listWorkflowDeliverables,
  saveWorkflowDeliverable,
  type LiteratureReviewGap,
  type LiteratureReviewResponse,
  type LiteratureReviewTheme,
  type RagCitation,
  type WorkflowDeliverableItem,
} from '../../services/api';

interface LiteratureDraftState extends LiteratureDraftData {
  ownerUserId: string | null;
  isDirty: boolean;
}

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const resolveCitationUrl = (cit: RagCitation): string | undefined => {
  if (cit.doi_url) return cit.doi_url;
  if (cit.doi) {
    const cleaned = cit.doi.replace(/^https?:\/\/doi\.org\//i, '').trim();
    if (cleaned) return `https://doi.org/${cleaned}`;
  }
  return cit.url || undefined;
};

export const LiteratureReviewPage: React.FC = () => {
  const {
    allPapers,
    savedPaperIds,
    workspaces,
    activeWorkspace,
    setActiveWorkspaceId,
    updateWorkspaceMeta,
    setScratchpad,
    setActivePage,
    setSelectedPaperId,
    workspaceVersion,
  } = useApp();
  const allowGemini = useGeminiConsent();
  const { user, loading: authLoading } = useAuth();
  const activeUserId = authLoading ? null : normalizeAuthenticatedUserId(user?.id);

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [workspaceScopeMode, setWorkspaceScopeMode] = useState<'active' | 'library'>('active');
  const [selectionMode, setSelectionMode] = useState<'all' | 'selected'>('selected');
  const [draft, setDraft] = useState<LiteratureDraftState>(() => ({
    ownerUserId: activeUserId,
    isDirty: false,
    ...loadLiteratureDraftForUser(activeUserId),
  }));

  // Step 1 Search, Sort, Filter
  const [searchFilter, setSearchFilter] = useState('');
  const [sortCriteria, setSortCriteria] = useState<'citations' | 'year' | 'title'>('citations');
  const [venueFilter, setVenueFilter] = useState<'all' | 'saved' | 'arXiv' | 'CVPR' | 'NeurIPS'>('all');

  // Step 2 Settings
  const [scope, setScope] = useState<'broad' | 'methodological' | 'comparative'>('comparative');
  const [structure, setStructure] = useState<'thematic' | 'chronological' | 'narrative'>('thematic');
  const [citationStyle, setCitationStyle] = useState<'apa' | 'ieee' | 'nature' | 'chicago'>('apa');

  // Step 3 Synthesis & Verification State
  const [isGenerating, setIsGenerating] = useState(false);
  const [generationStage, setGenerationStage] = useState('Retrieving ChromaDB passages & Neo4j entities...');
  const [generationError, setGenerationError] = useState<string | null>(null);
  const [reviewSource, setReviewSource] = useState<{ workspaceId?: string; paperIds: string[] } | null>(null);
  const [reviewMeta, setReviewMeta] = useState<LiteratureReviewResponse | null>(null);
  const [expandedCitationKey, setExpandedCitationKey] = useState<string | null>(null);
  const [activeNavSection, setActiveNavSection] = useState<number>(0);
  const [copied, setCopied] = useState(false);
  const [savedToNotesToast, setSavedToNotesToast] = useState(false);
  const [savedDeliverableToast, setSavedDeliverableToast] = useState<string | null>(null);
  const [savedDeliverables, setSavedDeliverables] = useState<WorkflowDeliverableItem[]>([]);
  const [showSavedDeliverables, setShowSavedDeliverables] = useState(false);
  const [isEditingOutline, setIsEditingOutline] = useState(false);
  const sectionRefs = useRef<Array<HTMLDivElement | null>>([]);
  const requestAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const wsId =
      workspaceScopeMode === 'active' && activeWorkspace.isBackendSynced && UUID_REGEX.test(activeWorkspace.id)
        ? activeWorkspace.id
        : undefined;
    if (!activeUserId) {
      const resetTimer = window.setTimeout(() => setSavedDeliverables([]), 0);
      return () => window.clearTimeout(resetTimer);
    }
    let cancelled = false;
    listWorkflowDeliverables(wsId, 'literature_review')
      .then(res => {
        if (!cancelled) setSavedDeliverables(res.deliverables || []);
      })
      .catch(() => {
        if (!cancelled) setSavedDeliverables([]);
      });
    return () => {
      cancelled = true;
    };
  }, [activeUserId, activeWorkspace.id, activeWorkspace.isBackendSynced, workspaceScopeMode]);

  useEffect(() => {
    return () => {
      requestAbortRef.current?.abort();
    };
  }, []);

  // Re-hydrate only when user or reset version changes
  const prevIsolationKeyRef = useRef(`${activeUserId ?? 'anon'}-${workspaceVersion}`);
  useEffect(() => {
    const currentKey = `${activeUserId ?? 'anon'}-${workspaceVersion}`;
    if (prevIsolationKeyRef.current !== currentKey) {
      prevIsolationKeyRef.current = currentKey;
      setStep(1);
      requestAbortRef.current?.abort();
      setReviewSource(null);
      setReviewMeta(null);
      setDraft({
        ownerUserId: activeUserId,
        isDirty: false,
        ...loadLiteratureDraftForUser(activeUserId),
      });
    }
  }, [activeUserId, workspaceVersion]);

  const effectiveDraft: LiteratureDraftData =
    draft.ownerUserId === activeUserId ? draft : createEmptyLiteratureDraft();

  const { topic, selectedPaperIds, sections: reviewSections } = effectiveDraft;

  const updateDraft = (updater: (prev: LiteratureDraftData) => LiteratureDraftData) => {
    setDraft(prev => {
      const base: LiteratureDraftData =
        prev.ownerUserId === activeUserId
          ? { topic: prev.topic, selectedPaperIds: prev.selectedPaperIds, sections: prev.sections }
          : loadLiteratureDraftForUser(activeUserId);
      const next = updater(base);
      return {
        ...next,
        ownerUserId: activeUserId,
        isDirty: activeUserId !== null,
      };
    });
  };

  const setTopic = (nextTopic: string) => {
    updateDraft(prev => ({ ...prev, topic: nextTopic }));
  };

  const setSelectedPaperIds = (nextIds: string[]) => {
    updateDraft(prev => ({ ...prev, selectedPaperIds: nextIds }));
  };

  const setReviewSections = (
    updater: LiteratureReviewSection[] | ((prev: LiteratureReviewSection[]) => LiteratureReviewSection[]),
  ) => {
    updateDraft(prev => ({
      ...prev,
      sections: typeof updater === 'function' ? updater(prev.sections) : updater,
    }));
  };

  // Persist draft cleanly within the authenticated user namespace
  useEffect(() => {
    if (!activeUserId || draft.ownerUserId !== activeUserId || !draft.isDirty) {
      return;
    }
    saveLiteratureDraftForUser(activeUserId, {
      topic: draft.topic,
      selectedPaperIds: draft.selectedPaperIds,
      sections: draft.sections,
    });
  }, [activeUserId, draft]);

  // Authorized corpus papers for active scope
  const scopedCorpusPapers = useMemo(() => {
    if (workspaceScopeMode === 'active') {
      const wsSet = new Set(activeWorkspace.paperIds);
      return allPapers.filter(p => wsSet.has(p.id));
    }
    return allPapers;
  }, [activeWorkspace.paperIds, allPapers, workspaceScopeMode]);

  const filteredPapers = useMemo(() => {
    return scopedCorpusPapers
      .filter(paper => {
        if (searchFilter.trim()) {
          const query = searchFilter.toLowerCase();
          const matchesTitle = paper.title.toLowerCase().includes(query);
          const matchesAuthor = paper.authors.some(a => a.toLowerCase().includes(query));
          if (!matchesTitle && !matchesAuthor) return false;
        }
        if (venueFilter === 'saved') {
          return savedPaperIds.includes(paper.id);
        }
        if (venueFilter !== 'all') {
          return (paper.venue || '').toLowerCase().includes(venueFilter.toLowerCase());
        }
        return true;
      })
      .sort((a, b) => {
        if (sortCriteria === 'citations') return b.citations - a.citations;
        if (sortCriteria === 'year') return b.year - a.year;
        return a.title.localeCompare(b.title);
      });
  }, [savedPaperIds, scopedCorpusPapers, searchFilter, sortCriteria, venueFilter]);

  const effectiveSelectedPaperIds = useMemo(() => {
    const allowedSet = new Set(scopedCorpusPapers.map(p => p.id));
    if (selectionMode === 'all') {
      return scopedCorpusPapers.map(p => p.id);
    }
    return selectedPaperIds.filter(id => allowedSet.has(id));
  }, [scopedCorpusPapers, selectedPaperIds, selectionMode]);

  const selectedPapers = useMemo(
    () =>
      effectiveSelectedPaperIds
        .map(id => scopedCorpusPapers.find(p => p.id === id))
        .filter((p): p is (typeof scopedCorpusPapers)[number] => Boolean(p)),
    [effectiveSelectedPaperIds, scopedCorpusPapers],
  );

  const togglePaper = (id: string) => {
    setSelectionMode('selected');
    if (selectedPaperIds.includes(id)) {
      setSelectedPaperIds(selectedPaperIds.filter(p => p !== id));
    } else {
      setSelectedPaperIds([...selectedPaperIds, id]);
    }
  };

  const handleSelectAll = () => {
    setSelectionMode('all');
    setSelectedPaperIds(scopedCorpusPapers.map(p => p.id));
  };

  const handleSelectNone = () => {
    setSelectionMode('selected');
    setSelectedPaperIds([]);
  };

  const movePaper = (index: number, direction: 'up' | 'down') => {
    setSelectionMode('selected');
    const newIdx = direction === 'up' ? index - 1 : index + 1;
    if (newIdx < 0 || newIdx >= effectiveSelectedPaperIds.length) return;
    const newArr = [...effectiveSelectedPaperIds];
    const temp = newArr[index];
    newArr[index] = newArr[newIdx];
    newArr[newIdx] = temp;
    setSelectedPaperIds(newArr);
  };

  const handleStartGeneration = async () => {
    const hasPrivatePapers = selectedPapers.some(p => p.accessType === 'private_upload' || p.assetId);
    if (hasPrivatePapers && !(await allowGemini('Send private paper excerpts to Gemini for this request?'))) return;
    requestAbortRef.current?.abort();
    const controller = new AbortController();
    requestAbortRef.current = controller;

    setStep(3);
    setReviewSource(null);
    setReviewMeta(null);
    setIsGenerating(true);
    setGenerationError(null);
    setExpandedCitationKey(null);
    setActiveNavSection(0);
    setGenerationStage('Retrieving ChromaDB passages & verifying Neo4j graph consistency...');

    const backendWorkspaceId =
      workspaceScopeMode === 'active' &&
      activeWorkspace.isBackendSynced &&
      UUID_REGEX.test(activeWorkspace.id)
        ? activeWorkspace.id
        : undefined;

    const cleanPaperIds = effectiveSelectedPaperIds.filter(id => !id.startsWith('upload-'));

    try {
      const response = await generateLiteratureReview(
        {
          paperIds: cleanPaperIds,
          workspaceId: backendWorkspaceId,
          topic: topic.trim(),
          scope,
          structure,
          citationStyle,
          allowPrivateAi: hasPrivatePapers,
        },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setReviewMeta(response);
      setReviewSource({ workspaceId: backendWorkspaceId, paperIds: cleanPaperIds });
      if (response.sections && response.sections.length > 0) {
        setReviewSections(
          response.sections.map(s => ({ title: s.title, content: s.content })),
        );
      } else {
        setReviewSections([]);
      }
    } catch (error) {
      if (controller.signal.aborted) return;
      setGenerationError(
        error instanceof Error
          ? error.message
          : 'Could not generate literature review from backend.',
      );
    } finally {
      if (requestAbortRef.current === controller) {
        requestAbortRef.current = null;
      }
      setIsGenerating(false);
    }
  };

  const backendCitations: RagCitation[] = useMemo(
    () => reviewMeta?.citations || [],
    [reviewMeta],
  );
  const citationByIndex = useMemo(
    () => new Map(backendCitations.map(c => [c.index, c])),
    [backendCitations],
  );
  const themes: LiteratureReviewTheme[] = useMemo(
    () => reviewMeta?.themes || [],
    [reviewMeta],
  );
  const gaps: LiteratureReviewGap[] = useMemo(
    () => reviewMeta?.gaps || [],
    [reviewMeta],
  );

  const fullMarkdownReview = useMemo(() => {
    const headerLines = [
      `# Literature Review: ${topic.trim() || 'Research Synthesis'}`,
      `Workspace: ${workspaceScopeMode === 'active' ? activeWorkspace.name : 'Full Library'} | Scope: ${scope} | Structure: ${structure} | Citation Style: ${citationStyle.toUpperCase()}`,
      `Authorized Papers Examined: ${selectedPapers.length}`,
      reviewMeta?.corpus_boundary_disclaimer ? `> ${reviewMeta.corpus_boundary_disclaimer}` : '',
      '',
    ];

    const sectionBlocks = reviewSections.map(
      sec => `## ${sec.title}\n\n${sec.content}`,
    );

    const gapBlocks = gaps.length > 0
      ? [
          '## Candidate Research Gaps (Corpus-Scoped)',
          ...gaps.map(
            g => `- **[${g.label}] ${g.title}**: ${g.description}\n  _${g.scope_note}_`,
          ),
        ]
      : [];

    const referenceBlocks = [
      '## References & Supporting Passages',
      ...(backendCitations.length > 0
        ? backendCitations.map(c => {
            const link = resolveCitationUrl(c);
            const meta = [
              c.authors?.length ? c.authors.join(', ') : '',
              c.year ? `(${c.year})` : '',
              c.venue || '',
            ]
              .filter(Boolean)
              .join(' ');
            return `- **[S${c.index}] ${c.title}**${meta ? ` — ${meta}` : ''}${link ? ` · ${link}` : ''}${c.page != null ? ` (p.${c.page})` : ''}\n  > "${c.supporting_passage.slice(0, 320)}"`;
          })
        : selectedPapers.map((p, idx) => {
            const doiLink = p.doi ? `https://doi.org/${p.doi.replace(/^https?:\/\/doi\.org\//i, '')}` : p.url;
            return `- [${idx + 1}] **${p.title}** (${p.year || 'n.d.'})${doiLink ? ` — ${doiLink}` : ''}`;
          })),
    ];

    return [...headerLines, ...sectionBlocks, ...gapBlocks, ...referenceBlocks]
      .filter(Boolean)
      .join('\n\n');
  }, [
    activeWorkspace.name,
    backendCitations,
    citationStyle,
    gaps,
    reviewMeta,
    reviewSections,
    scope,
    selectedPapers,
    structure,
    topic,
    workspaceScopeMode,
  ]);

  const handleCopyReview = () => {
    void navigator.clipboard.writeText(fullMarkdownReview);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 2000);
  };

  const handleDownloadMarkdown = () => {
    const blob = new Blob([fullMarkdownReview], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `Literature-Review-${(topic || 'synthesis').slice(0, 32).replace(/[^a-zA-Z0-9]/g, '-')}.md`;
    a.click();
    URL.revokeObjectURL(url);
    void recordActivityEvent({
      event_type: 'literature_review_exported',
      title: 'Exported literature review',
      description: (topic || 'Synthesis review').slice(0, 200),
      workspace_id: activeWorkspace?.isBackendSynced && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(activeWorkspace.id) ? activeWorkspace.id : undefined,
      metadata: { format: 'markdown' },
    }).catch(() => undefined);
  };

  const handleSaveToWorkspaceNotes = () => {
    const existing = activeWorkspace.notes ? `${activeWorkspace.notes.trim()}\n\n---\n\n` : '';
    updateWorkspaceMeta(activeWorkspace.id, {
      notes: `${existing}${fullMarkdownReview}`,
    });
    setScratchpad(fullMarkdownReview);
    setSavedToNotesToast(true);
    window.setTimeout(() => setSavedToNotesToast(false), 2500);
  };

  const scrollToSection = (index: number) => {
    setActiveNavSection(index);
    sectionRefs.current[index]?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const toggleCitationExpand = (sectionIdx: number, citIdx: number) => {
    const key = `${sectionIdx}-${citIdx}`;
    setExpandedCitationKey(prev => (prev === key ? null : key));
  };

  const renderSectionTextWithInteractiveCitations = (content: string, sectionIdx: number) => {
    return content.split(/(\[S?\d+\])/g).map((part, j) => {
      const match = part.match(/^\[(S)?(\d+)\]$/);
      if (!match) return part;
      const refNum = Number(match[2]);
      const cit = citationByIndex.get(refNum);
      if (cit) {
        const isActive = expandedCitationKey === `${sectionIdx}-${refNum}`;
        return (
          <button
            key={j}
            type="button"
            onClick={() => toggleCitationExpand(sectionIdx, refNum)}
            className={`mx-0.5 inline-flex items-center rounded px-1.5 py-0.5 font-mono text-[11px] font-bold transition ${
              isActive
                ? 'bg-blue-600 text-white'
                : 'bg-blue-100 dark:bg-blue-950/70 text-blue-700 dark:text-blue-300 hover:bg-blue-200 dark:hover:bg-blue-900/70'
            }`}
            title={`${cit.title} — click to expand passage & link`}
          >
            {part}
          </button>
        );
      }
      return (
        <span key={j} className="mx-0.5 rounded bg-slate-100 dark:bg-slate-800 px-1 py-0.5 font-mono text-[11px] text-slate-600 dark:text-slate-300">
          {part}
        </span>
      );
    });
  };

  return (
    <div className="relative w-full min-h-[calc(100vh-64px)] overflow-x-hidden px-4 sm:px-6 lg:px-8 py-6 pb-24 bg-transparent">
      <div className="max-w-[1620px] mx-auto space-y-6">

        {/* ── TOP HEADER & WORKSPACE SCOPE BAR ── */}
        <div className="rg-glass-elevated rounded-2xl p-6 space-y-4 print:border-0 print:shadow-none">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setActivePage('dashboard')}
                className="p-2 rounded-xl text-gray-400 hover:text-gray-900 dark:text-white hover:bg-gray-100 dark:hover:bg-slate-800 transition-colors print:hidden"
                title="Return to Home"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
              <div>
                <h1 className="text-xl sm:text-2xl font-bold text-gray-900 dark:text-white tracking-tight flex items-center gap-2">
                  <BookOpen className="w-5 h-5 text-blue-600" />
                  Literature Review Generator
                </h1>
                <p className="text-[13px] text-gray-500 dark:text-gray-400 mt-0.5">
                  Synthesize 11 structured sections, research themes, and corpus-bounded candidate gaps grounded in ChromaDB &amp; Neo4j.
                </p>
              </div>
            </div>

            {step === 3 && !isGenerating && (
              <div className="flex items-center gap-2 flex-wrap print:hidden">
                <button
                  type="button"
                  onClick={() => setIsEditingOutline(!isEditingOutline)}
                  className="px-3 py-1.5 rounded-xl border border-gray-200 dark:border-white/[0.08] text-gray-700 dark:text-gray-200 bg-white dark:bg-[#0E172A] hover:bg-gray-50 font-semibold text-[12px] flex items-center gap-1.5 transition-all"
                >
                  <Edit3 className="w-3.5 h-3.5 text-blue-600" />
                  <span>{isEditingOutline ? 'Rendered View' : 'Edit Sections'}</span>
                </button>
                <button
                  type="button"
                  onClick={handleSaveToWorkspaceNotes}
                  className="px-3 py-1.5 rounded-xl border border-emerald-200 dark:border-emerald-800/60 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 font-semibold text-[12px] flex items-center gap-1.5 transition-all"
                >
                  {savedToNotesToast ? <BookmarkCheck className="w-3.5 h-3.5" /> : <NotebookPen className="w-3.5 h-3.5" />}
                  <span>{savedToNotesToast ? 'Saved to Notes' : 'Save to Notes'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (!reviewSource) {
                      setSavedDeliverableToast('Generate or reopen a review to verify its sources before saving.');
                      return;
                    }
                    setSavedDeliverableToast(null);
                    void saveWorkflowDeliverable({
                      workflow_type: 'literature_review',
                      title: `Literature Review: ${(reviewMeta?.topic || topic || 'Research Synthesis').slice(0, 120)}`,
                      question: reviewMeta?.topic || topic,
                      status: reviewMeta?.answer_type === 'insufficient_context' ? 'insufficient_evidence' : 'completed',
                      workspace_id: reviewSource.workspaceId,
                      paper_ids: reviewSource.paperIds,
                      output_payload: {
                        ...(reviewMeta || {}),
                        sections: reviewSections,
                      },
                      citations: reviewMeta?.citations || [],
                    })
                      .then(created => {
                        setSavedDeliverables(prev => [created, ...prev.filter(d => d.id !== created.id)]);
                        setSavedDeliverableToast('Saved Deliverable');
                        window.setTimeout(() => setSavedDeliverableToast(null), 2200);
                      })
                      .catch(err => setSavedDeliverableToast(err instanceof Error ? err.message : 'Save failed'));
                  }}
                  className="px-3 py-1.5 rounded-xl border border-blue-200 dark:border-blue-800/60 bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300 font-semibold text-[12px] flex items-center gap-1.5 transition-all"
                >
                  <FolderKanban className="w-3.5 h-3.5" />
                  <span>{savedDeliverableToast || 'Save Deliverable'}</span>
                </button>
                {savedDeliverables.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setShowSavedDeliverables(!showSavedDeliverables)}
                    className="px-3 py-1.5 rounded-xl border border-gray-200 dark:border-white/[0.08] text-gray-700 dark:text-gray-200 bg-white dark:bg-[#0E172A] font-semibold text-[12px] flex items-center gap-1.5"
                  >
                    <BookOpen className="w-3.5 h-3.5 text-blue-600" />
                    <span>Saved ({savedDeliverables.length})</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleCopyReview}
                  className="px-3 py-1.5 rounded-xl border border-gray-200 dark:border-white/[0.08] text-gray-700 dark:text-gray-200 bg-white dark:bg-[#0E172A] font-semibold text-[12px] flex items-center gap-1.5"
                >
                  {copied ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                  <span>{copied ? 'Copied' : 'Copy'}</span>
                </button>
                <button
                  type="button"
                  onClick={handleDownloadMarkdown}
                  className="px-3.5 py-1.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white font-bold text-[12px] flex items-center gap-1.5 shadow-sm"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>Export .md</span>
                </button>
                <button
                  type="button"
                  onClick={() => window.print()}
                  className="px-3 py-1.5 rounded-xl bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 font-semibold text-[12px] flex items-center gap-1.5"
                  title="Export PDF"
                >
                  <Printer className="w-3.5 h-3.5" />
                  <span>Export PDF</span>
                </button>
              </div>
            )}
          </div>

          {/* Step Indicator */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-3 border-t border-gray-100 dark:border-white/[0.06] print:hidden">
            {[
              { num: 1, title: '1. Workspace & Paper Scope', desc: `${selectedPapers.length} authorized paper(s)` },
              { num: 2, title: '2. Topic & Structure', desc: `${topic.trim() ? topic.slice(0, 32) : 'Enter review topic'} · ${citationStyle.toUpperCase()}` },
              { num: 3, title: '3. Synthesized Review', desc: '11 sections, themes, gaps & citations' },
            ].map(s => (
              <button
                key={s.num}
                type="button"
                onClick={() => setStep(s.num as 1 | 2 | 3)}
                className={`text-left p-3.5 rounded-xl border transition-all cursor-pointer ${
                  step === s.num
                    ? 'bg-blue-50/80 dark:bg-blue-950/50 border-blue-300 dark:border-blue-700 text-blue-900 dark:text-blue-200 shadow-xs'
                    : 'bg-gray-50/70 dark:bg-[#0E172A] border-gray-200 dark:border-white/[0.06] text-gray-600 dark:text-gray-300 hover:border-gray-300'
                }`}
              >
                <div className="text-[13px] font-bold flex items-center justify-between">
                  <span>{s.title}</span>
                  {selectedPapers.length >= 1 && s.num === 1 && (
                    <span className="w-2 h-2 rounded-full bg-emerald-500" />
                  )}
                </div>
                <div className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5 truncate">{s.desc}</div>
              </button>
            ))}
          </div>
        </div>

        {/* ── STEP 1: WORKSPACE & PAPER SELECTION ── */}
        {step === 1 && (
          <div className="space-y-6">
            {/* Workspace Selector + Topic Input Bar */}
            <div className="rg-glass rounded-2xl p-5 space-y-4">
              <div className="grid gap-4 lg:grid-cols-[1fr_1fr]">
                <div>
                  <label className="text-[11px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400 flex items-center gap-1.5 mb-1.5">
                    <FolderKanban className="w-3.5 h-3.5 text-blue-600" />
                    Workspace Scope
                  </label>
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      aria-label="Choose active workspace"
                      value={workspaceScopeMode === 'library' ? '__library__' : activeWorkspace.id}
                      onChange={e => {
                        if (e.target.value === '__library__') {
                          setWorkspaceScopeMode('library');
                        } else {
                          setWorkspaceScopeMode('active');
                          setActiveWorkspaceId(e.target.value);
                        }
                      }}
                      className="h-10 flex-1 min-w-[200px] rounded-xl border border-gray-200 dark:border-white/[0.08] bg-gray-50 dark:bg-[#0E172A] px-3 text-[13px] font-semibold text-gray-900 dark:text-white outline-none focus:border-blue-500"
                    >
                      {workspaces.map(ws => (
                        <option key={ws.id} value={ws.id}>
                          Workspace: {ws.name} ({ws.paperIds.length})
                        </option>
                      ))}
                      <option value="__library__">All Authorized Library Papers ({allPapers.length})</option>
                    </select>
                    <div className="inline-flex rounded-xl border border-gray-200 dark:border-white/[0.08] bg-gray-50 dark:bg-[#0E172A] p-0.5 text-[11px] font-semibold">
                      <button
                        type="button"
                        onClick={handleSelectAll}
                        className={`rounded-lg px-2.5 py-1.5 transition ${
                          selectionMode === 'all'
                            ? 'bg-blue-600 text-white'
                            : 'text-gray-600 dark:text-gray-300'
                        }`}
                      >
                        All Papers
                      </button>
                      <button
                        type="button"
                        onClick={() => setSelectionMode('selected')}
                        className={`rounded-lg px-2.5 py-1.5 transition ${
                          selectionMode === 'selected'
                            ? 'bg-blue-600 text-white'
                            : 'text-gray-600 dark:text-gray-300'
                        }`}
                      >
                        Selected Only
                      </button>
                    </div>
                  </div>
                </div>

                <div>
                  <label className="text-[11px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400 block mb-1.5">
                    Research Topic or Review Question
                  </label>
                  <input
                    type="text"
                    value={topic}
                    onChange={e => setTopic(e.target.value)}
                    placeholder="e.g., How do RAG and Knowledge Graphs improve scientific synthesis?"
                    className="h-10 w-full rounded-xl border border-gray-200 dark:border-white/[0.08] bg-gray-50 dark:bg-[#0E172A] px-3.5 text-[13px] font-medium text-gray-900 dark:text-white outline-none focus:border-blue-500"
                  />
                </div>
              </div>

              {/* Filter & Sort */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-3 border-t border-gray-100 dark:border-white/[0.06]">
                <div className="relative flex-1">
                  <Search className="w-4 h-4 text-gray-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    placeholder="Filter workspace papers by title or author..."
                    value={searchFilter}
                    onChange={e => setSearchFilter(e.target.value)}
                    className="w-full pl-10 pr-4 py-2 rounded-xl border border-gray-200 dark:border-white/[0.08] bg-gray-50 dark:bg-[#0E172A] text-[13px] text-gray-900 dark:text-white focus:outline-none focus:border-blue-500"
                  />
                </div>

                <div className="flex items-center gap-2 flex-wrap">
                  <select
                    value={venueFilter}
                    onChange={e => setVenueFilter(e.target.value as typeof venueFilter)}
                    className="px-3 py-2 rounded-xl border border-gray-200 dark:border-white/[0.08] bg-white dark:bg-[#0E172A] text-[12px] font-semibold text-gray-700 dark:text-gray-200 outline-none"
                  >
                    <option value="all">All Venues</option>
                    <option value="saved">Saved Only</option>
                    <option value="arXiv">arXiv</option>
                    <option value="CVPR">CVPR</option>
                    <option value="NeurIPS">NeurIPS</option>
                  </select>

                  <select
                    value={sortCriteria}
                    onChange={e => setSortCriteria(e.target.value as typeof sortCriteria)}
                    className="px-3 py-2 rounded-xl border border-gray-200 dark:border-white/[0.08] bg-white dark:bg-[#0E172A] text-[12px] font-semibold text-gray-700 dark:text-gray-200 outline-none"
                  >
                    <option value="citations">Most Citations</option>
                    <option value="year">Newest Year</option>
                    <option value="title">Title A-Z</option>
                  </select>

                  <button
                    type="button"
                    onClick={handleSelectAll}
                    className="px-3 py-2 rounded-xl border border-gray-200 dark:border-white/[0.08] bg-gray-50 dark:bg-[#0E172A] hover:bg-gray-100 text-[11px] font-bold text-gray-700 dark:text-gray-200"
                  >
                    Select All
                  </button>
                  <button
                    type="button"
                    onClick={handleSelectNone}
                    className="px-3 py-2 rounded-xl border border-gray-200 dark:border-white/[0.08] bg-gray-50 dark:bg-[#0E172A] hover:bg-gray-100 text-[11px] font-bold text-gray-700 dark:text-gray-200"
                  >
                    Select None
                  </button>
                </div>
              </div>
            </div>

            {/* Paper Selection & Selected Tray */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
              <div className="lg:col-span-8 bg-white dark:bg-[#111D35] rounded-2xl p-6 border border-gray-200 dark:border-white/[0.06] shadow-sm space-y-3">
                <div className="flex items-center justify-between pb-2 border-b border-gray-100 dark:border-white/[0.06]">
                  <h3 className="text-[14px] font-bold text-gray-900 dark:text-white">
                    Authorized Corpus Papers ({filteredPapers.length})
                  </h3>
                  <span className="text-[12px] text-gray-500 dark:text-gray-400">
                    {selectedPapers.length} in review scope
                  </span>
                </div>

                {filteredPapers.length === 0 ? (
                  <div className="py-12 text-center space-y-3">
                    <FileText className="w-10 h-10 text-gray-300 dark:text-slate-600 mx-auto" />
                    <p className="text-sm font-semibold text-gray-700 dark:text-gray-200">
                      No papers found in this workspace scope.
                    </p>
                    <p className="text-xs text-gray-500 dark:text-gray-400">
                      Add papers in Workspace or switch scope, or generate directly to inspect empty-corpus handling.
                    </p>
                    <div className="flex justify-center gap-2">
                      <button
                        type="button"
                        onClick={() => setActivePage('workspace')}
                        className="px-3.5 py-2 rounded-xl bg-blue-600 text-white text-xs font-bold hover:bg-blue-700"
                      >
                        Go to Workspace
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleStartGeneration()}
                        className="px-3.5 py-2 rounded-xl border border-gray-200 dark:border-white/[0.08] text-xs font-semibold text-gray-700 dark:text-gray-200"
                      >
                        Check Empty Corpus Response
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="divide-y divide-gray-100 dark:divide-white/[0.06] max-h-[500px] overflow-y-auto scrollbar-thin pr-1">
                    {filteredPapers.map(paper => {
                      const isSelected = effectiveSelectedPaperIds.includes(paper.id);
                      return (
                        <div
                          key={paper.id}
                          onClick={() => togglePaper(paper.id)}
                          className={`py-3.5 px-3 rounded-xl transition-all cursor-pointer flex items-start gap-3.5 ${
                            isSelected
                              ? 'bg-blue-50/50 dark:bg-blue-500/15 text-blue-900 dark:text-blue-200'
                              : 'hover:bg-gray-50 dark:hover:bg-white/[0.03]'
                          }`}
                        >
                          <div
                            className={`w-5 h-5 rounded-lg border mt-0.5 flex items-center justify-center shrink-0 transition-colors ${
                              isSelected
                                ? 'bg-blue-600 border-blue-600 text-white'
                                : 'border-gray-300 dark:border-gray-600 bg-white dark:bg-[#0E172A]'
                            }`}
                          >
                            {isSelected && <Check className="w-3.5 h-3.5 stroke-[3]" />}
                          </div>
                          <div className="flex-1 min-w-0">
                            <h4 className="text-[14px] font-bold text-gray-900 dark:text-white leading-snug">
                              {paper.title}
                            </h4>
                            <p className="text-[12px] text-gray-500 dark:text-gray-400 mt-1">
                              {paper.authors.join(', ') || 'Authors unavailable'} ·{' '}
                              <span className="font-semibold text-gray-700 dark:text-gray-200">
                                {paper.year || 'n.d.'}
                              </span>{' '}
                              · {paper.venue || paper.source || 'Scholarly record'}
                            </p>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="lg:col-span-4 bg-white dark:bg-[#111D35] rounded-2xl p-5 border border-gray-200 dark:border-white/[0.06] shadow-sm space-y-4">
                <div className="flex items-center justify-between pb-2 border-b border-gray-100 dark:border-white/[0.06]">
                  <h3 className="text-[14px] font-bold text-gray-900 dark:text-white flex items-center gap-1.5">
                    <FileText className="w-4 h-4 text-blue-600" />
                    Synthesis Tray ({selectedPapers.length})
                  </h3>
                  <button
                    type="button"
                    onClick={() => setStep(2)}
                    className="px-3.5 py-1.5 bg-blue-600 hover:bg-blue-500 text-white font-bold text-[12px] rounded-xl shadow-xs transition-all flex items-center gap-1"
                  >
                    <span>Configure</span>
                    <ChevronRight className="w-3.5 h-3.5" />
                  </button>
                </div>

                {selectedPapers.length === 0 && (
                  <p className="text-[12px] text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/40 p-2.5 rounded-xl border border-amber-200 dark:border-amber-800/60">
                    Select one or more authorized workspace papers to synthesize a grounded literature review.
                  </p>
                )}

                <div className="space-y-2 max-h-[380px] overflow-y-auto scrollbar-thin">
                  {selectedPapers.map((paper, index) => (
                    <div
                      key={paper.id}
                      className="p-3 rounded-xl bg-gray-50 dark:bg-[#0E172A] border border-gray-200 dark:border-white/[0.06] text-[12px] flex items-center justify-between gap-2"
                    >
                      <div className="min-w-0">
                        <h5 className="font-bold text-gray-900 dark:text-white truncate">{paper.title}</h5>
                        <p className="text-[11px] text-gray-500 dark:text-gray-400 truncate">
                          {paper.authors[0] || 'Author'} ({paper.year || 'n.d.'})
                        </p>
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          onClick={() => movePaper(index, 'up')}
                          disabled={index === 0}
                          className="p-1 text-gray-400 hover:text-gray-700 dark:hover:text-white disabled:opacity-30"
                        >
                          <ArrowUp className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => movePaper(index, 'down')}
                          disabled={index === selectedPapers.length - 1}
                          className="p-1 text-gray-400 hover:text-gray-700 dark:hover:text-white disabled:opacity-30"
                        >
                          <ArrowDown className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => togglePaper(paper.id)}
                          className="p-1 text-gray-400 hover:text-red-500"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>

                <button
                  type="button"
                  onClick={() => void handleStartGeneration()}
                  className="w-full py-2.5 bg-blue-600 hover:bg-blue-700 text-white font-bold text-[12.5px] rounded-xl shadow-xs flex items-center justify-center gap-1.5"
                >
                  <Sparkles className="w-4 h-4" />
                  Generate Grounded Review
                </button>
              </div>
            </div>
          </div>
        )}

        {/* ── STEP 2: TOPIC & STRUCTURE ── */}
        {step === 2 && (
          <div className="bg-white dark:bg-[#111D35] rounded-2xl p-6 sm:p-8 border border-gray-200 dark:border-white/[0.06] shadow-sm space-y-6">
            <div>
              <h3 className="text-lg font-bold text-gray-900 dark:text-white">
                Configure Review Topic, Scope &amp; Citations
              </h3>
              <p className="text-[13px] text-gray-500 dark:text-gray-400 mt-0.5">
                Every section will retrieve evidence from ChromaDB and verified Neo4j concepts strictly within your {selectedPapers.length} authorized paper(s).
              </p>
            </div>

            <div className="space-y-3">
              <label className="text-[12px] font-bold uppercase tracking-wider text-gray-600 dark:text-gray-300">
                Research Topic or Review Question
              </label>
              <input
                type="text"
                value={topic}
                onChange={e => setTopic(e.target.value)}
                placeholder="Enter the research question or review topic..."
                className="w-full px-4 py-3 rounded-xl border border-gray-200 dark:border-white/[0.08] bg-gray-50 dark:bg-[#0E172A] text-[14px] text-gray-900 dark:text-white focus:outline-none focus:border-blue-500 font-semibold"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-2">
              <div className="space-y-2">
                <label className="text-[12px] font-bold uppercase tracking-wider text-gray-600 dark:text-gray-300">
                  Synthesis Scope
                </label>
                <div className="space-y-2">
                  {[
                    { id: 'comparative', label: 'Comparative Benchmark', desc: 'Empirical findings, trade-offs & gaps' },
                    { id: 'methodological', label: 'Methodological Focus', desc: 'Architectures, algorithms & datasets' },
                    { id: 'broad', label: 'Comprehensive Overview', desc: 'Broad thematic academic survey' },
                  ].map(item => (
                    <div
                      key={item.id}
                      onClick={() => setScope(item.id as typeof scope)}
                      className={`p-3 rounded-xl border cursor-pointer transition-all ${
                        scope === item.id
                          ? 'bg-blue-50 dark:bg-blue-500/20 border-blue-300 dark:border-blue-500/50 text-blue-900 dark:text-blue-200'
                          : 'border-gray-200 dark:border-white/[0.06] hover:bg-gray-50 dark:hover:bg-white/[0.03]'
                      }`}
                    >
                      <div className="font-bold text-[12px]">{item.label}</div>
                      <div className="text-[10px] text-gray-500 dark:text-gray-400 mt-0.5">{item.desc}</div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-2">
                <label className="text-[12px] font-bold uppercase tracking-wider text-gray-600 dark:text-gray-300">
                  Review Structure
                </label>
                <div className="space-y-2">
                  {[
                    { id: 'thematic', label: 'Thematic Clusters', desc: 'Grouped by Neo4j themes & methods' },
                    { id: 'chronological', label: 'Chronological Evolution', desc: 'Ordered over publication timeline' },
                    { id: 'narrative', label: 'Narrative Synthesis', desc: 'Structured problem-method-gap narrative' },
                  ].map(item => (
                    <div
                      key={item.id}
                      onClick={() => setStructure(item.id as typeof structure)}
                      className={`p-3 rounded-xl border cursor-pointer transition-all ${
                        structure === item.id
                          ? 'bg-blue-50 dark:bg-blue-500/20 border-blue-300 dark:border-blue-500/50 text-blue-900 dark:text-blue-200'
                          : 'border-gray-200 dark:border-white/[0.06] hover:bg-gray-50 dark:hover:bg-white/[0.03]'
                      }`}
                    >
                      <div className="font-bold text-[12px]">{item.label}</div>
                      <div className="text-[10px] text-gray-500 dark:text-gray-400 mt-0.5">{item.desc}</div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-2">
                <label className="text-[12px] font-bold uppercase tracking-wider text-gray-600 dark:text-gray-300">
                  Citation Style
                </label>
                <div className="space-y-2">
                  {[
                    { id: 'apa', label: 'APA 7th', desc: 'Inline evidence tags + APA bibliography' },
                    { id: 'ieee', label: 'IEEE Style', desc: 'Numbered source passages & DOIs' },
                    { id: 'nature', label: 'Nature Style', desc: 'Concise numbered academic style' },
                    { id: 'chicago', label: 'Chicago 17th', desc: 'Author-date citation style' },
                  ].map(item => (
                    <div
                      key={item.id}
                      onClick={() => setCitationStyle(item.id as typeof citationStyle)}
                      className={`p-3 rounded-xl border cursor-pointer transition-all ${
                        citationStyle === item.id
                          ? 'bg-blue-50 dark:bg-blue-500/20 border-blue-300 dark:border-blue-500/50 text-blue-900 dark:text-blue-200'
                          : 'border-gray-200 dark:border-white/[0.06] hover:bg-gray-50 dark:hover:bg-white/[0.03]'
                      }`}
                    >
                      <div className="font-bold text-[12px]">{item.label}</div>
                      <div className="text-[10px] text-gray-500 dark:text-gray-400 mt-0.5">{item.desc}</div>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between pt-4 border-t border-gray-100 dark:border-white/[0.06]">
              <button
                type="button"
                onClick={() => setStep(1)}
                className="px-4 py-2 text-gray-600 dark:text-gray-300 text-[12px] font-semibold"
              >
                ← Back to Selection
              </button>
              <button
                type="button"
                onClick={() => void handleStartGeneration()}
                className="px-6 py-2.5 bg-blue-600 hover:bg-blue-500 text-white font-bold text-[13px] rounded-xl shadow-sm flex items-center gap-2"
              >
                <Sparkles className="w-4 h-4" />
                <span>Generate 11-Section Review</span>
              </button>
            </div>
          </div>
        )}

        {/* ── STEP 3: GENERATED REVIEW + SECTION NAV + GAPS + CITATION EXPANSION ── */}
        {step === 3 && (
          <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)] items-start">

            {/* LEFT: SECTION NAVIGATION SIDEBAR */}
            {!isGenerating && reviewSections.length > 0 && (
              <aside className="rounded-2xl border border-gray-200 dark:border-white/[0.06] bg-white dark:bg-[#111D35] p-4 shadow-xs lg:sticky lg:top-[84px] print:hidden space-y-3">
                <div className="flex items-center justify-between border-b border-gray-100 dark:border-white/[0.06] pb-2">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
                    Review Sections
                  </span>
                  <span className="text-[10px] font-bold text-blue-600 dark:text-blue-400">
                    {reviewSections.length}
                  </span>
                </div>
                <nav aria-label="Literature review sections" className="space-y-1 max-h-[60vh] overflow-y-auto pr-1 scrollbar-thin">
                  {reviewSections.map((sec, idx) => (
                    <button
                      key={sec.title}
                      type="button"
                      onClick={() => scrollToSection(idx)}
                      className={`w-full text-left rounded-lg px-2.5 py-2 text-[11.5px] font-medium transition ${
                        activeNavSection === idx
                          ? 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 font-semibold'
                          : 'text-gray-600 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-white/[0.04]'
                      }`}
                    >
                      <span className="line-clamp-2">{idx + 1}. {sec.title}</span>
                    </button>
                  ))}
                </nav>
                <div className="border-t border-gray-100 dark:border-white/[0.06] pt-2.5 flex flex-col gap-1.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setStep(1)}
                    className="text-left font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                  >
                    Change Workspace / Papers
                  </button>
                  <button
                    type="button"
                    onClick={() => setStep(2)}
                    className="text-left font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                  >
                    Adjust Topic / Structure
                  </button>
                </div>
              </aside>
            )}

            {/* RIGHT / MAIN REVIEW DOCUMENT */}
            <div className="rg-glass-elevated rounded-2xl p-6 sm:p-8 space-y-6 lg:col-span-1">
              {isGenerating ? (
                <div className="py-20 text-center flex flex-col items-center justify-center space-y-4">
                  <RefreshCw className="w-8 h-8 text-blue-600 animate-spin" />
                  <h3 className="text-lg font-bold text-gray-900 dark:text-white">{generationStage}</h3>
                  <p className="text-[13px] text-gray-500 dark:text-gray-400 max-w-md">
                    Organizing themes, evidence citations, and corpus-bounded candidate research gaps across {selectedPapers.length} authorized paper(s).
                  </p>
                </div>
              ) : (
                <div className="space-y-6">
                  {generationError && (
                    <div role="alert" className="rounded-xl border border-rose-200 dark:border-rose-800/60 bg-rose-50 dark:bg-rose-950/40 px-4 py-3 text-xs text-rose-800 dark:text-rose-200">
                      {generationError}
                    </div>
                  )}

                  {showSavedDeliverables && savedDeliverables.length > 0 && (
                    <div className="rounded-xl border border-slate-200 dark:border-white/[0.08] bg-slate-50 dark:bg-[#0E172A] p-3.5 space-y-2 print:hidden">
                      <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        Reopen Saved Literature Review Deliverables
                      </span>
                      <div className="grid gap-2 sm:grid-cols-2">
                        {savedDeliverables.map(item => (
                          <button
                            key={item.id}
                            type="button"
                            onClick={() => {
                              const payload = item.output_payload as unknown as LiteratureReviewResponse & {
                                sections?: Array<{ title: string; content: string; citation_indices?: number[] }>;
                              };
                              if (payload?.sections?.length) {
                                requestAbortRef.current?.abort();
                                setStep(3);
                                setGenerationError(null);
                                setReviewSource({ workspaceId: item.workspace_id ?? undefined, paperIds: item.scoped_paper_ids });
                                setReviewMeta(payload);
                                setReviewSections(payload.sections.map(s => ({ title: s.title, content: s.content })));
                                setTopic(item.question || payload.topic || '');
                                setShowSavedDeliverables(false);
                              }
                            }}
                            className="text-left rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-[#111D35] p-2.5 text-xs hover:border-blue-400"
                          >
                            <p className="font-bold text-slate-900 dark:text-white truncate">{item.title}</p>
                            <p className="text-[10.5px] text-slate-400">{item.scoped_paper_ids.length} papers · {item.status}</p>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Grounding & Consistency Status Banner */}
                  <div className="p-4 rounded-xl bg-blue-50/70 dark:bg-blue-950/30 border border-blue-100 dark:border-blue-800/50 space-y-2 text-[12px]">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-blue-900 dark:text-blue-200 font-medium">
                        <span className="font-bold">
                          {reviewMeta?.answer_type === 'grounded_generation'
                            ? '✓ Grounded LLM Synthesis:'
                            : reviewMeta?.answer_type === 'retrieval_only'
                              ? '✓ Retrieval-Only Grounded Synthesis:'
                              : 'ℹ Insufficient Evidence in Selected Corpus:'}
                        </span>{' '}
                        {reviewMeta?.paper_ids?.length ?? selectedPapers.length} authorized paper(s) · {backendCitations.length} passage citation(s) · {themes.length} theme(s) · {gaps.length} candidate gap(s).
                      </div>
                      {reviewMeta?.graph_consistent && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 dark:bg-emerald-950/60 px-2.5 py-0.5 text-[10.5px] font-bold text-emerald-700 dark:text-emerald-300">
                          <Network className="w-3 h-3" /> Graph Consistent
                        </span>
                      )}
                    </div>
                    {(reviewMeta?.inconsistent_graph_paper_ids?.length || 0) > 0 && (
                      <p className="flex items-center gap-1.5 text-[11px] text-amber-800 dark:text-amber-300">
                        <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                        Graph entities were excluded for {reviewMeta?.inconsistent_graph_paper_ids?.length} paper(s) with stale or inconsistent graph generations; only ChromaDB vector passages were used for those works.
                      </p>
                    )}
                    {reviewMeta?.corpus_boundary_disclaimer && (
                      <p className="text-[11px] text-slate-600 dark:text-slate-300">
                        {reviewMeta.corpus_boundary_disclaimer}
                      </p>
                    )}
                  </div>

                  {/* Research Themes Summary */}
                  {themes.length > 0 && (
                    <section aria-label="Organized research themes" className="rounded-xl border border-slate-200 dark:border-white/[0.08] bg-slate-50/70 dark:bg-[#0E172A] p-4 space-y-2.5">
                      <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300 flex items-center gap-1.5">
                        <Network className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                        Organized Research Themes (ChromaDB + Neo4j)
                      </h3>
                      <div className="grid gap-2 sm:grid-cols-2">
                        {themes.map((theme, idx) => (
                          <div key={`${theme.name}-${idx}`} className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-white dark:bg-[#111D35] p-3 text-xs">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-bold text-slate-900 dark:text-white">{theme.name}</span>
                              <span className="rounded bg-emerald-50 dark:bg-emerald-950/60 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                                {theme.theme_type}
                              </span>
                            </div>
                            <p className="mt-1 text-[11px] text-slate-600 dark:text-slate-300 leading-relaxed">
                              {theme.summary}
                            </p>
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* EDITABLE OR RENDERED 11 SECTIONS */}
                  {isEditingOutline ? (
                    <div className="space-y-4">
                      {reviewSections.map((sec, idx) => (
                        <div key={idx} className="p-4 rounded-2xl border border-gray-200 dark:border-white/[0.08] bg-gray-50 dark:bg-[#0E172A] space-y-2.5">
                          <input
                            type="text"
                            value={sec.title}
                            onChange={e => {
                              const val = e.target.value;
                              setReviewSections(prev => prev.map((s, i) => (i === idx ? { ...s, title: val } : s)));
                            }}
                            className="w-full font-bold text-[14px] bg-white dark:bg-[#111D35] border border-gray-200 dark:border-white/[0.08] rounded-xl px-3 py-1.5 text-gray-900 dark:text-white"
                          />
                          <textarea
                            rows={4}
                            value={sec.content}
                            onChange={e => {
                              const val = e.target.value;
                              setReviewSections(prev => prev.map((s, i) => (i === idx ? { ...s, content: val } : s)));
                            }}
                            className="w-full text-[13px] bg-white dark:bg-[#111D35] border border-gray-200 dark:border-white/[0.08] rounded-xl p-3 text-gray-800 dark:text-gray-200 leading-relaxed"
                          />
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="space-y-7 text-gray-800 dark:text-gray-200">
                      <div className="border-b border-gray-200 dark:border-white/[0.06] pb-4">
                        <h1 className="text-2xl sm:text-3xl font-extrabold text-gray-900 dark:text-white leading-tight">
                          {reviewMeta?.topic || topic || 'Research Synthesis'}
                        </h1>
                        <p className="text-[12px] text-gray-500 dark:text-gray-400 mt-2 font-medium">
                          {workspaceScopeMode === 'active' ? `Workspace: ${activeWorkspace.name}` : 'Library Corpus'} · {structure.toUpperCase()} STRUCTURE · {citationStyle.toUpperCase()} CITATIONS
                        </p>
                      </div>

                      {reviewSections.map((sec, idx) => {
                        const secCites = reviewMeta?.sections?.[idx]?.citation_indices || [];
                        return (
                          <div
                            key={`${sec.title}-${idx}`}
                            ref={el => { sectionRefs.current[idx] = el; }}
                            className="space-y-2.5 scroll-mt-24"
                          >
                            <h2 className="text-lg font-bold text-gray-900 dark:text-white">
                              {idx + 1}. {sec.title}
                            </h2>
                            <div className="text-[14px] text-gray-700 dark:text-gray-200 leading-relaxed whitespace-pre-wrap">
                              {renderSectionTextWithInteractiveCitations(sec.content, idx)}
                            </div>

                            {/* Section Citations Quick Expand Strip */}
                            {secCites.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1.5 pt-1 print:hidden">
                                <span className="text-[10.5px] font-semibold text-slate-400">Sources:</span>
                                {secCites.map(cIdx => {
                                  const cit = citationByIndex.get(cIdx);
                                  if (!cit) return null;
                                  const isOpen = expandedCitationKey === `${idx}-${cIdx}`;
                                  return (
                                    <button
                                      key={cIdx}
                                      type="button"
                                      onClick={() => toggleCitationExpand(idx, cIdx)}
                                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10.5px] font-semibold transition ${
                                        isOpen
                                          ? 'border-blue-500 bg-blue-600 text-white'
                                          : 'border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 text-slate-700 dark:text-slate-300 hover:border-blue-300'
                                      }`}
                                    >
                                      [S{cIdx}] {cit.title.slice(0, 36)}{cit.title.length > 36 ? '...' : ''}
                                      {isOpen ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                                    </button>
                                  );
                                })}
                              </div>
                            )}

                            {/* Expanded Supporting Passage Card for this section */}
                            {expandedCitationKey?.startsWith(`${idx}-`) && (() => {
                              const activeCIdx = Number(expandedCitationKey.split('-')[1]);
                              const cit = citationByIndex.get(activeCIdx);
                              if (!cit) return null;
                              const linkUrl = resolveCitationUrl(cit);
                              return (
                                <div className="rounded-xl border border-blue-200 dark:border-blue-800/70 bg-blue-50/50 dark:bg-blue-950/30 p-3.5 text-xs space-y-1.5">
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <span className="font-bold text-slate-900 dark:text-white">
                                      [S{cit.index}] {cit.title}
                                      {cit.page != null ? ` · p.${cit.page}` : ''}
                                      {cit.section ? ` · ${cit.section}` : ''}
                                    </span>
                                    <div className="flex items-center gap-2">
                                      {linkUrl && (
                                        <a
                                          href={linkUrl}
                                          target="_blank"
                                          rel="noreferrer"
                                          className="inline-flex items-center gap-1 font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                                        >
                                          {cit.doi ? `DOI: ${cit.doi}` : 'Source URL'} <ExternalLink className="w-3 h-3" />
                                        </a>
                                      )}
                                      <button
                                        type="button"
                                        onClick={() => { setSelectedPaperId(cit.paper_id); setActivePage('details'); }}
                                        className="font-semibold text-slate-600 dark:text-slate-300 hover:underline"
                                      >
                                        Inspect Paper
                                      </button>
                                    </div>
                                  </div>
                                  <p className="text-slate-700 dark:text-slate-200 leading-relaxed">
                                    &ldquo;{cit.supporting_passage}&rdquo;
                                  </p>
                                </div>
                              );
                            })()}
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {/* CANDIDATE RESEARCH GAPS */}
                  {gaps.length > 0 && (
                    <section aria-label="Candidate research gaps" className="pt-4 border-t border-gray-200 dark:border-white/[0.06] space-y-3">
                      <div className="flex items-center justify-between">
                        <h3 className="text-base font-bold text-gray-900 dark:text-white flex items-center gap-2">
                          <Lightbulb className="w-4 h-4 text-amber-500" />
                          Candidate Research Gaps (Corpus-Bounded)
                        </h3>
                        <span className="rounded-full bg-amber-50 dark:bg-amber-950/60 px-2.5 py-0.5 text-[10.5px] font-bold text-amber-700 dark:text-amber-300">
                          Evidence-Backed Only
                        </span>
                      </div>
                      <div className="grid gap-3">
                        {gaps.map((gap, idx) => (
                          <div key={`${gap.gap_type}-${idx}`} className="rounded-xl border border-amber-200/80 dark:border-amber-800/50 bg-amber-50/40 dark:bg-amber-950/20 p-3.5 text-xs space-y-1.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-bold text-slate-900 dark:text-white">{gap.title}</span>
                              <span className="rounded bg-amber-100 dark:bg-amber-900/60 px-2 py-0.5 text-[10px] font-bold text-amber-800 dark:text-amber-200">
                                {gap.label}
                              </span>
                            </div>
                            <p className="text-slate-700 dark:text-slate-200 leading-relaxed">{gap.description}</p>
                            <p className="text-[10.5px] italic text-slate-500 dark:text-slate-400">{gap.scope_note}</p>
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* GROUNDED REFERENCES WITH CLICKABLE DOIS & PASSAGE EXPANSION */}
                  <section aria-label="Primary cited references" className="pt-6 border-t border-gray-200 dark:border-white/[0.06] space-y-3">
                    <h3 className="text-base font-bold text-gray-900 dark:text-white">
                      Cited Passages &amp; Corpus References ({backendCitations.length || selectedPapers.length})
                    </h3>

                    {backendCitations.length > 0 ? (
                      <div className="space-y-2">
                        {backendCitations.map(cit => {
                          const linkUrl = resolveCitationUrl(cit);
                          const isOpen = expandedCitationKey === `ref-${cit.index}`;
                          return (
                            <div
                              key={`${cit.paper_id}-${cit.chunk_id}-${cit.index}`}
                              className="rounded-xl border border-slate-200 dark:border-white/[0.08] bg-slate-50/70 dark:bg-[#0E172A] p-3 text-xs space-y-1.5"
                            >
                              <div className="flex flex-wrap items-start justify-between gap-2">
                                <div className="min-w-0 flex-1">
                                  <button
                                    type="button"
                                    onClick={() => toggleCitationExpand(0, cit.index)}
                                    className="text-left font-bold text-slate-900 dark:text-white hover:text-blue-600 dark:hover:text-blue-400"
                                  >
                                    [S{cit.index}] {cit.title}
                                  </button>
                                  <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                                    {cit.authors?.length ? `${cit.authors.slice(0, 3).join(', ')} · ` : ''}
                                    {cit.year || 'n.d.'}
                                    {cit.venue ? ` · ${cit.venue}` : ''}
                                    {cit.page != null ? ` · p.${cit.page}` : ''}
                                    {cit.section ? ` · ${cit.section}` : ''}
                                  </p>
                                </div>
                                <div className="flex items-center gap-2 shrink-0">
                                  {linkUrl && (
                                    <a
                                      href={linkUrl}
                                      target="_blank"
                                      rel="noreferrer"
                                      className="inline-flex items-center gap-1 rounded-lg border border-blue-200 dark:border-blue-800/60 bg-white dark:bg-slate-800 px-2 py-1 text-[10.5px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                                    >
                                      {cit.doi ? 'DOI' : 'Source'} <ExternalLink className="w-3 h-3" />
                                    </a>
                                  )}
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setExpandedCitationKey(isOpen ? null : `ref-${cit.index}`)
                                    }
                                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-2 py-1 text-[10.5px] font-semibold text-slate-700 dark:text-slate-200 print:hidden"
                                  >
                                    {isOpen ? 'Hide Passage' : 'View Passage'}
                                    {isOpen ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                                  </button>
                                </div>
                              </div>
                              {isOpen && (
                                <p className="rounded-lg bg-white dark:bg-[#111D35] p-2.5 text-[11.5px] leading-relaxed text-slate-700 dark:text-slate-200 border border-slate-100 dark:border-white/[0.06]">
                                  &ldquo;{cit.supporting_passage}&rdquo;
                                </p>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    ) : selectedPapers.length > 0 ? (
                      <ol className="list-decimal list-inside space-y-2 text-[13px] text-gray-600 dark:text-gray-300">
                        {selectedPapers.map(paper => {
                          const doiUrl = paper.doi
                            ? `https://doi.org/${paper.doi.replace(/^https?:\/\/doi\.org\//i, '')}`
                            : paper.url;
                          return (
                            <li key={paper.id} className="leading-relaxed">
                              <button
                                type="button"
                                onClick={() => { setSelectedPaperId(paper.id); setActivePage('details'); }}
                                className="font-semibold text-gray-800 dark:text-gray-200 hover:text-blue-600 underline decoration-gray-300 text-left"
                              >
                                {paper.title}
                              </button>
                              . {paper.authors.join(', ') || 'Authors unavailable'} ({paper.year || 'n.d.'}).{' '}
                              {doiUrl && (
                                <a href={doiUrl} target="_blank" rel="noreferrer" className="text-blue-600 dark:text-blue-400 hover:underline ml-1">
                                  {doiUrl}
                                </a>
                              )}
                            </li>
                          );
                        })}
                      </ol>
                    ) : (
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        No references available in the empty corpus scope.
                      </p>
                    )}
                  </section>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
