import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  ArrowUpDown,
  ArrowUpRight,
  BookOpen,
  Bot,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Columns3,
  Copy,
  Database,
  Download,
  Edit3,
  ExternalLink,
  FilePlus2,
  FileText,
  FileUp,
  Folder,
  FolderKanban,
  FolderPlus,
  GitCompare,
  Layers,
  LayoutGrid,
  ListChecks,
  LoaderCircle,
  MessageSquare,
  Network,
  NotebookPen,
  Pin,
  Plus,
  RefreshCw,
  Save,
  Search,
  Send,
  Sparkles,
  Square,
  Table2,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { useApp, type ReadingStatus } from '../../context/AppContext';
import {
  askResearchQuestion,
  buildPrivateUploadFormData,
  fetchAuthorizedPdfBlob,
  getPaperChunks,
  getPaperDetails,
  getPaperGraph,
  getPaperIngestionStatus,
  ingestPaper,
  retryWorkspacePaperIngestion,
  searchPapers,
  uploadWorkspacePaperPdf,
  type IngestionStatus,
  type PaperChunkSummary,
  type ResearchGraph,
} from '../../services/api';
import type { ChatMessage, Paper, ProjectTaskItem, WorkspaceColor, WorkspaceFolderItem } from '../../types';

type AddModalTab = 'upload' | 'identifier' | 'search' | 'library';
type ExamineTab = 'overview' | 'notes' | 'chunks' | 'graph';
type RightPanelTab = 'chat' | 'tasks' | 'notes';
type StatusFilter = 'all' | ReadingStatus | 'indexed';
type PaperViewMode = 'cards' | 'board' | 'table';
type MatrixSortField = 'title' | 'year' | 'folder' | 'stage' | 'index';
type UploadLifecyclePhase =
  | 'idle'
  | 'selected'
  | 'validating'
  | 'uploading'
  | 'uploaded'
  | 'processing'
  | 'indexed'
  | 'failed';

const MAX_CLIENT_PDF_BYTES = 40 * 1024 * 1024;

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DOI_REGEX = /\b(10\.\d{4,9}\/[-._;()/:A-Z0-9]+)\b/i;
const ARXIV_REGEX = /\b(?:arxiv[:\s]*)?(\d{4}\.\d{4,5}(?:v\d+)?)\b/i;

const COLOR_STYLES: Record<WorkspaceColor, { dot: string; badge: string; border: string }> = {
  blue: {
    dot: 'bg-blue-500',
    badge: 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border-blue-200 dark:border-blue-800/60',
    border: 'border-l-blue-500',
  },
  violet: {
    dot: 'bg-violet-500',
    badge: 'bg-violet-50 dark:bg-violet-950/60 text-violet-700 dark:text-violet-300 border-violet-200 dark:border-violet-800/60',
    border: 'border-l-violet-500',
  },
  emerald: {
    dot: 'bg-emerald-500',
    badge: 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800/60',
    border: 'border-l-emerald-500',
  },
  amber: {
    dot: 'bg-amber-500',
    badge: 'bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border-amber-200 dark:border-amber-800/60',
    border: 'border-l-amber-500',
  },
  rose: {
    dot: 'bg-rose-500',
    badge: 'bg-rose-50 dark:bg-rose-950/60 text-rose-700 dark:text-rose-300 border-rose-200 dark:border-rose-800/60',
    border: 'border-l-rose-500',
  },
  cyan: {
    dot: 'bg-cyan-500',
    badge: 'bg-cyan-50 dark:bg-cyan-950/60 text-cyan-700 dark:text-cyan-300 border-cyan-200 dark:border-cyan-800/60',
    border: 'border-l-cyan-500',
  },
};

function cleanTitleFromFileName(name: string): string {
  return (
    name
      .replace(/\.[^.]+$/, '')
      .replace(/[_-]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim() || 'Uploaded Research Paper'
  );
}

export const WorkspacesPage: React.FC = () => {
  const {
    workspaces,
    activeWorkspaceId,
    activeWorkspace,
    activeWorkspacePapers,
    allPapers,
    savedPaperIds,
    setActiveWorkspaceId,
    createUserWorkspace,
    updateWorkspaceMeta,
    deleteLocalWorkspace,
    addFolderToWorkspace,
    renameFolderInWorkspace,
    deleteFolderInWorkspace,
    assignPaperFolder,
    savePaperNoteToWorkspace,
    addProjectTask,
    editProjectTask,
    toggleProjectTask,
    removeProjectTask,
    chatSessionsByWorkspace,
    loadChatMessagesForSession,
    createChatSessionInWorkspace,
    updateChatSessionInWorkspace,
    deleteChatSessionInWorkspace,
    persistChatMessageInSession,
    addPaperToWorkspaceState,
    removePaperFromWorkspaceState,
    refreshRemoteWorkspaces,
    refreshActiveWorkspaceOrganizer,
    workspaceSyncLoading,
    workspaceSyncError,
    workspaceBundleLoading,
    workspaceBundleError,
    workspaceMutationError,
    clearWorkspaceMutationError,
    paperReadingStatus,
    setPaperReadingStatus,
    paperNotes,
    setPaperNote,
    scratchpad,
    comparisonPaperIds,
    toggleComparisonPaper,
    clearComparison,
    setSelectedPaperId,
    setActivePage,
  } = useApp();

  // Left Project Rail state
  const [projectSearch, setProjectSearch] = useState('');
  const [isNewWorkspaceOpen, setIsNewWorkspaceOpen] = useState(false);
  const [newWorkspaceName, setNewWorkspaceName] = useState('');
  const [newWorkspaceDesc, setNewWorkspaceDesc] = useState('');
  const [newWorkspaceColor, setNewWorkspaceColor] = useState<WorkspaceColor>('blue');
  const [creatingWorkspace, setCreatingWorkspace] = useState(false);
  const [createWorkspaceError, setCreateWorkspaceError] = useState<string | null>(null);

  // Project Folder filtering, creation & inline rename
  const [activeFolderFilter, setActiveFolderFilter] = useState<'__all__' | '__unfiled__' | string>('__all__');
  const [isAddingFolder, setIsAddingFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [folderBusy, setFolderBusy] = useState(false);
  const [renamingFolderId, setRenamingFolderId] = useState<string | null>(null);
  const [renameFolderText, setRenameFolderText] = useState('');

  // Project inline editing
  const [isEditingProject, setIsEditingProject] = useState(false);
  const [editProjectName, setEditProjectName] = useState('');
  const [editProjectDesc, setEditProjectDesc] = useState('');
  const [editProjectColor, setEditProjectColor] = useState<WorkspaceColor>('blue');
  const [savingProjectMeta, setSavingProjectMeta] = useState(false);

  // Add / Upload modal
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [addTab, setAddTab] = useState<AddModalTab>('upload');
  const [targetUploadFolderId, setTargetUploadFolderId] = useState<string>('');

  // Upload file form state
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadFileName, setUploadFileName] = useState('');
  const [uploadTitle, setUploadTitle] = useState('');
  const [uploadAuthors, setUploadAuthors] = useState('');
  const [uploadYear, setUploadYear] = useState(String(new Date().getFullYear()));
  const [uploadIdentifier, setUploadIdentifier] = useState('');
  const [uploadAbstract, setUploadAbstract] = useState('');
  const [uploadPreviewText, setUploadPreviewText] = useState('');
  const [uploadPhase, setUploadPhase] = useState<UploadLifecyclePhase>('idle');
  const [uploadProgressPct, setUploadProgressPct] = useState(0);
  const [uploadedPaperIdForStatus, setUploadedPaperIdForStatus] = useState<string | null>(null);
  const [uploadBusy, setUploadBusy] = useState(false);
  const [uploadFeedback, setUploadFeedback] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const uploadAbortRef = useRef<AbortController | null>(null);

  // Import by identifier / URL
  const [identifierInput, setIdentifierInput] = useState('');
  const [identifierLoading, setIdentifierLoading] = useState(false);
  const [identifierError, setIdentifierError] = useState<string | null>(null);

  // Search OpenAlex inside modal
  const [modalSearchQuery, setModalSearchQuery] = useState('');
  const [modalSearchResults, setModalSearchResults] = useState<Paper[]>([]);
  const [modalSearchLoading, setModalSearchLoading] = useState(false);
  const [modalSearchError, setModalSearchError] = useState<string | null>(null);
  const [addingPaperId, setAddingPaperId] = useState<string | null>(null);

  // Workspace paper list, view, matrix sort & selection
  const preferredView = (activeWorkspace.preferences?.viewMode as PaperViewMode) || 'cards';
  const [localViewMode, setLocalViewMode] = useState<PaperViewMode>(preferredView);
  const [matrixSortField, setMatrixSortField] = useState<MatrixSortField>('title');
  const [matrixSortDir, setMatrixSortDir] = useState<'asc' | 'desc'>('asc');
  const [paperFilter, setPaperFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [ingestionByPaper, setIngestionByPaper] = useState<Record<string, IngestionStatus>>({});
  const [ingestingPaperId, setIngestingPaperId] = useState<string | null>(null);
  const [workspaceActionError, setWorkspaceActionError] = useState<string | null>(null);
  const pollCountRef = useRef(0);

  // Inline / Top-Split Paper Examiner state
  const [examinedPaperId, setExaminedPaperId] = useState<string | null>(null);
  const [isExaminerOpen, setIsExaminerOpen] = useState(false);
  const [examineTab, setExamineTab] = useState<ExamineTab>('overview');
  const [paperNoteSaved, setPaperNoteSaved] = useState<string | null>(null);
  const [chunksByPaper, setChunksByPaper] = useState<Record<string, PaperChunkSummary[]>>({});
  const [chunksLoading, setChunksLoading] = useState(false);
  const [chunksError, setChunksError] = useState<string | null>(null);
  const [highlightedChunkId, setHighlightedChunkId] = useState<string | null>(null);
  const [graphByPaper, setGraphByPaper] = useState<Record<string, ResearchGraph>>({});
  const [graphLoading, setGraphLoading] = useState(false);
  const [graphError, setGraphError] = useState<string | null>(null);
  const [pdfPreviewPaperId, setPdfPreviewPaperId] = useState<string | null>(null);
  const [pdfPreviewUrl, setPdfPreviewUrl] = useState<string | null>(null);
  const [pdfPreviewLoading, setPdfPreviewLoading] = useState(false);
  const [pdfPreviewError, setPdfPreviewError] = useState<string | null>(null);
  const [pdfDownloadingId, setPdfDownloadingId] = useState<string | null>(null);

  // Right panel: Persistent Chatbot + Milestones + Workspace Notes
  const [rightTab, setRightTab] = useState<RightPanelTab>('chat');
  const [activeChatSessionByWorkspace, setActiveChatSessionByWorkspace] = useState<Record<string, string>>({});
  const [chatMessagesBySession, setChatMessagesBySession] = useState<Record<string, ChatMessage[]>>({});
  const [chatHistoryLoading, setChatHistoryLoading] = useState(false);
  const [chatHistoryError, setChatHistoryError] = useState<string | null>(null);
  const [chatPrompt, setChatPrompt] = useState('');
  const [chatScopeMode, setChatScopeMode] = useState<'workspace' | 'folder' | 'selected'>('workspace');
  const [chatLoading, setChatLoading] = useState(false);
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null);
  const [expandedCitationsMsgId, setExpandedCitationsMsgId] = useState<string | null>(null);
  const [editingSessionId, setEditingSessionId] = useState<string | null>(null);
  const [editingSessionTitle, setEditingSessionTitle] = useState('');

  // Milestone create & edit state
  const [newTaskLabel, setNewTaskLabel] = useState('');
  const [newTaskDesc, setNewTaskDesc] = useState('');
  const [newTaskDate, setNewTaskDate] = useState('');
  const [milestoneBusy, setMilestoneBusy] = useState(false);
  const [editingMilestoneId, setEditingMilestoneId] = useState<string | null>(null);
  const [editMilestoneTitle, setEditMilestoneTitle] = useState('');
  const [editMilestoneDesc, setEditMilestoneDesc] = useState('');
  const [editMilestoneDate, setEditMilestoneDate] = useState('');

  // Notes editor draft synchronized per workspace
  const [notesDraftByWs, setNotesDraftByWs] = useState<Record<string, string>>({});
  const [notesSaving, setNotesSaving] = useState(false);
  const [notesSavedAt, setNotesSavedAt] = useState<string | null>(null);

  const chatControllerRef = useRef<AbortController | null>(null);
  const chatHistoryAbortRef = useRef<AbortController | null>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const folderItems: WorkspaceFolderItem[] = useMemo(
    () => activeWorkspace.folderItems || [],
    [activeWorkspace.folderItems],
  );
  const folderNameById = useMemo(
    () => new Map(folderItems.map(f => [f.id, f.name])),
    [folderItems],
  );
  const paperFolderMap = useMemo(
    () => activeWorkspace.paperFolders || {},
    [activeWorkspace.paperFolders],
  );
  const projectTasks: ProjectTaskItem[] = useMemo(
    () => activeWorkspace.tasks || [],
    [activeWorkspace.tasks],
  );
  const workspaceSessions = useMemo(
    () => chatSessionsByWorkspace[activeWorkspaceId] || [],
    [activeWorkspaceId, chatSessionsByWorkspace],
  );
  const activeSessionId = useMemo(() => {
    const chosen = activeChatSessionByWorkspace[activeWorkspaceId];
    if (chosen && workspaceSessions.some(s => s.id === chosen)) return chosen;
    return workspaceSessions[0]?.id || '';
  }, [activeChatSessionByWorkspace, activeWorkspaceId, workspaceSessions]);

  const activeChatMessages = useMemo(
    () => (activeSessionId ? chatMessagesBySession[activeSessionId] || [] : []),
    [activeSessionId, chatMessagesBySession],
  );

  const activeNotesValue = useMemo(
    () => notesDraftByWs[activeWorkspaceId] ?? activeWorkspace.notes ?? '',
    [activeWorkspace.notes, activeWorkspaceId, notesDraftByWs],
  );

  // Load persisted messages when activeSessionId changes (abort stale loads)
  useEffect(() => {
    if (!activeSessionId || !activeWorkspace.isBackendSynced || !UUID_REGEX.test(activeSessionId)) {
      return;
    }
    chatHistoryAbortRef.current?.abort();
    const controller = new AbortController();
    chatHistoryAbortRef.current = controller;
    void Promise.resolve()
      .then(() => {
        if (controller.signal.aborted) return [];
        setChatHistoryLoading(true);
        setChatHistoryError(null);
        return loadChatMessagesForSession(activeWorkspaceId, activeSessionId, controller.signal);
      })
      .then(msgs => {
        if (!controller.signal.aborted) {
          setChatMessagesBySession(prev => ({ ...prev, [activeSessionId]: msgs }));
        }
      })
      .catch(error => {
        if (!controller.signal.aborted) {
          setChatHistoryError(error instanceof Error ? error.message : 'Could not load chat history.');
        }
      })
      .finally(() => {
        if (chatHistoryAbortRef.current === controller) {
          chatHistoryAbortRef.current = null;
          setChatHistoryLoading(false);
        }
      });
    return () => controller.abort();
  }, [activeSessionId, activeWorkspace.isBackendSynced, activeWorkspaceId, loadChatMessagesForSession]);

  const sortedProjects = useMemo(() => {
    const q = projectSearch.trim().toLowerCase();
    return [...workspaces]
      .filter(ws => !q || ws.name.toLowerCase().includes(q) || (ws.description || '').toLowerCase().includes(q))
      .sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)));
  }, [projectSearch, workspaces]);

  const handleSwitchWorkspace = useCallback(
    (workspaceId: string) => {
      chatControllerRef.current?.abort();
      chatHistoryAbortRef.current?.abort();
      setSelectedIds([]);
      setExaminedPaperId(null);
      setIsExaminerOpen(false);
      setActiveFolderFilter('__all__');
      setIsEditingProject(false);
      setRenamingFolderId(null);
      setEditingMilestoneId(null);
      setChatHistoryError(null);
      setActiveWorkspaceId(workspaceId);
      const nextWs = workspaces.find(w => w.id === workspaceId);
      const nextPrefView = (nextWs?.preferences?.viewMode as PaperViewMode) || 'cards';
      setLocalViewMode(nextPrefView);
    },
    [setActiveWorkspaceId, workspaces],
  );

  const handleChangeViewMode = (mode: PaperViewMode) => {
    setLocalViewMode(mode);
    void updateWorkspaceMeta(activeWorkspace.id, {
      preferences: { ...(activeWorkspace.preferences || {}), viewMode: mode },
    }).catch(() => undefined);
  };

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [activeChatMessages, chatLoading]);

  useEffect(() => {
    return () => {
      chatControllerRef.current?.abort();
      chatHistoryAbortRef.current?.abort();
      uploadAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    return () => {
      if (pdfPreviewUrl) URL.revokeObjectURL(pdfPreviewUrl);
    };
  }, [pdfPreviewUrl]);

  // Poll active ingestion jobs
  useEffect(() => {
    const activeEntries = Object.entries(ingestionByPaper).filter(
      ([, value]) => !['ready', 'abstract_only', 'failed', 'discovered'].includes(value.status),
    );
    if (activeEntries.length === 0) {
      pollCountRef.current = 0;
      return;
    }
    const timer = window.setInterval(() => {
      pollCountRef.current += 1;
      if (pollCountRef.current > 120) {
        window.clearInterval(timer);
        return;
      }
      void Promise.all(
        activeEntries.map(async ([localId, status]) => {
          try {
            const next = await getPaperIngestionStatus(status.canonical_paper_id || localId);
            setIngestionByPaper(prev => ({ ...prev, [localId]: next }));
            if (uploadedPaperIdForStatus && (localId === uploadedPaperIdForStatus || next.canonical_paper_id === uploadedPaperIdForStatus)) {
              if (next.status === 'ready') {
                setUploadPhase('indexed');
              } else if (next.status === 'failed') {
                setUploadPhase('failed');
                if (next.error) setUploadError(next.error);
              } else if (['downloading', 'extracting', 'indexing', 'metadata_available'].includes(next.status)) {
                setUploadPhase('processing');
              }
            }
            if (next.status === 'ready' || next.status === 'abstract_only') {
              void refreshRemoteWorkspaces();
            }
          } catch {
            // Keep last known status
          }
        }),
      );
    }, 2000);
    return () => window.clearInterval(timer);
  }, [ingestionByPaper, refreshRemoteWorkspaces, uploadedPaperIdForStatus]);

  const folderCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    let unfiled = 0;
    for (const paper of activeWorkspacePapers) {
      const fid = paperFolderMap[paper.id];
      if (!fid || !folderNameById.has(fid)) {
        unfiled += 1;
      } else {
        counts[fid] = (counts[fid] || 0) + 1;
      }
    }
    return { counts, unfiled };
  }, [activeWorkspacePapers, folderNameById, paperFolderMap]);

  const folderFilteredPapers = useMemo(() => {
    if (activeFolderFilter === '__all__') return activeWorkspacePapers;
    if (activeFolderFilter === '__unfiled__') {
      return activeWorkspacePapers.filter(p => !paperFolderMap[p.id] || !folderNameById.has(paperFolderMap[p.id]));
    }
    return activeWorkspacePapers.filter(p => paperFolderMap[p.id] === activeFolderFilter);
  }, [activeFolderFilter, activeWorkspacePapers, folderNameById, paperFolderMap]);

  const filteredWorkspacePapers = useMemo(() => {
    const q = paperFilter.trim().toLowerCase();
    const list = folderFilteredPapers.filter(paper => {
      const folderLabel = (folderNameById.get(paperFolderMap[paper.id] || '') || '').toLowerCase();
      const matchesQuery =
        !q ||
        paper.title.toLowerCase().includes(q) ||
        paper.authors.some(a => a.toLowerCase().includes(q)) ||
        (paper.doi || '').toLowerCase().includes(q) ||
        folderLabel.includes(q);
      if (!matchesQuery) return false;
      if (statusFilter === 'all') return true;
      if (statusFilter === 'indexed') {
        const live = ingestionByPaper[paper.id];
        return Boolean(paper.vectorReady || live?.vector_ready || live?.status === 'ready');
      }
      return (paperReadingStatus[paper.id] || 'to_read') === statusFilter;
    });

    if (localViewMode !== 'table') return list;
    return [...list].sort((a, b) => {
      let cmp = 0;
      if (matrixSortField === 'title') {
        cmp = a.title.localeCompare(b.title);
      } else if (matrixSortField === 'year') {
        cmp = (a.year || 0) - (b.year || 0);
      } else if (matrixSortField === 'folder') {
        const fa = folderNameById.get(paperFolderMap[a.id] || '') || 'Unfiled';
        const fb = folderNameById.get(paperFolderMap[b.id] || '') || 'Unfiled';
        cmp = fa.localeCompare(fb);
      } else if (matrixSortField === 'stage') {
        const sa = paperReadingStatus[a.id] || 'to_read';
        const sb = paperReadingStatus[b.id] || 'to_read';
        cmp = sa.localeCompare(sb);
      } else if (matrixSortField === 'index') {
        const ia = Number(Boolean(a.vectorReady || ingestionByPaper[a.id]?.vector_ready));
        const ib = Number(Boolean(b.vectorReady || ingestionByPaper[b.id]?.vector_ready));
        cmp = ia - ib;
      }
      return matrixSortDir === 'asc' ? cmp : -cmp;
    });
  }, [
    folderFilteredPapers,
    folderNameById,
    ingestionByPaper,
    localViewMode,
    matrixSortDir,
    matrixSortField,
    paperFilter,
    paperFolderMap,
    paperReadingStatus,
    statusFilter,
  ]);

  const examinedPaper = useMemo(() => {
    if (!isExaminerOpen) return null;
    return (
      activeWorkspacePapers.find(p => p.id === examinedPaperId) ||
      filteredWorkspacePapers[0] ||
      activeWorkspacePapers[0] ||
      null
    );
  }, [activeWorkspacePapers, examinedPaperId, filteredWorkspacePapers, isExaminerOpen]);

  const libraryCandidates = useMemo(() => {
    const inWorkspace = new Set(activeWorkspacePapers.map(p => p.id));
    return allPapers.filter(p => !inWorkspace.has(p.id));
  }, [activeWorkspacePapers, allPapers]);

  const workspaceStats = useMemo(() => {
    let vectorCount = 0;
    let graphCount = 0;
    let completedCount = 0;
    let readingCount = 0;
    for (const paper of activeWorkspacePapers) {
      const live = ingestionByPaper[paper.id];
      if (paper.vectorReady || live?.vector_ready || live?.status === 'ready') vectorCount += 1;
      if (paper.graphReady || live?.graph_ready) graphCount += 1;
      const st = paperReadingStatus[paper.id];
      if (st === 'completed') completedCount += 1;
      if (st === 'reading') readingCount += 1;
    }
    const total = activeWorkspacePapers.length;
    const progressPct = total > 0 ? Math.round((completedCount / total) * 100) : 0;
    return { total, vectorCount, graphCount, completedCount, readingCount, progressPct };
  }, [activeWorkspacePapers, ingestionByPaper, paperReadingStatus]);

  const handleCreateWorkspace = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!newWorkspaceName.trim() || creatingWorkspace) return;
    setCreatingWorkspace(true);
    setCreateWorkspaceError(null);
    try {
      await createUserWorkspace(newWorkspaceName.trim(), newWorkspaceDesc.trim(), newWorkspaceColor);
      setNewWorkspaceName('');
      setNewWorkspaceDesc('');
      setNewWorkspaceColor('blue');
      setActiveFolderFilter('__all__');
      setIsNewWorkspaceOpen(false);
    } catch (error) {
      setCreateWorkspaceError(error instanceof Error ? error.message : 'Failed to create workspace in cloud.');
    } finally {
      setCreatingWorkspace(false);
    }
  };

  const handleStartEditProject = () => {
    setEditProjectName(activeWorkspace.name);
    setEditProjectDesc(activeWorkspace.description || '');
    setEditProjectColor(activeWorkspace.color || 'blue');
    setIsEditingProject(true);
  };

  const handleSaveEditProject = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editProjectName.trim() || savingProjectMeta) return;
    setSavingProjectMeta(true);
    try {
      await updateWorkspaceMeta(activeWorkspace.id, {
        name: editProjectName.trim(),
        description: editProjectDesc.trim(),
        color: editProjectColor,
      });
      setIsEditingProject(false);
    } catch {
      // Mutation error surfaced by AppContext
    } finally {
      setSavingProjectMeta(false);
    }
  };

  const handleAddFolder = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!newFolderName.trim() || folderBusy) return;
    setFolderBusy(true);
    try {
      const created = await addFolderToWorkspace(activeWorkspace.id, newFolderName.trim());
      if (created) {
        setActiveFolderFilter(created.id);
        setNewFolderName('');
        setIsAddingFolder(false);
      }
    } finally {
      setFolderBusy(false);
    }
  };

  const handleConfirmRenameFolder = async (folderId: string) => {
    if (!renameFolderText.trim() || folderBusy) return;
    setFolderBusy(true);
    try {
      await renameFolderInWorkspace(activeWorkspace.id, folderId, renameFolderText.trim());
      setRenamingFolderId(null);
    } finally {
      setFolderBusy(false);
    }
  };

  const handleSafeDeleteFolder = async (folder: WorkspaceFolderItem) => {
    if (folderBusy) return;
    setFolderBusy(true);
    try {
      await deleteFolderInWorkspace(activeWorkspace.id, folder.id);
      if (activeFolderFilter === folder.id) {
        setActiveFolderFilter('__all__');
      }
    } finally {
      setFolderBusy(false);
    }
  };

  const handleSaveWorkspaceNotes = async () => {
    if (notesSaving) return;
    setNotesSaving(true);
    try {
      await updateWorkspaceMeta(activeWorkspace.id, { notes: activeNotesValue });
      setNotesSavedAt(new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
    } catch {
      // Surfaced via workspaceMutationError
    } finally {
      setNotesSaving(false);
    }
  };

  const handleCreateMilestone = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!newTaskLabel.trim() || milestoneBusy) return;
    setMilestoneBusy(true);
    try {
      await addProjectTask(
        activeWorkspace.id,
        newTaskLabel.trim(),
        newTaskDesc.trim(),
        newTaskDate || null,
      );
      setNewTaskLabel('');
      setNewTaskDesc('');
      setNewTaskDate('');
    } finally {
      setMilestoneBusy(false);
    }
  };

  const handleSaveMilestoneEdit = async (taskId: string) => {
    if (!editMilestoneTitle.trim() || milestoneBusy) return;
    setMilestoneBusy(true);
    try {
      await editProjectTask(activeWorkspace.id, taskId, {
        label: editMilestoneTitle.trim(),
        description: editMilestoneDesc.trim(),
        targetDate: editMilestoneDate || null,
        clearTargetDate: !editMilestoneDate,
      });
      setEditingMilestoneId(null);
    } finally {
      setMilestoneBusy(false);
    }
  };

  const handleExportMarkdown = () => {
    const lines: string[] = [
      `# Project: ${activeWorkspace.name}`,
      activeWorkspace.description ? `> ${activeWorkspace.description}` : '',
      `Generated: ${new Date().toLocaleString()}`,
      `Papers: ${workspaceStats.total} | Vector Ready: ${workspaceStats.vectorCount} | Graph Ready: ${workspaceStats.graphCount}`,
      '',
    ];
    if (projectTasks.length > 0) {
      lines.push('## Milestones');
      for (const task of projectTasks) {
        lines.push(`- [${task.done ? 'x' : ' '}] ${task.label}${task.targetDate ? ` (Due: ${task.targetDate})` : ''}`);
      }
      lines.push('');
    }
    if (activeNotesValue.trim()) {
      lines.push('## Workspace Research Notes', activeNotesValue.trim(), '');
    }
    lines.push('## Organized Papers');
    for (const paper of activeWorkspacePapers) {
      const folderLabel = folderNameById.get(paperFolderMap[paper.id] || '') || 'Unfiled';
      const statusLabel = (paperReadingStatus[paper.id] || 'to_read').replace('_', ' ');
      const note = paperNotes[paper.id]?.trim();
      lines.push(
        `### ${paper.title}`,
        `- **Folder:** ${folderLabel} | **Status:** ${statusLabel}${paper.year ? ` | **Year:** ${paper.year}` : ''}`,
        paper.authors.length ? `- **Authors:** ${paper.authors.join(', ')}` : '',
        paper.doi ? `- **DOI:** ${paper.doi}` : '',
        paper.abstract ? `\n${paper.abstract}` : '',
        note ? `\n**Paper Notes:**\n${note}` : '',
        '',
      );
    }
    const blob = new Blob([lines.filter(Boolean).join('\n')], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${activeWorkspace.name.replace(/[^a-z0-9-_]+/gi, '-').toLowerCase()}-dossier.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportBibtex = () => {
    const entries = activeWorkspacePapers.map(paper => {
      const key = (paper.id || 'paper').replace(/[^a-z0-9]/gi, '').slice(-20) || 'ref';
      return (
        paper.bibtex ||
        `@article{${key},\n  title={${paper.title}},\n  author={${paper.authors.join(' and ')}},\n  journal={${paper.venue || paper.source || 'ResearchGraph'}},\n  year={${paper.year || ''}}${paper.doi ? `,\n  doi={${paper.doi}}` : ''}\n}`
      );
    });
    const blob = new Blob([entries.join('\n\n')], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${activeWorkspace.name.replace(/[^a-z0-9-_]+/gi, '-').toLowerCase()}-references.bib`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const resetUploadForm = () => {
    uploadAbortRef.current?.abort();
    setUploadFile(null);
    setUploadFileName('');
    setUploadTitle('');
    setUploadAuthors('');
    setUploadYear(String(new Date().getFullYear()));
    setUploadIdentifier('');
    setUploadAbstract('');
    setUploadPreviewText('');
    setUploadPhase('idle');
    setUploadProgressPct(0);
    setUploadedPaperIdForStatus(null);
    setUploadError(null);
    setUploadFeedback(null);
  };

  const processSelectedFile = async (file: File) => {
    setUploadError(null);
    setUploadFeedback(null);
    setUploadFileName(file.name);
    setUploadProgressPct(0);
    setUploadedPaperIdForStatus(null);
    setUploadPhase('validating');

    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    if (ext !== 'pdf') {
      setUploadFile(null);
      setUploadPhase('failed');
      setUploadError('Only PDF (.pdf) documents can be uploaded to private research storage.');
      return;
    }
    if (file.size === 0) {
      setUploadFile(null);
      setUploadPhase('failed');
      setUploadError('The selected PDF file is empty (0 bytes).');
      return;
    }
    if (file.size > MAX_CLIENT_PDF_BYTES) {
      setUploadFile(null);
      setUploadPhase('failed');
      setUploadError('The selected PDF exceeds the 40 MB maximum upload size.');
      return;
    }
    if (file.type && !['application/pdf', 'application/x-pdf'].includes(file.type.toLowerCase())) {
      setUploadFile(null);
      setUploadPhase('failed');
      setUploadError(`Unsupported file MIME type "${file.type}". Please select a valid PDF document.`);
      return;
    }

    const baseTitle = cleanTitleFromFileName(file.name);
    const arxivFromName = file.name.match(ARXIV_REGEX)?.[1];

    try {
      const headerSlice = await file.slice(0, 5).arrayBuffer();
      const headerText = new TextDecoder('latin1').decode(headerSlice);
      if (headerText !== '%PDF-') {
        setUploadFile(null);
        setUploadPhase('failed');
        setUploadError('Invalid file header: selected file is not a valid PDF (%PDF- signature missing).');
        return;
      }

      const slice = file.slice(0, 262_144);
      const buffer = await slice.arrayBuffer();
      const decoded = new TextDecoder('utf-8', { fatal: false }).decode(buffer);

      const pdfTitleMatch = decoded.match(/\/Title\s*\(([^()]{3,160})\)/);
      const pdfAuthorMatch = decoded.match(/\/Author\s*\(([^()]{2,120})\)/);
      const doiInPdf = decoded.match(DOI_REGEX)?.[1];
      const arxivInPdf = decoded.match(ARXIV_REGEX)?.[1] || arxivFromName;

      setUploadFile(file);
      setUploadPhase('selected');
      setUploadTitle(pdfTitleMatch?.[1]?.replace(/\\([()\\])/g, '$1').trim() || baseTitle);
      if (pdfAuthorMatch?.[1]) {
        setUploadAuthors(pdfAuthorMatch[1].replace(/\\([()\\])/g, '$1').trim());
      }
      if (doiInPdf) setUploadIdentifier(doiInPdf);
      else if (arxivInPdf) setUploadIdentifier(`arxiv:${arxivInPdf}`);

      const asciiRuns = decoded.match(/[A-Za-z0-9 ,.;:()\-/'"]{30,}/g) || [];
      const readableSample = asciiRuns
        .filter(run => !run.includes('endobj') && !run.includes('stream') && !run.includes('FlateDecode'))
        .slice(0, 12)
        .join(' ')
        .replace(/\s+/g, ' ')
        .trim();
      setUploadPreviewText(readableSample);
    } catch {
      setUploadFile(null);
      setUploadPhase('failed');
      setUploadTitle(baseTitle);
      setUploadError('Could not read the selected PDF bytes.');
    }
  };

  const attachPaperAndFolder = async (paper: Paper) => {
    await addPaperToWorkspaceState(paper, activeWorkspace.id, targetUploadFolderId || null);
    setExaminedPaperId(paper.id);
  };

  const handleUploadSubmit = async () => {
    setUploadError(null);
    setUploadFeedback(null);
    if (!uploadFile) {
      setUploadError('Please select a valid PDF document first.');
      return;
    }
    const cleanedTitle = uploadTitle.trim();
    if (!cleanedTitle) {
      setUploadError('Please provide a paper title.');
      return;
    }
    if (!activeWorkspace.isBackendSynced || !UUID_REGEX.test(activeWorkspace.id)) {
      setUploadError('Sign in to a cloud-synced workspace to upload private PDFs.');
      return;
    }

    uploadAbortRef.current?.abort();
    const controller = new AbortController();
    uploadAbortRef.current = controller;
    setUploadBusy(true);
    setUploadPhase('uploading');
    setUploadProgressPct(0);

    try {
      const formData = buildPrivateUploadFormData({
        file: uploadFile,
        title: cleanedTitle,
        authors: uploadAuthors.trim(),
        publicationYear: uploadYear.trim(),
        abstract: uploadAbstract.trim(),
        externalId: uploadIdentifier.trim(),
        folderId: targetUploadFolderId || null,
      });

      const res = await uploadWorkspacePaperPdf(activeWorkspace.id, formData, {
        onProgress: pct => setUploadProgressPct(pct),
        signal: controller.signal,
      });

      const canonicalId = res.paper_id;
      const resolvedPaper: Paper = {
        id: canonicalId,
        title: res.paper?.title || cleanedTitle,
        authors: Array.isArray(res.paper?.authors)
          ? res.paper.authors.map(a => (typeof a === 'string' ? a : a?.name || '')).filter(Boolean)
          : uploadAuthors.split(',').map(a => a.trim()).filter(Boolean),
        year: res.paper?.year || (Number.isFinite(Number(uploadYear)) ? Number(uploadYear) : 0),
        citations: 0,
        citationCountAvailable: false,
        abstract: res.paper?.abstract || uploadAbstract.trim() || 'Private PDF upload.',
        doi: res.paper?.doi || (DOI_REGEX.test(uploadIdentifier.trim()) ? uploadIdentifier.trim() : undefined),
        source: 'Uploaded Paper',
        openAccess: false,
        accessType: 'private_upload',
        assetId: res.asset.id,
        localFileName: res.asset.file_name,
        processingStatus: res.processing_status,
        ingestionStatus: res.ingestion?.status || 'metadata_available',
        vectorReady: Boolean(res.ingestion?.vector_ready),
        graphReady: Boolean(res.ingestion?.graph_ready),
        extractedTextPreview: uploadPreviewText || undefined,
      };

      setUploadedPaperIdForStatus(canonicalId);
      setIngestionByPaper(prev => ({ ...prev, [canonicalId]: res.ingestion }));
      setUploadPhase(
        res.processing_status === 'indexed'
          ? 'indexed'
          : res.processing_status === 'failed'
            ? 'failed'
            : res.processing_status === 'processing'
              ? 'processing'
              : 'uploaded',
      );
      setUploadFeedback(
        res.duplicate_reused
          ? 'Matching PDF checksum found; existing private asset reused and workspace refreshed.'
          : 'Uploaded to private storage. Background text extraction, ChromaDB, and Neo4j indexing started.',
      );

      // Attach while preserving active workspace & active folder context
      await addPaperToWorkspaceState(resolvedPaper, activeWorkspace.id, targetUploadFolderId || null);
      setExaminedPaperId(canonicalId);
      setIsExaminerOpen(true);
      setExamineTab('overview');
    } catch (error) {
      setUploadPhase('failed');
      setUploadError(error instanceof Error ? error.message : 'Private PDF upload failed.');
    } finally {
      if (uploadAbortRef.current === controller) {
        uploadAbortRef.current = null;
      }
      setUploadBusy(false);
    }
  };

  const handleRetryPrivateIngestion = async (paper: Paper) => {
    setIngestingPaperId(paper.id);
    setWorkspaceActionError(null);
    setUploadError(null);
    try {
      const res = await retryWorkspacePaperIngestion(activeWorkspace.id, paper.id);
      setIngestionByPaper(prev => ({ ...prev, [paper.id]: res.ingestion, [res.paper_id]: res.ingestion }));
      setUploadedPaperIdForStatus(res.paper_id);
      setUploadPhase('processing');
    } catch (error) {
      setWorkspaceActionError(error instanceof Error ? error.message : 'Could not retry private PDF indexing.');
    } finally {
      setIngestingPaperId(null);
    }
  };

  const handlePreviewPrivatePdf = async (paper: Paper) => {
    setPdfPreviewLoading(true);
    setPdfPreviewError(null);
    try {
      const blob = await fetchAuthorizedPdfBlob(paper.id, {
        workspaceId: activeWorkspace.isBackendSynced ? activeWorkspace.id : undefined,
        disposition: 'inline',
      });
      const url = URL.createObjectURL(blob);
      if (pdfPreviewUrl) URL.revokeObjectURL(pdfPreviewUrl);
      setPdfPreviewUrl(url);
      setPdfPreviewPaperId(paper.id);
    } catch (error) {
      setPdfPreviewError(error instanceof Error ? error.message : 'Could not open private PDF preview.');
    } finally {
      setPdfPreviewLoading(false);
    }
  };

  const handleDownloadPrivatePdf = async (paper: Paper) => {
    setPdfDownloadingId(paper.id);
    setPdfPreviewError(null);
    try {
      const blob = await fetchAuthorizedPdfBlob(paper.id, {
        workspaceId: activeWorkspace.isBackendSynced ? activeWorkspace.id : undefined,
        disposition: 'attachment',
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = paper.localFileName || `${paper.title.slice(0, 60)}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (error) {
      setPdfPreviewError(error instanceof Error ? error.message : 'Could not download private PDF.');
    } finally {
      setPdfDownloadingId(null);
    }
  };

  const handleImportByIdentifier = async (event: React.FormEvent) => {
    event.preventDefault();
    const cleaned = identifierInput.trim();
    if (!cleaned || identifierLoading) return;
    setIdentifierLoading(true);
    setIdentifierError(null);
    try {
      let details: Paper | null = null;
      try {
        details = await getPaperDetails(cleaned);
      } catch {
        details = null;
      }
      const status = await ingestPaper(cleaned);
      const canonicalId = status.canonical_paper_id || status.paper_id || cleaned;
      const importedPaper: Paper = {
        id: canonicalId,
        title: details?.title || cleaned,
        authors: details?.authors || [],
        year: details?.year || 0,
        citations: details?.citations ?? 0,
        citationCountAvailable: false,
        abstract: details?.abstract || 'Metadata retrieved from backend index.',
        venue: details?.venue,
        doi: details?.doi,
        url: details?.url,
        pdfUrl: details?.pdfUrl,
        source: details?.source || 'Backend Index',
        openAccess: details?.openAccess,
        ingestionStatus: status.status,
        vectorReady: Boolean(status.vector_ready),
        graphReady: Boolean(status.graph_ready),
      };
      setIngestionByPaper(prev => ({ ...prev, [canonicalId]: status }));
      await attachPaperAndFolder(importedPaper);
      setIsExaminerOpen(true);
      setIdentifierInput('');
      setIsAddModalOpen(false);
    } catch (error) {
      setIdentifierError(error instanceof Error ? error.message : 'Could not resolve or ingest identifier.');
    } finally {
      setIdentifierLoading(false);
    }
  };

  const handleModalSearch = async (event: React.FormEvent) => {
    event.preventDefault();
    const cleaned = modalSearchQuery.trim();
    if (!cleaned || modalSearchLoading) return;
    setModalSearchLoading(true);
    setModalSearchError(null);
    try {
      const res = await searchPapers(cleaned, { sort: 'relevance', page: 1 });
      setModalSearchResults(res.papers);
    } catch {
      setModalSearchError('Search failed. Check your connection and try again.');
    } finally {
      setModalSearchLoading(false);
    }
  };

  const handleAddSearchResultPaper = async (paper: Paper, shouldIndex: boolean) => {
    setAddingPaperId(paper.id);
    setWorkspaceActionError(null);
    try {
      if (shouldIndex) {
        const status = await ingestPaper(paper.id);
        const canonicalId = status.canonical_paper_id || paper.id;
        const syncedPaper: Paper = {
          ...paper,
          id: canonicalId,
          ingestionStatus: status.status,
          vectorReady: Boolean(status.vector_ready),
          graphReady: Boolean(status.graph_ready),
        };
        setIngestionByPaper(prev => ({ ...prev, [canonicalId]: status }));
        await attachPaperAndFolder(syncedPaper);
      } else {
        await attachPaperAndFolder(paper);
      }
    } catch (error) {
      setWorkspaceActionError(error instanceof Error ? error.message : 'Could not add paper to project.');
    } finally {
      setAddingPaperId(null);
    }
  };

  const handleStartIngestionForPaper = async (paper: Paper) => {
    setIngestingPaperId(paper.id);
    setWorkspaceActionError(null);
    try {
      const targetId = paper.doi || paper.id;
      const status = await ingestPaper(targetId);
      const canonicalId = status.canonical_paper_id || paper.id;
      setIngestionByPaper(prev => ({ ...prev, [paper.id]: status, [canonicalId]: status }));
      if (canonicalId !== paper.id) {
        await addPaperToWorkspaceState(
          {
            ...paper,
            id: canonicalId,
            ingestionStatus: status.status,
            vectorReady: Boolean(status.vector_ready),
            graphReady: Boolean(status.graph_ready),
          },
          activeWorkspace.id,
          paperFolderMap[paper.id] || null,
        );
      }
    } catch (error) {
      setWorkspaceActionError(error instanceof Error ? error.message : 'Failed to start paper indexing.');
    } finally {
      setIngestingPaperId(null);
    }
  };

  const loadChunksForExaminer = useCallback(async (paperId: string) => {
    setChunksLoading(true);
    setChunksError(null);
    try {
      const res = await getPaperChunks(paperId, 20);
      setChunksByPaper(prev => ({ ...prev, [paperId]: res.chunks || [] }));
    } catch (error) {
      setChunksError(error instanceof Error ? error.message : 'Chunks unavailable for this paper.');
    } finally {
      setChunksLoading(false);
    }
  }, []);

  const loadGraphForExaminer = useCallback(async (paperId: string) => {
    setGraphLoading(true);
    setGraphError(null);
    try {
      const res = await getPaperGraph(paperId);
      setGraphByPaper(prev => ({ ...prev, [paperId]: res }));
    } catch (error) {
      setGraphError(error instanceof Error ? error.message : 'Graph entities unavailable for this paper.');
    } finally {
      setGraphLoading(false);
    }
  }, []);

  const openExaminer = (paper: Paper, tab: ExamineTab = 'overview', focusChunkId: string | null = null) => {
    setExaminedPaperId(paper.id);
    setIsExaminerOpen(true);
    setExamineTab(tab);
    setHighlightedChunkId(focusChunkId);
    if (tab === 'chunks' && !chunksByPaper[paper.id]) {
      void loadChunksForExaminer(paper.id);
    }
    if (tab === 'graph' && !graphByPaper[paper.id]) {
      void loadGraphForExaminer(paper.id);
    }
  };

  const stepExaminerPaper = (direction: -1 | 1) => {
    if (!examinedPaper || filteredWorkspacePapers.length === 0) return;
    const idx = filteredWorkspacePapers.findIndex(p => p.id === examinedPaper.id);
    const nextIdx = (idx + direction + filteredWorkspacePapers.length) % filteredWorkspacePapers.length;
    openExaminer(filteredWorkspacePapers[nextIdx], examineTab);
  };

  const toggleSelectPaper = (paperId: string) => {
    setSelectedIds(prev => (prev.includes(paperId) ? prev.filter(id => id !== paperId) : [...prev, paperId]));
  };

  const handleComparePapersFromWorkspace = () => {
    const candidateIds =
      selectedIds.length >= 2
        ? selectedIds.slice(0, 10)
        : filteredWorkspacePapers.length >= 2
          ? filteredWorkspacePapers.map(p => p.id).slice(0, 10)
          : activeWorkspacePapers.map(p => p.id).slice(0, 10);
    if (candidateIds.length < 2) return;
    clearComparison();
    for (const id of candidateIds) {
      if (!comparisonPaperIds.includes(id)) {
        toggleComparisonPaper(id);
      }
    }
    setActivePage('compare');
  };

  const handleNewChatSession = async () => {
    try {
      const created = await createChatSessionInWorkspace(activeWorkspaceId, {
        title: `Session ${workspaceSessions.length + 1}`,
        scopeMode: chatScopeMode,
        scopedPaperIds: selectedIds,
      });
      setActiveChatSessionByWorkspace(prev => ({ ...prev, [activeWorkspaceId]: created.id }));
      setChatMessagesBySession(prev => ({ ...prev, [created.id]: [] }));
    } catch (error) {
      setChatHistoryError(error instanceof Error ? error.message : 'Failed to create chat session.');
    }
  };

  const handleSendChat = useCallback(async (overridePrompt?: string, explicitPaperIds?: string[]) => {
    const question = (overridePrompt ?? chatPrompt).trim();
    if (!question || chatLoading) return;

    const targetPaperIds =
      explicitPaperIds ??
      (chatScopeMode === 'selected' && selectedIds.length > 0
        ? selectedIds
        : chatScopeMode === 'folder'
          ? folderFilteredPapers.map(p => p.id)
          : activeWorkspacePapers.map(p => p.id));

    let sessionId = activeSessionId;
    if (!sessionId) {
      try {
        const created = await createChatSessionInWorkspace(activeWorkspaceId, {
          title: question.slice(0, 48),
          scopeMode: chatScopeMode,
          scopedPaperIds: targetPaperIds,
        });
        sessionId = created.id;
        setActiveChatSessionByWorkspace(prev => ({ ...prev, [activeWorkspaceId]: created.id }));
      } catch (error) {
        setChatHistoryError(error instanceof Error ? error.message : 'Could not initialize cloud chat session.');
        return;
      }
    }

    const userMsg: ChatMessage = {
      id: `ws-user-${Date.now()}`,
      sender: 'user',
      content: question,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    };

    setChatMessagesBySession(prev => ({
      ...prev,
      [sessionId]: [...(prev[sessionId] || []), userMsg],
    }));
    if (!overridePrompt) setChatPrompt('');
    setChatLoading(true);
    setChatHistoryError(null);

    try {
      await persistChatMessageInSession(activeWorkspaceId, sessionId, userMsg, targetPaperIds);
    } catch (error) {
      setChatHistoryError(error instanceof Error ? error.message : 'Failed to save message to cloud.');
    }

    const backendPaperIds = targetPaperIds.filter(id => !id.startsWith('upload-'));
    const backendWorkspaceId =
      activeWorkspace.isBackendSynced && UUID_REGEX.test(activeWorkspace.id)
        ? activeWorkspace.id
        : undefined;

    const controller = new AbortController();
    chatControllerRef.current = controller;

    try {
      let assistantMsg: ChatMessage;
      if (backendPaperIds.length === 0 && !backendWorkspaceId) {
        const localTitles = activeWorkspacePapers
          .filter(p => targetPaperIds.includes(p.id))
          .map(p => `• ${p.title}`)
          .join('\n');
        assistantMsg = {
          id: `ws-ai-${Date.now()}`,
          sender: 'assistant',
          content:
            activeWorkspacePapers.length === 0
              ? 'This project has no papers yet. Upload a PDF/BibTeX or import from OpenAlex / DOI / arXiv first so I can answer with grounded citations.'
              : `The papers in scope are local browser uploads without a backend vector index yet:\n${localTitles}\n\nAttach a DOI / arXiv ID or add open-access papers to run full RAG + Knowledge Graph retrieval.`,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
          answerType: 'insufficient_context',
        };
      } else {
        const response = await askResearchQuestion(
          question,
          backendPaperIds,
          controller.signal,
          backendWorkspaceId,
        );
        assistantMsg = {
          id: `ws-ai-${Date.now()}`,
          sender: 'assistant',
          content: response.answer,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
          answerType: response.answer_type,
          graphPartial: Boolean(response.graph_partial ?? response.rag_metadata?.graph_partial),
          graphEvidence: response.graph_evidence,
          retryQuestion: question,
          ragMetadata: response.rag_metadata
            ? {
                retrievalMode: response.rag_metadata.retrieval_mode,
                retrievedCount: response.rag_metadata.retrieved_count,
                distinctPapers: response.rag_metadata.distinct_papers,
                graphPartial: response.rag_metadata.graph_partial,
                llmUnavailable: response.rag_metadata.llm_unavailable,
                invalidCitationsRejected: response.rag_metadata.invalid_citations_rejected,
              }
            : undefined,
          citations: response.citations.map(c => ({
            id: c.paper_id,
            paperId: c.paper_id,
            chunkId: c.chunk_id,
            index: c.index,
            title: c.title,
            url: c.url || undefined,
            doi: c.doi || undefined,
            doiUrl: c.doi_url || undefined,
            page: c.page,
            section: c.section,
            supportingPassage: c.supporting_passage,
            accessType: c.access_type,
            score: c.score,
          })),
          relatedConcepts: Array.from(
            new Set(
              (response.graph_evidence || [])
                .map(g => g.entity)
                .filter((e): e is string => Boolean(e)),
            ),
          ).slice(0, 6),
        };
      }

      setChatMessagesBySession(prev => ({
        ...prev,
        [sessionId]: [...(prev[sessionId] || []), assistantMsg],
      }));
      await persistChatMessageInSession(activeWorkspaceId, sessionId, assistantMsg, targetPaperIds).catch(() => undefined);
    } catch (error) {
      if (controller.signal.aborted) return;
      const errMsg: ChatMessage = {
        id: `ws-err-${Date.now()}`,
        sender: 'assistant',
        content: error instanceof Error ? error.message : 'Project chatbot could not complete the request.',
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
        answerType: 'error',
        retryQuestion: question,
      };
      setChatMessagesBySession(prev => ({
        ...prev,
        [sessionId]: [...(prev[sessionId] || []), errMsg],
      }));
    } finally {
      if (chatControllerRef.current === controller) {
        chatControllerRef.current = null;
      }
      setChatLoading(false);
    }
  }, [
    activeSessionId,
    activeWorkspace.id,
    activeWorkspace.isBackendSynced,
    activeWorkspaceId,
    activeWorkspacePapers,
    chatLoading,
    chatPrompt,
    chatScopeMode,
    createChatSessionInWorkspace,
    folderFilteredPapers,
    persistChatMessageInSession,
    selectedIds,
  ]);

  const stopWorkspaceChat = () => {
    chatControllerRef.current?.abort();
    chatControllerRef.current = null;
    setChatLoading(false);
  };

  const quickProjectPrompts = useMemo(() => {
    const scopeName =
      activeFolderFilter !== '__all__' && activeFolderFilter !== '__unfiled__'
        ? folderNameById.get(activeFolderFilter) || activeWorkspace.name
        : activeWorkspace.name;
    return [
      `Summarize the core contributions and evidence across "${scopeName}".`,
      'Compare the methodologies, datasets, and trade-offs across these papers.',
      'What concepts, benchmarks, or entities connect these studies?',
      'What open research gaps and future experiments emerge from this project?',
    ];
  }, [activeFolderFilter, activeWorkspace.name, folderNameById]);

  const upcomingTasks = useMemo(() => projectTasks.filter(t => !t.done), [projectTasks]);
  const completedTasks = useMemo(() => projectTasks.filter(t => t.done), [projectTasks]);
  const activeColor = COLOR_STYLES[activeWorkspace.color || 'blue'];

  const toggleMatrixSort = (field: MatrixSortField) => {
    if (matrixSortField === field) {
      setMatrixSortDir(d => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setMatrixSortField(field);
      setMatrixSortDir('asc');
    }
  };

  return (
    <div className="min-h-full bg-transparent px-4 py-5 sm:px-6 lg:px-8 transition-colors duration-200">
      <div className="mx-auto max-w-[1680px] grid gap-4 xl:grid-cols-[276px_minmax(0,1fr)_396px] items-start">

        {/* ════════════════════════════════════════════════════════════════ */}
        {/* 1. LEFT RAIL: ORGANIZED PROJECTS & FOLDERS                       */}
        {/* ════════════════════════════════════════════════════════════════ */}
        <aside
          aria-label="Projects and folders"
          className="rg-glass-elevated rounded-2xl p-3.5 space-y-4 xl:sticky xl:top-[84px]"
        >
          <div>
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <FolderKanban className="h-4 w-4 text-blue-600 dark:text-blue-400" />
                <h1 className="text-sm font-bold text-slate-900 dark:text-white">Workspaces</h1>
                <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold text-slate-600 dark:text-slate-300">
                  {workspaces.length}
                </span>
              </div>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => {
                    void refreshRemoteWorkspaces();
                    void refreshActiveWorkspaceOrganizer();
                  }}
                  disabled={workspaceSyncLoading || workspaceBundleLoading}
                  title="Sync workspaces with cloud"
                  className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-blue-600 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${(workspaceSyncLoading || workspaceBundleLoading) ? 'animate-spin' : ''}`} />
                </button>
                <button
                  type="button"
                  onClick={() => { setCreateWorkspaceError(null); setIsNewWorkspaceOpen(v => !v); }}
                  className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2 py-1 text-[11px] font-bold text-white hover:bg-blue-700"
                >
                  <Plus className="h-3 w-3" /> New
                </button>
              </div>
            </div>

            {workspaces.length > 3 && (
              <div className="relative mt-2.5">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3 w-3 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={projectSearch}
                  onChange={e => setProjectSearch(e.target.value)}
                  placeholder="Find workspace..."
                  className="h-7 w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 pl-7 pr-2 text-[11px] text-slate-800 dark:text-white outline-none focus:border-blue-500"
                />
              </div>
            )}

            {isNewWorkspaceOpen && (
              <form
                onSubmit={e => void handleCreateWorkspace(e)}
                className="mt-2.5 space-y-2 rounded-xl border border-blue-200 dark:border-blue-800/60 bg-blue-50/40 dark:bg-blue-950/20 p-2.5"
              >
                <input
                  type="text"
                  required
                  value={newWorkspaceName}
                  onChange={e => setNewWorkspaceName(e.target.value)}
                  placeholder="Workspace name..."
                  className="h-8 w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                />
                <input
                  type="text"
                  value={newWorkspaceDesc}
                  onChange={e => setNewWorkspaceDesc(e.target.value)}
                  placeholder="Research focus (optional)"
                  className="h-8 w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                />
                <div className="flex items-center justify-between pt-0.5">
                  <div className="flex items-center gap-1.5">
                    {(Object.keys(COLOR_STYLES) as WorkspaceColor[]).map(c => (
                      <button
                        key={c}
                        type="button"
                        onClick={() => setNewWorkspaceColor(c)}
                        aria-label={`Color ${c}`}
                        className={`h-4 w-4 rounded-full ${COLOR_STYLES[c].dot} ${
                          newWorkspaceColor === c ? 'ring-2 ring-offset-2 ring-blue-500 dark:ring-offset-slate-900' : 'opacity-70 hover:opacity-100'
                        }`}
                      />
                    ))}
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => setIsNewWorkspaceOpen(false)}
                      className="rounded-lg px-2 py-1 text-[11px] text-slate-500 hover:bg-slate-200/60 dark:hover:bg-slate-800"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={creatingWorkspace || !newWorkspaceName.trim()}
                      className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-blue-700 disabled:opacity-50"
                    >
                      {creatingWorkspace && <LoaderCircle className="h-3 w-3 animate-spin" />}
                      Create
                    </button>
                  </div>
                </div>
                {createWorkspaceError && (
                  <p className="text-[11px] font-medium text-rose-600 dark:text-rose-400">{createWorkspaceError}</p>
                )}
              </form>
            )}

            <div className="mt-2.5 space-y-1 max-h-[250px] overflow-y-auto pr-0.5 scrollbar-thin">
              {sortedProjects.map(ws => {
                const isSelected = ws.id === activeWorkspace.id;
                const dotColor = COLOR_STYLES[ws.color || 'blue'].dot;
                return (
                  <div
                    key={ws.id}
                    role="button"
                    tabIndex={0}
                    aria-pressed={isSelected}
                    data-workspace-id={ws.id}
                    className={`group flex items-center gap-2 rounded-xl border px-2.5 py-2 transition cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500/60 ${
                      isSelected
                        ? 'border-blue-300 dark:border-blue-700/70 bg-blue-50/80 dark:bg-blue-950/50 text-blue-950 dark:text-white shadow-2xs'
                        : 'border-transparent hover:bg-slate-50 dark:hover:bg-slate-800/50 text-slate-700 dark:text-slate-300'
                    }`}
                    onClick={() => handleSwitchWorkspace(ws.id)}
                    onKeyDown={e => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        handleSwitchWorkspace(ws.id);
                      }
                    }}
                  >
                    <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${dotColor}`} />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1">
                        {ws.pinned && <Pin className="h-3 w-3 shrink-0 text-amber-500 fill-current" />}
                        <span className="truncate text-xs font-semibold">{ws.name}</span>
                      </div>
                      <span className="block truncate text-[10px] text-slate-400 dark:text-slate-500">
                        {ws.paperIds.length} {ws.paperIds.length === 1 ? 'paper' : 'papers'} · {ws.isBackendSynced ? 'Cloud Synced' : 'Local'}
                      </span>
                    </div>
                    {workspaces.length > 1 && (
                      <button
                        type="button"
                        onClick={e => {
                          e.stopPropagation();
                          void deleteLocalWorkspace(ws.id);
                        }}
                        title="Delete workspace"
                        aria-label={`Delete workspace ${ws.name}`}
                        className="hidden rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 group-hover:block dark:hover:bg-rose-950/40"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Active Workspace Folders (CRUD) */}
          <div className="border-t border-slate-100 dark:border-slate-800 pt-3">
            <div className="flex items-center justify-between">
              <span className="text-[10.5px] font-bold uppercase tracking-wider text-slate-400 dark:text-slate-500">
                Folders
              </span>
              <button
                type="button"
                onClick={() => setIsAddingFolder(v => !v)}
                className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
              >
                <FolderPlus className="h-3 w-3" /> Add
              </button>
            </div>

            {isAddingFolder && (
              <form onSubmit={e => void handleAddFolder(e)} className="mt-2 flex gap-1.5">
                <input
                  type="text"
                  value={newFolderName}
                  onChange={e => setNewFolderName(e.target.value)}
                  placeholder="New folder name..."
                  autoFocus
                  className="h-7 min-w-0 flex-1 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-2 text-[11px] text-slate-900 dark:text-white outline-none focus:border-blue-500"
                />
                <button
                  type="submit"
                  disabled={folderBusy || !newFolderName.trim()}
                  className="h-7 rounded-lg bg-blue-600 px-2 text-[11px] font-bold text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  Add
                </button>
              </form>
            )}

            <div className="mt-2 space-y-1">
              <button
                type="button"
                onClick={() => setActiveFolderFilter('__all__')}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                  activeFolderFilter === '__all__'
                    ? 'bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 font-semibold'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                }`}
              >
                <span className="inline-flex items-center gap-2">
                  <Layers className="h-3.5 w-3.5" /> All Papers
                </span>
                <span className="text-[10px] font-bold">{activeWorkspacePapers.length}</span>
              </button>

              {folderItems.map(folder => (
                <div
                  key={folder.id}
                  className={`group flex items-center justify-between rounded-lg px-2 py-1 text-xs transition ${
                    activeFolderFilter === folder.id
                      ? 'bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 font-semibold'
                      : 'text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                  }`}
                >
                  {renamingFolderId === folder.id ? (
                    <form
                      onSubmit={e => {
                        e.preventDefault();
                        void handleConfirmRenameFolder(folder.id);
                      }}
                      className="flex flex-1 items-center gap-1"
                    >
                      <input
                        type="text"
                        value={renameFolderText}
                        onChange={e => setRenameFolderText(e.target.value)}
                        autoFocus
                        className="h-6 min-w-0 flex-1 rounded border border-blue-400 bg-white dark:bg-slate-900 px-1.5 text-[11px] text-slate-900 dark:text-white outline-none"
                      />
                      <button type="submit" className="text-emerald-600 hover:text-emerald-700" aria-label="Save folder name">
                        <Check className="h-3.5 w-3.5" />
                      </button>
                      <button type="button" onClick={() => setRenamingFolderId(null)} className="text-slate-400" aria-label="Cancel rename">
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </form>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => setActiveFolderFilter(folder.id)}
                        className="inline-flex flex-1 items-center gap-2 min-w-0 text-left py-0.5"
                      >
                        <Folder className="h-3.5 w-3.5 shrink-0 text-amber-500" />
                        <span className="truncate">{folder.name}</span>
                      </button>
                      <div className="flex items-center gap-1 shrink-0">
                        <div className="hidden group-hover:flex items-center gap-0.5">
                          <button
                            type="button"
                            onClick={() => { setRenamingFolderId(folder.id); setRenameFolderText(folder.name); }}
                            title="Rename folder"
                            aria-label={`Rename folder ${folder.name}`}
                            className="p-0.5 text-slate-400 hover:text-blue-600"
                          >
                            <Edit3 className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleSafeDeleteFolder(folder)}
                            title="Delete folder (moves papers to Unfiled)"
                            aria-label={`Delete folder ${folder.name}`}
                            className="p-0.5 text-slate-400 hover:text-rose-600"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </div>
                        <span className="text-[10px] font-bold pl-1">{folderCounts.counts[folder.id] || 0}</span>
                      </div>
                    </>
                  )}
                </div>
              ))}

              <button
                type="button"
                onClick={() => setActiveFolderFilter('__unfiled__')}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                  activeFolderFilter === '__unfiled__'
                    ? 'bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 font-semibold'
                    : 'text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800/50'
                }`}
              >
                <span className="inline-flex items-center gap-2">
                  <FileText className="h-3.5 w-3.5" /> Unfiled
                </span>
                <span className="text-[10px] font-bold">{folderCounts.unfiled}</span>
              </button>
            </div>
          </div>

          {(workspaceSyncError || workspaceBundleError || workspaceMutationError) && (
            <div role="alert" className="rounded-xl border border-amber-200 dark:border-amber-800/60 bg-amber-50 dark:bg-amber-950/40 p-2.5 text-[11px] text-amber-800 dark:text-amber-300 space-y-1.5">
              <div className="flex items-start gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                <span>{workspaceMutationError || workspaceBundleError || workspaceSyncError}</span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    clearWorkspaceMutationError();
                    void refreshRemoteWorkspaces();
                    void refreshActiveWorkspaceOrganizer();
                  }}
                  className="font-bold underline"
                >
                  Retry sync
                </button>
                {workspaceMutationError && (
                  <button type="button" onClick={clearWorkspaceMutationError} className="opacity-80 hover:opacity-100">
                    Dismiss
                  </button>
                )}
              </div>
            </div>
          )}
        </aside>

        {/* ════════════════════════════════════════════════════════════════ */}
        {/* 2. CENTER: STRUCTURED PROJECT WORKBENCH                          */}
        {/* ════════════════════════════════════════════════════════════════ */}
        <div className="min-w-0 space-y-4">

          {/* Project Summary & Command Header */}
          <section className={`rg-glass-elevated rounded-2xl border-l-4 ${activeColor.border} p-4 sm:p-5`}>
            {isEditingProject ? (
              <form onSubmit={e => void handleSaveEditProject(e)} className="space-y-3">
                <div className="grid gap-2.5 sm:grid-cols-2">
                  <input
                    type="text"
                    required
                    value={editProjectName}
                    onChange={e => setEditProjectName(e.target.value)}
                    placeholder="Workspace name"
                    className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-3 text-sm font-bold text-slate-900 dark:text-white outline-none focus:border-blue-500"
                  />
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-slate-500">Color:</span>
                    {(Object.keys(COLOR_STYLES) as WorkspaceColor[]).map(c => (
                      <button
                        key={c}
                        type="button"
                        onClick={() => setEditProjectColor(c)}
                        className={`h-5 w-5 rounded-full ${COLOR_STYLES[c].dot} ${
                          editProjectColor === c ? 'ring-2 ring-offset-2 ring-blue-500 dark:ring-offset-slate-900' : 'opacity-70 hover:opacity-100'
                        }`}
                      />
                    ))}
                  </div>
                  <input
                    type="text"
                    value={editProjectDesc}
                    onChange={e => setEditProjectDesc(e.target.value)}
                    placeholder="Objective or research focus..."
                    className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-3 text-xs text-slate-800 dark:text-slate-100 outline-none focus:border-blue-500 sm:col-span-2"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setIsEditingProject(false)}
                    className="h-8 rounded-lg border border-slate-200 dark:border-slate-700 px-3 text-xs font-semibold text-slate-600 dark:text-slate-300"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={savingProjectMeta}
                    className="inline-flex h-8 items-center gap-1 rounded-lg bg-blue-600 px-3.5 text-xs font-bold text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {savingProjectMeta && <LoaderCircle className="h-3 w-3 animate-spin" />}
                    Save Changes
                  </button>
                </div>
              </form>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-lg font-extrabold tracking-tight text-slate-900 dark:text-white truncate">
                        {activeWorkspace.name}
                      </h2>
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${activeColor.badge}`}>
                        {activeFolderFilter === '__all__'
                          ? 'All Papers'
                          : activeFolderFilter === '__unfiled__'
                            ? 'Unfiled'
                            : folderNameById.get(activeFolderFilter) || 'Folder'}
                      </span>
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        activeWorkspace.isBackendSynced
                          ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300'
                          : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                      }`}>
                        {activeWorkspace.isBackendSynced ? 'Cloud Synced' : 'Browser Workspace'}
                      </span>
                      {workspaceBundleLoading && (
                        <span className="inline-flex items-center gap-1 text-[10.5px] font-medium text-blue-600 dark:text-blue-400">
                          <LoaderCircle className="h-3 w-3 animate-spin" /> Loading workspace...
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      {activeWorkspace.description || 'Structured research workspace for organizing papers, folders, milestones, notes, and grounded Q&A.'}
                    </p>
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => void updateWorkspaceMeta(activeWorkspace.id, { pinned: !activeWorkspace.pinned }).catch(() => undefined)}
                      title={activeWorkspace.pinned ? 'Unpin workspace' : 'Pin workspace'}
                      className={`inline-flex h-8 w-8 items-center justify-center rounded-lg border transition ${
                        activeWorkspace.pinned
                          ? 'border-amber-300 bg-amber-50 dark:bg-amber-950/40 text-amber-600 dark:text-amber-400'
                          : 'border-slate-200 dark:border-slate-700 text-slate-400 hover:text-amber-500'
                      }`}
                    >
                      <Pin className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={handleStartEditProject}
                      title="Edit workspace details"
                      className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 text-slate-500 dark:text-slate-300 hover:border-blue-300 hover:text-blue-600"
                    >
                      <Edit3 className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={handleExportMarkdown}
                      title="Export workspace dossier (.md)"
                      className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 text-[11px] font-semibold text-slate-700 dark:text-slate-200 hover:border-blue-300"
                    >
                      <Download className="h-3.5 w-3.5" /> .md
                    </button>
                    <button
                      type="button"
                      onClick={handleExportBibtex}
                      disabled={activeWorkspacePapers.length === 0}
                      title="Export workspace BibTeX (.bib)"
                      className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 text-[11px] font-semibold text-slate-700 dark:text-slate-200 hover:border-blue-300 disabled:opacity-45"
                    >
                      .bib
                    </button>
                  </div>
                </div>

                {/* Project Metrics + Progress Bar */}
                <div className="grid gap-3 rounded-xl border border-slate-100 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/50 p-3 sm:grid-cols-[1fr_210px] sm:items-center">
                  <div className="flex flex-wrap items-center gap-2 text-[11px] font-semibold">
                    <span className="inline-flex items-center gap-1 rounded-full bg-white dark:bg-slate-800 px-2.5 py-1 text-slate-700 dark:text-slate-200 shadow-2xs">
                      <FileText className="h-3 w-3 text-blue-600 dark:text-blue-400" />
                      {workspaceStats.total} papers
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 dark:bg-blue-950/60 px-2.5 py-1 text-blue-700 dark:text-blue-300">
                      <Database className="h-3 w-3" />
                      {workspaceStats.vectorCount}/{workspaceStats.total} vector
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 dark:bg-emerald-950/60 px-2.5 py-1 text-emerald-700 dark:text-emerald-300">
                      <Network className="h-3 w-3" />
                      {workspaceStats.graphCount}/{workspaceStats.total} graph
                    </span>
                    <span className="inline-flex items-center gap-1 rounded-full bg-violet-50 dark:bg-violet-950/60 px-2.5 py-1 text-violet-700 dark:text-violet-300">
                      <BookOpen className="h-3 w-3" />
                      {workspaceStats.readingCount} reading
                    </span>
                  </div>

                  <div>
                    <div className="mb-1 flex items-center justify-between text-[10.5px] font-semibold text-slate-500 dark:text-slate-400">
                      <span>Reading Progress</span>
                      <span>{workspaceStats.completedCount}/{workspaceStats.total} ({workspaceStats.progressPct}%)</span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-blue-600 to-emerald-500 transition-all duration-300"
                        style={{ width: `${workspaceStats.progressPct}%` }}
                      />
                    </div>
                  </div>
                </div>

                {/* Action Row */}
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setTargetUploadFolderId(
                        activeFolderFilter !== '__all__' && activeFolderFilter !== '__unfiled__' ? activeFolderFilter : '',
                      );
                      setAddTab('upload');
                      setIsAddModalOpen(true);
                    }}
                    className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 text-xs font-bold text-white shadow-xs transition hover:bg-blue-700"
                  >
                    <Upload className="h-3.5 w-3.5" />
                    Upload / Add Papers
                  </button>
                  <button
                    type="button"
                    disabled={activeWorkspacePapers.length < 2 && selectedIds.length < 2}
                    onClick={handleComparePapersFromWorkspace}
                    className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-amber-200 dark:border-amber-800/60 bg-amber-50 dark:bg-amber-950/40 px-3 text-xs font-semibold text-amber-800 dark:text-amber-300 hover:bg-amber-100 dark:hover:bg-amber-900/50 disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    <GitCompare className="h-3.5 w-3.5" />
                    Compare {selectedIds.length >= 2 ? `(${selectedIds.length})` : ''}
                  </button>
                  <button
                    type="button"
                    onClick={() => setActivePage('graph')}
                    className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-emerald-200 dark:border-emerald-800/60 bg-emerald-50 dark:bg-emerald-950/40 px-3 text-xs font-semibold text-emerald-800 dark:text-emerald-300 hover:bg-emerald-100 dark:hover:bg-emerald-900/50"
                  >
                    <Network className="h-3.5 w-3.5" />
                    Project Graph
                  </button>
                  <button
                    type="button"
                    onClick={() => setActivePage('literature')}
                    className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-purple-200 dark:border-purple-800/60 bg-purple-50 dark:bg-purple-950/40 px-3 text-xs font-semibold text-purple-800 dark:text-purple-300 hover:bg-purple-100 dark:hover:bg-purple-900/50"
                  >
                    <BookOpen className="h-3.5 w-3.5" />
                    Lit Review
                  </button>
                </div>
              </div>
            )}

            {workspaceActionError && (
              <div role="alert" className="mt-3 flex items-center justify-between rounded-xl border border-rose-200 dark:border-rose-800/60 bg-rose-50 dark:bg-rose-950/40 px-3.5 py-2 text-xs text-rose-800 dark:text-rose-200">
                <span>{workspaceActionError}</span>
                <button type="button" onClick={() => setWorkspaceActionError(null)} className="ml-2 text-rose-600 dark:text-rose-300 hover:underline">
                  Dismiss
                </button>
              </div>
            )}
          </section>

          {/* SPLIT-TOP DEEP PAPER EXAMINER */}
          {examinedPaper && (
            <section
              aria-label="Paper examiner"
              className="rounded-2xl border border-blue-200 dark:border-blue-800/70 bg-white dark:bg-[#0E172A] shadow-sm overflow-hidden"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800 bg-blue-50/40 dark:bg-blue-950/20 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-blue-600 px-1.5 py-0.5 text-[9.5px] font-bold uppercase tracking-wider text-white">
                      Examiner
                    </span>
                    <span className="text-[11px] text-slate-500 dark:text-slate-400">
                      {examinedPaper.year || 'N/A'} {examinedPaper.venue ? `· ${examinedPaper.venue}` : ''}
                    </span>
                  </div>
                  <h3 className="mt-1 truncate text-sm font-bold text-slate-900 dark:text-white">
                    {examinedPaper.title}
                  </h3>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  <select
                    aria-label="Assign folder in examiner"
                    value={paperFolderMap[examinedPaper.id] || ''}
                    onChange={e => void assignPaperFolder(activeWorkspace.id, examinedPaper.id, e.target.value || null)}
                    className="h-7 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 text-[11px] font-medium text-slate-700 dark:text-slate-200 outline-none"
                  >
                    <option value="">Folder: Unfiled</option>
                    {folderItems.map(f => (
                      <option key={f.id} value={f.id}>{f.name}</option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => stepExaminerPaper(-1)}
                    title="Previous paper"
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:border-blue-300"
                  >
                    <ArrowLeft className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => stepExaminerPaper(1)}
                    title="Next paper"
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:border-blue-300"
                  >
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => setIsExaminerOpen(false)}
                    aria-label="Close examiner"
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-200/60 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-white"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800 px-4 py-2">
                <div className="flex flex-wrap items-center gap-1">
                  {([
                    { id: 'overview', label: 'Abstract & Meta' },
                    { id: 'notes', label: 'Paper Notes' },
                    { id: 'chunks', label: 'Indexed Passages' },
                    { id: 'graph', label: 'Graph Entities' },
                  ] as Array<{ id: ExamineTab; label: string }>).map(tab => (
                    <button
                      key={tab.id}
                      type="button"
                      onClick={() => openExaminer(examinedPaper, tab.id)}
                      className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                        examineTab === tab.id
                          ? 'bg-blue-600 text-white'
                          : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                      }`}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => { setSelectedPaperId(examinedPaper.id); setActivePage('details'); }}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                >
                  Open Full Paper View <ArrowUpRight className="h-3 w-3" />
                </button>
              </div>

              <div className="p-4">
                {examineTab === 'overview' && (
                  <div className="space-y-3">
                    <p className="text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                      {examinedPaper.abstract}
                    </p>
                    {examinedPaper.extractedTextPreview && (
                      <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900/60 p-3">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                          Extracted Upload Preview
                        </span>
                        <p className="mt-1 whitespace-pre-wrap text-[11.5px] leading-relaxed text-slate-600 dark:text-slate-300">
                          {examinedPaper.extractedTextPreview}
                        </p>
                      </div>
                    )}
                    <div className="flex flex-wrap items-center gap-2 pt-1 text-[11px]">
                      {examinedPaper.url && (
                        <a
                          href={examinedPaper.url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1 font-medium text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-slate-800"
                        >
                          <ExternalLink className="h-3 w-3" /> Source URL
                        </a>
                      )}
                      {examinedPaper.accessType === 'private_upload' || examinedPaper.assetId ? (
                        <>
                          <button
                            type="button"
                            disabled={pdfPreviewLoading}
                            onClick={() => void handlePreviewPrivatePdf(examinedPaper)}
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/40 px-2.5 py-1 font-semibold text-emerald-700 dark:text-emerald-300 hover:bg-emerald-100 disabled:opacity-60"
                          >
                            {pdfPreviewLoading ? <LoaderCircle className="h-3 w-3 animate-spin" /> : <FileText className="h-3 w-3" />}
                            {pdfPreviewPaperId === examinedPaper.id && pdfPreviewUrl ? 'Reload Private PDF' : 'Preview Private PDF'}
                          </button>
                          <button
                            type="button"
                            disabled={pdfDownloadingId === examinedPaper.id}
                            onClick={() => void handleDownloadPrivatePdf(examinedPaper)}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1 font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-60"
                          >
                            <Download className="h-3 w-3" />
                            {pdfDownloadingId === examinedPaper.id ? 'Downloading...' : 'Download PDF'}
                          </button>
                          {(ingestionByPaper[examinedPaper.id]?.status === 'failed' ||
                            examinedPaper.processingStatus === 'failed' ||
                            examinedPaper.ingestionStatus === 'failed') && (
                            <button
                              type="button"
                              disabled={ingestingPaperId === examinedPaper.id}
                              onClick={() => void handleRetryPrivateIngestion(examinedPaper)}
                              className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1 font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-60"
                            >
                              <RefreshCw className={`h-3 w-3 ${ingestingPaperId === examinedPaper.id ? 'animate-spin' : ''}`} />
                              Retry Indexing
                            </button>
                          )}
                        </>
                      ) : (
                        examinedPaper.pdfUrl && (
                          <a
                            href={examinedPaper.pdfUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1 font-medium text-emerald-600 dark:text-emerald-400 hover:bg-emerald-50 dark:hover:bg-slate-800"
                          >
                            <FileText className="h-3 w-3" /> Open PDF
                          </a>
                        )
                      )}
                    </div>
                    {pdfPreviewError && (
                      <p className="text-xs font-medium text-rose-600 dark:text-rose-400">{pdfPreviewError}</p>
                    )}
                    {pdfPreviewPaperId === examinedPaper.id && pdfPreviewUrl && (
                      <div className="space-y-2 rounded-xl border border-emerald-200 dark:border-emerald-800/60 bg-slate-50 dark:bg-slate-900/60 p-2.5">
                        <div className="flex items-center justify-between text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">
                          <span>Authenticated Private PDF Preview</span>
                          <button
                            type="button"
                            onClick={() => {
                              URL.revokeObjectURL(pdfPreviewUrl);
                              setPdfPreviewUrl(null);
                              setPdfPreviewPaperId(null);
                            }}
                            className="text-slate-500 hover:text-slate-800 dark:hover:text-white"
                          >
                            Close Preview
                          </button>
                        </div>
                        <iframe
                          src={pdfPreviewUrl}
                          title={`Private PDF preview: ${examinedPaper.title}`}
                          className="h-[480px] w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-white"
                        />
                      </div>
                    )}
                  </div>
                )}

                {examineTab === 'notes' && (
                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between">
                      <label className="block text-xs font-semibold text-slate-700 dark:text-slate-200">
                        Researcher notes for &ldquo;{examinedPaper.title}&rdquo;
                      </label>
                      <button
                        type="button"
                        onClick={() => {
                          void savePaperNoteToWorkspace(
                            activeWorkspace.id,
                            examinedPaper.id,
                            paperNotes[examinedPaper.id] || '',
                          ).then(() => {
                            setPaperNoteSaved(examinedPaper.id);
                            window.setTimeout(() => setPaperNoteSaved(null), 1800);
                          });
                        }}
                        className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-blue-700"
                      >
                        <Save className="h-3 w-3" />
                        {paperNoteSaved === examinedPaper.id ? 'Saved' : 'Save to Cloud'}
                      </button>
                    </div>
                    <textarea
                      value={paperNotes[examinedPaper.id] || ''}
                      onChange={e => setPaperNote(examinedPaper.id, e.target.value)}
                      onBlur={() =>
                        void savePaperNoteToWorkspace(
                          activeWorkspace.id,
                          examinedPaper.id,
                          paperNotes[examinedPaper.id] || '',
                        )
                      }
                      rows={4}
                      placeholder="Record methods, metrics, baseline results, limitations, or quotes..."
                      className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 p-3 text-xs text-slate-800 dark:text-slate-100 outline-none focus:border-blue-500"
                    />
                  </div>
                )}

                {examineTab === 'chunks' && (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                        Indexed Passages (ChromaDB)
                      </span>
                      <button
                        type="button"
                        onClick={() => void loadChunksForExaminer(examinedPaper.id)}
                        className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                      >
                        <RefreshCw className={`h-3 w-3 ${chunksLoading ? 'animate-spin' : ''}`} /> Refresh
                      </button>
                    </div>
                    {chunksLoading ? (
                      <p className="py-4 text-center text-xs text-slate-500">Loading indexed passages...</p>
                    ) : chunksError ? (
                      <p className="rounded-lg bg-slate-50 dark:bg-slate-900 p-3 text-xs text-slate-500 dark:text-slate-400">
                        {chunksError}
                      </p>
                    ) : (chunksByPaper[examinedPaper.id] || []).length === 0 ? (
                      <p className="rounded-lg bg-slate-50 dark:bg-slate-900 p-3 text-xs text-slate-500 dark:text-slate-400">
                        No indexed passages returned yet. Click &ldquo;Index&rdquo; on this paper to extract and embed chunks.
                      </p>
                    ) : (
                      <div className="max-h-60 space-y-2 overflow-y-auto pr-1">
                        {(chunksByPaper[examinedPaper.id] || []).map((chunk, idx) => {
                          const isHighlighted = Boolean(highlightedChunkId && chunk.id === highlightedChunkId);
                          return (
                            <div
                              key={chunk.id || idx}
                              className={`rounded-xl border p-2.5 text-xs transition ${
                                isHighlighted
                                  ? 'border-blue-400 bg-blue-50/70 dark:border-blue-500 dark:bg-blue-950/40 ring-1 ring-blue-300 dark:ring-blue-700'
                                  : 'border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-900/60'
                              }`}
                            >
                              <div className="mb-1 flex items-center justify-between gap-2 text-[10px] font-semibold text-slate-400">
                                <div className="flex items-center gap-2">
                                  <span>Chunk #{chunk.chunk_index ?? idx + 1}</span>
                                  {chunk.page != null && <span>· Page {chunk.page}</span>}
                                  {chunk.section && <span>· {chunk.section}</span>}
                                </div>
                                {isHighlighted && (
                                  <span className="rounded bg-blue-600 px-1.5 py-0.5 text-[9.5px] font-bold text-white">
                                    Cited passage
                                  </span>
                                )}
                              </div>
                              <p className="leading-relaxed text-slate-700 dark:text-slate-300">{chunk.text}</p>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}

                {examineTab === 'graph' && (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                        Knowledge Graph Entities (Neo4j)
                      </span>
                      <button
                        type="button"
                        onClick={() => void loadGraphForExaminer(examinedPaper.id)}
                        className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                      >
                        <RefreshCw className={`h-3 w-3 ${graphLoading ? 'animate-spin' : ''}`} /> Refresh
                      </button>
                    </div>
                    {graphLoading ? (
                      <p className="py-4 text-center text-xs text-slate-500">Loading knowledge graph...</p>
                    ) : graphError ? (
                      <p className="rounded-lg bg-slate-50 dark:bg-slate-900 p-3 text-xs text-slate-500 dark:text-slate-400">
                        {graphError}
                      </p>
                    ) : (graphByPaper[examinedPaper.id]?.nodes || []).length === 0 ? (
                      <p className="rounded-lg bg-slate-50 dark:bg-slate-900 p-3 text-xs text-slate-500 dark:text-slate-400">
                        No consistent Knowledge Graph entities available yet for this paper.
                      </p>
                    ) : (
                      <div className="space-y-2">
                        <div className="flex flex-wrap gap-1.5">
                          {(graphByPaper[examinedPaper.id]?.nodes || []).slice(0, 18).map(node => (
                            <span
                              key={node.id}
                              className="inline-flex items-center gap-1 rounded-full border border-emerald-200 dark:border-emerald-800/60 bg-emerald-50/70 dark:bg-emerald-950/40 px-2.5 py-0.5 text-[11px] font-medium text-emerald-800 dark:text-emerald-200"
                            >
                              <span>{node.label}</span>
                              <span className="text-[9px] opacity-70">({node.type})</span>
                            </span>
                          ))}
                        </div>
                        {(graphByPaper[examinedPaper.id]?.edges || []).length > 0 && (
                          <div className="max-h-44 space-y-1.5 overflow-y-auto pt-1 text-[11px] text-slate-600 dark:text-slate-300">
                            {(graphByPaper[examinedPaper.id]?.edges || []).slice(0, 12).map(edge => {
                              const nodeLabelById = new Map(
                                (graphByPaper[examinedPaper.id]?.nodes || []).map(n => [n.id, n.label]),
                              );
                              const subjLabel = nodeLabelById.get(edge.source) || examinedPaper.title;
                              const objLabel = nodeLabelById.get(edge.target) || 'Entity';
                              return (
                                <div key={edge.id} className="rounded-lg border border-slate-200/70 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 px-2.5 py-2 space-y-1">
                                  <div className="flex flex-wrap items-center justify-between gap-1">
                                    <span className="font-semibold text-slate-800 dark:text-slate-200">
                                      {subjLabel} <span className="text-blue-600 dark:text-blue-400">[{edge.relation}]</span> {objLabel}
                                    </span>
                                    <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
                                      {edge.page != null && <span>p.{edge.page}</span>}
                                      {edge.section && <span>· {edge.section}</span>}
                                    </div>
                                  </div>
                                  {edge.evidence && (
                                    <p className="text-slate-500 dark:text-slate-400 leading-relaxed">&ldquo;{edge.evidence}&rdquo;</p>
                                  )}
                                  {edge.chunkId && (
                                    <button
                                      type="button"
                                      onClick={() => openExaminer(examinedPaper, 'chunks', edge.chunkId || null)}
                                      className="text-[10px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                                    >
                                      Inspect supporting chunk
                                    </button>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            </section>
          )}

          {/* PAPERS ORGANIZATION CONTAINER (CARDS / BOARD / MATRIX) */}
          <section className="rg-glass-elevated rounded-2xl overflow-hidden">
            <div className="flex flex-col gap-3 border-b border-slate-100 dark:border-slate-800 p-4 lg:flex-row lg:items-center lg:justify-between">
              <div className="flex flex-wrap items-center gap-1">
                {([
                  { id: 'all', label: `All (${folderFilteredPapers.length})` },
                  { id: 'to_read', label: 'To Read' },
                  { id: 'reading', label: 'Reading' },
                  { id: 'completed', label: 'Completed' },
                  { id: 'indexed', label: 'Vector Ready' },
                ] as Array<{ id: StatusFilter; label: string }>).map(tab => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setStatusFilter(tab.id)}
                    className={`rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition ${
                      statusFilter === tab.id
                        ? 'bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300'
                        : 'text-slate-500 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-slate-800 hover:text-slate-800 dark:hover:text-slate-200'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <div className="relative flex-1 sm:w-56 sm:flex-none">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={paperFilter}
                    onChange={e => setPaperFilter(e.target.value)}
                    placeholder="Filter title, author, folder..."
                    className="h-8 w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 pl-8 pr-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                  />
                </div>

                <div className="inline-flex rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 p-0.5">
                  {([
                    { id: 'cards', label: 'Cards', icon: LayoutGrid },
                    { id: 'board', label: 'Stage Board', icon: Columns3 },
                    { id: 'table', label: 'Matrix', icon: Table2 },
                  ] as Array<{ id: PaperViewMode; label: string; icon: typeof LayoutGrid }>).map(mode => {
                    const Icon = mode.icon;
                    return (
                      <button
                        key={mode.id}
                        type="button"
                        onClick={() => handleChangeViewMode(mode.id)}
                        title={mode.label}
                        className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-semibold transition ${
                          localViewMode === mode.id
                            ? 'bg-white dark:bg-slate-800 text-blue-600 dark:text-blue-400 shadow-2xs'
                            : 'text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200'
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5" />
                        <span className="hidden sm:inline">{mode.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>

            {selectedIds.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-blue-100 dark:border-blue-900/60 bg-blue-50/70 dark:bg-blue-950/40 px-4 py-2 text-xs">
                <span className="font-semibold text-blue-900 dark:text-blue-200">
                  {selectedIds.length} {selectedIds.length === 1 ? 'paper' : 'papers'} selected
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setRightTab('chat');
                      setChatScopeMode('selected');
                      void handleSendChat(
                        `Analyze the ${selectedIds.length} selected paper(s) in "${activeWorkspace.name}" and compare their key findings.`,
                        selectedIds,
                      );
                    }}
                    className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-blue-700"
                  >
                    <MessageSquare className="h-3 w-3" /> Ask Chatbot
                  </button>
                  {selectedIds.length >= 2 && (
                    <button
                      type="button"
                      onClick={handleComparePapersFromWorkspace}
                      className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-amber-700"
                    >
                      <GitCompare className="h-3 w-3" /> Compare Selected
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setSelectedIds([])}
                    className="rounded-lg px-2 py-1 text-[11px] font-medium text-slate-600 dark:text-slate-300 hover:bg-white/60 dark:hover:bg-slate-800"
                  >
                    Clear
                  </button>
                </div>
              </div>
            )}

            {filteredWorkspacePapers.length === 0 ? (
              <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
                <span className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400">
                  <FilePlus2 className="h-6 w-6" />
                </span>
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                  {activeWorkspacePapers.length === 0
                    ? 'This workspace has no papers yet'
                    : 'No papers match this folder or filter'}
                </h3>
                <p className="mt-1 max-w-md text-xs text-slate-500 dark:text-slate-400">
                  Upload local PDFs/BibTeX, import via DOI or arXiv ID, search OpenAlex, or move papers into folders.
                </p>
                <div className="mt-4 flex flex-wrap justify-center gap-2">
                  <button
                    type="button"
                    onClick={() => { setAddTab('upload'); setIsAddModalOpen(true); }}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-blue-700"
                  >
                    <Upload className="h-3.5 w-3.5" /> Upload PDF
                  </button>
                  <button
                    type="button"
                    onClick={() => { setAddTab('search'); setIsAddModalOpen(true); }}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3.5 py-2 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:border-blue-300"
                  >
                    <Search className="h-3.5 w-3.5" /> Add from Search
                  </button>
                </div>
              </div>
            ) : localViewMode === 'board' ? (
              <div className="grid gap-3 p-4 md:grid-cols-3 bg-transparent">
                {([
                  { status: 'to_read', title: 'To Read', accent: 'border-slate-300 dark:border-slate-700' },
                  { status: 'reading', title: 'Reading', accent: 'border-blue-400 dark:border-blue-700' },
                  { status: 'completed', title: 'Completed', accent: 'border-emerald-400 dark:border-emerald-700' },
                ] as Array<{ status: ReadingStatus; title: string; accent: string }>).map(col => {
                  const colPapers = filteredWorkspacePapers.filter(
                    p => (paperReadingStatus[p.id] || 'to_read') === col.status,
                  );
                  return (
                    <div key={col.status} className={`rg-glass rounded-xl border-t-2 ${col.accent} p-3 space-y-2.5`}>
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-slate-800 dark:text-slate-100">{col.title}</span>
                        <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-bold text-slate-600 dark:text-slate-300">
                          {colPapers.length}
                        </span>
                      </div>
                      <div className="space-y-2">
                        {colPapers.map(paper => {
                          const assignedFolderName = folderNameById.get(paperFolderMap[paper.id] || '');
                          return (
                            <div key={paper.id} className="rounded-xl border border-slate-200/80 dark:border-slate-700/80 bg-slate-50/50 dark:bg-slate-900/50 p-2.5 space-y-2">
                              <button
                                type="button"
                                onClick={() => openExaminer(paper, 'overview')}
                                className="text-left text-xs font-bold leading-snug text-slate-900 dark:text-white hover:text-blue-600 dark:hover:text-blue-400 line-clamp-2"
                              >
                                {paper.title}
                              </button>
                              <div className="flex flex-wrap items-center gap-1 text-[10px] text-slate-500 dark:text-slate-400">
                                {assignedFolderName && (
                                  <span className="rounded bg-amber-50 dark:bg-amber-950/50 px-1.5 py-0.5 font-medium text-amber-700 dark:text-amber-300">
                                    {assignedFolderName}
                                  </span>
                                )}
                                {paper.year ? <span>{paper.year}</span> : null}
                              </div>
                              <div className="flex flex-wrap items-center justify-between gap-1 pt-1 border-t border-slate-200/60 dark:border-slate-800">
                                <button
                                  type="button"
                                  onClick={() => openExaminer(paper, 'overview')}
                                  className="text-[10.5px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                                >
                                  Examine
                                </button>
                                <select
                                  aria-label={`Move stage for ${paper.title}`}
                                  value={col.status}
                                  onChange={e => setPaperReadingStatus(paper.id, e.target.value as ReadingStatus)}
                                  className="h-6 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-1.5 text-[10px] font-medium text-slate-700 dark:text-slate-200"
                                >
                                  <option value="to_read">To Read</option>
                                  <option value="reading">Reading</option>
                                  <option value="completed">Completed</option>
                                </select>
                              </div>
                            </div>
                          );
                        })}
                        {colPapers.length === 0 && (
                          <p className="py-4 text-center text-[11px] text-slate-400">No papers</p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : localViewMode === 'table' ? (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-100 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-900/50 text-[10.5px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                      <th className="py-2.5 pl-4 pr-2 w-8" />
                      <th className="py-2.5 px-3">
                        <button type="button" onClick={() => toggleMatrixSort('title')} className="inline-flex items-center gap-1 hover:text-slate-800 dark:hover:text-white">
                          Paper <ArrowUpDown className="h-3 w-3" />
                        </button>
                      </th>
                      <th className="py-2.5 px-3">
                        <button type="button" onClick={() => toggleMatrixSort('year')} className="inline-flex items-center gap-1 hover:text-slate-800 dark:hover:text-white">
                          Year <ArrowUpDown className="h-3 w-3" />
                        </button>
                      </th>
                      <th className="py-2.5 px-3">
                        <button type="button" onClick={() => toggleMatrixSort('folder')} className="inline-flex items-center gap-1 hover:text-slate-800 dark:hover:text-white">
                          Folder <ArrowUpDown className="h-3 w-3" />
                        </button>
                      </th>
                      <th className="py-2.5 px-3">
                        <button type="button" onClick={() => toggleMatrixSort('stage')} className="inline-flex items-center gap-1 hover:text-slate-800 dark:hover:text-white">
                          Stage <ArrowUpDown className="h-3 w-3" />
                        </button>
                      </th>
                      <th className="py-2.5 px-3">
                        <button type="button" onClick={() => toggleMatrixSort('index')} className="inline-flex items-center gap-1 hover:text-slate-800 dark:hover:text-white">
                          Index <ArrowUpDown className="h-3 w-3" />
                        </button>
                      </th>
                      <th className="py-2.5 pr-4 pl-2 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {filteredWorkspacePapers.map(paper => {
                      const live = ingestionByPaper[paper.id];
                      const isVectorReady = Boolean(paper.vectorReady || live?.vector_ready || live?.status === 'ready');
                      return (
                        <tr key={paper.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="py-2.5 pl-4 pr-2">
                            <input
                              type="checkbox"
                              checked={selectedIds.includes(paper.id)}
                              onChange={() => toggleSelectPaper(paper.id)}
                              aria-label={`Select ${paper.title}`}
                              className="h-3.5 w-3.5 rounded border-slate-300 text-blue-600"
                            />
                          </td>
                          <td className="py-2.5 px-3 max-w-[260px]">
                            <button
                              type="button"
                              onClick={() => openExaminer(paper, 'overview')}
                              className="text-left font-bold text-slate-900 dark:text-white hover:text-blue-600 dark:hover:text-blue-400 line-clamp-1"
                            >
                              {paper.title}
                            </button>
                            <span className="block truncate text-[10.5px] text-slate-500 dark:text-slate-400">
                              {paper.authors.slice(0, 2).join(', ')}{paper.venue ? ` · ${paper.venue}` : ''}
                            </span>
                          </td>
                          <td className="py-2.5 px-3 text-slate-600 dark:text-slate-300">{paper.year || '—'}</td>
                          <td className="py-2.5 px-3">
                            <select
                              aria-label={`Folder for ${paper.title}`}
                              value={paperFolderMap[paper.id] || ''}
                              onChange={e => void assignPaperFolder(activeWorkspace.id, paper.id, e.target.value || null)}
                              className="h-7 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-1.5 text-[11px] text-slate-700 dark:text-slate-200"
                            >
                              <option value="">Unfiled</option>
                              {folderItems.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}
                            </select>
                          </td>
                          <td className="py-2.5 px-3">
                            <select
                              aria-label={`Reading stage for ${paper.title}`}
                              value={paperReadingStatus[paper.id] || 'to_read'}
                              onChange={e => setPaperReadingStatus(paper.id, e.target.value as ReadingStatus)}
                              className="h-7 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-1.5 text-[11px] text-slate-700 dark:text-slate-200"
                            >
                              <option value="to_read">To Read</option>
                              <option value="reading">Reading</option>
                              <option value="completed">Completed</option>
                            </select>
                          </td>
                          <td className="py-2.5 px-3">
                            <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                              isVectorReady
                                ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300'
                                : 'bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400'
                            }`}>
                              {isVectorReady ? 'Ready' : paper.localUpload ? 'Local' : 'Unindexed'}
                            </span>
                          </td>
                          <td className="py-2.5 pr-4 pl-2 text-right whitespace-nowrap">
                            <button
                              type="button"
                              onClick={() => openExaminer(paper, 'overview')}
                              className="mr-2 font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                            >
                              Examine
                            </button>
                            <button
                              type="button"
                              onClick={() => void removePaperFromWorkspaceState(paper.id)}
                              className="text-slate-400 hover:text-rose-600"
                              title="Remove from workspace"
                            >
                              <Trash2 className="inline h-3.5 w-3.5" />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {filteredWorkspacePapers.map(paper => {
                  const liveStatus = ingestionByPaper[paper.id];
                  const isVectorReady = Boolean(paper.vectorReady || liveStatus?.vector_ready || liveStatus?.status === 'ready');
                  const isGraphReady = Boolean(paper.graphReady || liveStatus?.graph_ready);
                  const isProcessing = Boolean(
                    liveStatus && ['metadata_available', 'downloading', 'extracting', 'indexing'].includes(liveStatus.status),
                  );
                  const isSelected = selectedIds.includes(paper.id);
                  const isExamined = isExaminerOpen && examinedPaper?.id === paper.id;
                  const readingState = paperReadingStatus[paper.id] || 'to_read';
                  const assignedFolderId = paperFolderMap[paper.id] || '';
                  const assignedFolderName = folderNameById.get(assignedFolderId) || '';
                  const hasNote = Boolean(paperNotes[paper.id]?.trim());

                  return (
                    <article
                      key={paper.id}
                      className={`p-4 transition ${
                        isExamined
                          ? 'bg-blue-50/40 dark:bg-blue-950/20'
                          : 'hover:bg-slate-50/70 dark:hover:bg-slate-800/40'
                      }`}
                    >
                      <div className="flex items-start gap-3">
                        <input
                          type="checkbox"
                          checked={isSelected}
                          onChange={() => toggleSelectPaper(paper.id)}
                          aria-label={`Select ${paper.title}`}
                          className="mt-1 h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => openExaminer(paper, 'overview')}
                              className="text-left text-[13.5px] font-bold leading-snug text-slate-900 dark:text-white hover:text-blue-700 dark:hover:text-blue-400"
                            >
                              {paper.title}
                            </button>
                            <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                              <select
                                aria-label={`Folder for ${paper.title}`}
                                value={assignedFolderId}
                                onChange={e => void assignPaperFolder(activeWorkspace.id, paper.id, e.target.value || null)}
                                className="h-7 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 text-[11px] font-medium text-slate-700 dark:text-slate-300 outline-none"
                              >
                                <option value="">Unfiled</option>
                                {folderItems.map(folder => (
                                  <option key={folder.id} value={folder.id}>{folder.name}</option>
                                ))}
                              </select>
                              <select
                                aria-label={`Reading status for ${paper.title}`}
                                value={readingState}
                                onChange={e => setPaperReadingStatus(paper.id, e.target.value as ReadingStatus)}
                                className="h-7 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 text-[11px] font-medium text-slate-700 dark:text-slate-300 outline-none"
                              >
                                <option value="to_read">To Read</option>
                                <option value="reading">Reading</option>
                                <option value="completed">Completed</option>
                              </select>
                            </div>
                          </div>

                          <p className="mt-1 text-[11.5px] text-slate-500 dark:text-slate-400">
                            {paper.authors.length ? paper.authors.slice(0, 3).join(', ') + (paper.authors.length > 3 ? ' et al.' : '') : 'Authors unavailable'}
                            {paper.year ? ` · ${paper.year}` : ''}
                            {paper.venue ? ` · ${paper.venue}` : ''}
                          </p>

                          <div className="mt-2 flex flex-wrap items-center gap-1.5">
                            {assignedFolderName && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 dark:bg-amber-950/50 px-2 py-0.5 text-[10px] font-semibold text-amber-700 dark:text-amber-300">
                                <Folder className="h-3 w-3" /> {assignedFolderName}
                              </span>
                            )}
                            {isVectorReady && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 dark:bg-emerald-950/60 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
                                <CheckCircle2 className="h-3 w-3" /> Vector Ready
                              </span>
                            )}
                            {isGraphReady && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-teal-50 dark:bg-teal-950/60 px-2 py-0.5 text-[10px] font-semibold text-teal-700 dark:text-teal-300">
                                <Network className="h-3 w-3" /> Graph Ready
                              </span>
                            )}
                            {isProcessing && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 dark:bg-blue-950/60 px-2 py-0.5 text-[10px] font-semibold text-blue-700 dark:text-blue-300">
                                <LoaderCircle className="h-3 w-3 animate-spin" /> {liveStatus?.status}
                              </span>
                            )}
                            {(paper.accessType === 'private_upload' || paper.localUpload) && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-violet-50 dark:bg-violet-950/60 px-2 py-0.5 text-[10px] font-semibold text-violet-700 dark:text-violet-300">
                                <FileUp className="h-3 w-3" /> Private Upload{paper.localFileName ? `: ${paper.localFileName}` : ''}
                              </span>
                            )}
                            {(liveStatus?.status === 'failed' || paper.processingStatus === 'failed' || paper.ingestionStatus === 'failed') && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 dark:bg-rose-950/60 px-2 py-0.5 text-[10px] font-semibold text-rose-700 dark:text-rose-300">
                                <AlertTriangle className="h-3 w-3" /> Indexing Failed
                              </span>
                            )}
                            {hasNote && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 dark:bg-indigo-950/50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700 dark:text-indigo-300">
                                <NotebookPen className="h-3 w-3" /> Has Notes
                              </span>
                            )}
                            {paper.doi && (
                              <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-500 dark:text-slate-400">
                                DOI: {paper.doi}
                              </span>
                            )}
                          </div>

                          <div className="mt-3 flex flex-wrap items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => openExaminer(paper, 'overview')}
                              className={`inline-flex h-7 items-center gap-1 rounded-lg px-2.5 text-[11px] font-semibold transition ${
                                isExamined
                                  ? 'bg-blue-600 text-white'
                                  : 'border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-slate-700 dark:text-slate-200 hover:border-blue-300'
                              }`}
                            >
                              <Layers className="h-3 w-3" />
                              Examine
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setRightTab('chat');
                                setChatScopeMode('selected');
                                setSelectedIds([paper.id]);
                                void handleSendChat(`Summarize the core contributions, methods, and key findings of "${paper.title}".`, [paper.id]);
                              }}
                              className="inline-flex h-7 items-center gap-1 rounded-lg border border-violet-200 dark:border-violet-800/60 bg-violet-50 dark:bg-violet-950/40 px-2.5 text-[11px] font-semibold text-violet-700 dark:text-violet-300 hover:bg-violet-100 dark:hover:bg-violet-900/50"
                            >
                              <MessageSquare className="h-3 w-3" />
                              Ask AI
                            </button>
                            {!isVectorReady && (paper.accessType === 'private_upload' || Boolean(paper.doi) || !paper.localUpload) && (
                              <button
                                type="button"
                                disabled={ingestingPaperId === paper.id || isProcessing}
                                onClick={() =>
                                  void (paper.accessType === 'private_upload'
                                    ? handleRetryPrivateIngestion(paper)
                                    : handleStartIngestionForPaper(paper))
                                }
                                className="inline-flex h-7 items-center gap-1 rounded-lg border border-blue-200 dark:border-blue-800/60 bg-blue-50 dark:bg-blue-950/40 px-2.5 text-[11px] font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-100 disabled:opacity-60"
                              >
                                <Database className="h-3 w-3" />
                                {ingestingPaperId === paper.id
                                  ? 'Starting...'
                                  : isProcessing
                                    ? 'Processing...'
                                    : liveStatus?.status === 'failed' || paper.processingStatus === 'failed' || paper.ingestionStatus === 'failed'
                                      ? 'Retry Indexing'
                                      : 'Index'}
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => { setSelectedPaperId(paper.id); setActivePage('details'); }}
                              className="inline-flex h-7 items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 text-[11px] font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800"
                            >
                              Full Details <ArrowUpRight className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => void removePaperFromWorkspaceState(paper.id)}
                              title="Remove paper from this workspace"
                              aria-label={`Remove ${paper.title} from workspace`}
                              className="ml-auto inline-flex h-7 items-center gap-1 rounded-lg px-2 text-[11px] text-slate-400 hover:bg-rose-50 dark:hover:bg-rose-950/40 hover:text-rose-600 dark:hover:text-rose-400"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </div>

        {/* ════════════════════════════════════════════════════════════════ */}
        {/* 3. RIGHT COLUMN: PERSISTENT CHATBOT, MILESTONES & NOTES          */}
        {/* ════════════════════════════════════════════════════════════════ */}
        <aside className="rg-glass-elevated flex flex-col rounded-2xl overflow-hidden xl:sticky xl:top-[84px] xl:h-[calc(100vh-116px)] min-h-[560px]">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 px-3 py-2.5 shrink-0">
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => setRightTab('chat')}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] font-bold transition ${
                  rightTab === 'chat'
                    ? 'bg-blue-600 text-white shadow-xs'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                }`}
              >
                <Bot className="h-3.5 w-3.5" />
                Chat
              </button>
              <button
                type="button"
                onClick={() => setRightTab('tasks')}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] font-bold transition ${
                  rightTab === 'tasks'
                    ? 'bg-blue-600 text-white shadow-xs'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                }`}
              >
                <ListChecks className="h-3.5 w-3.5" />
                Milestones ({completedTasks.length}/{projectTasks.length})
              </button>
              <button
                type="button"
                onClick={() => setRightTab('notes')}
                className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] font-bold transition ${
                  rightTab === 'notes'
                    ? 'bg-blue-600 text-white shadow-xs'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                }`}
              >
                <NotebookPen className="h-3.5 w-3.5" />
                Notes
              </button>
            </div>
            {rightTab === 'chat' && (
              <button
                type="button"
                onClick={() => setActivePage('chat')}
                className="inline-flex items-center gap-0.5 text-[10.5px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
              >
                Full <ArrowUpRight className="h-3 w-3" />
              </button>
            )}
          </div>

          {rightTab === 'tasks' ? (
            <div className="flex flex-1 flex-col overflow-hidden p-4 space-y-3">
              <div>
                <div className="flex items-center justify-between text-xs font-bold text-slate-900 dark:text-white">
                  <span>Workspace Milestones</span>
                  <span className="text-[11px] text-blue-600 dark:text-blue-400">
                    {projectTasks.length > 0 ? `${Math.round((completedTasks.length / projectTasks.length) * 100)}% done` : '0%'}
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                  <div
                    className="h-full rounded-full bg-blue-600 transition-all"
                    style={{
                      width: `${projectTasks.length > 0 ? Math.round((completedTasks.length / projectTasks.length) * 100) : 0}%`,
                    }}
                  />
                </div>
              </div>

              <form onSubmit={e => void handleCreateMilestone(e)} className="space-y-1.5 rounded-xl border border-slate-200 dark:border-slate-700/80 bg-slate-50/70 dark:bg-slate-900/40 p-2.5">
                <input
                  type="text"
                  required
                  value={newTaskLabel}
                  onChange={e => setNewTaskLabel(e.target.value)}
                  placeholder="Milestone title *"
                  className="h-8 w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                />
                <div className="grid grid-cols-[1fr_auto] gap-1.5">
                  <input
                    type="text"
                    value={newTaskDesc}
                    onChange={e => setNewTaskDesc(e.target.value)}
                    placeholder="Description (optional)"
                    className="h-7 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 text-[11px] text-slate-800 dark:text-white outline-none focus:border-blue-500"
                  />
                  <input
                    type="date"
                    aria-label="Target date"
                    value={newTaskDate}
                    onChange={e => setNewTaskDate(e.target.value)}
                    className="h-7 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-1.5 text-[11px] text-slate-700 dark:text-slate-200 outline-none"
                  />
                </div>
                <button
                  type="submit"
                  disabled={milestoneBusy || !newTaskLabel.trim()}
                  className="w-full h-7 rounded-lg bg-blue-600 text-[11px] font-bold text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  {milestoneBusy ? 'Saving...' : '+ Add Milestone'}
                </button>
              </form>

              <div className="flex-1 space-y-3 overflow-y-auto pr-1 scrollbar-thin">
                {projectTasks.length === 0 ? (
                  <p className="py-6 text-center text-xs text-slate-400">No milestones yet. Create one above to track research progress.</p>
                ) : (
                  <>
                    {upcomingTasks.length > 0 && (
                      <div className="space-y-1.5">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Upcoming ({upcomingTasks.length})</span>
                        {upcomingTasks.map(task => (
                          <div key={task.id} className="group rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/50 p-2.5 text-xs space-y-1.5">
                            {editingMilestoneId === task.id ? (
                              <div className="space-y-1.5">
                                <input
                                  type="text"
                                  value={editMilestoneTitle}
                                  onChange={e => setEditMilestoneTitle(e.target.value)}
                                  className="h-7 w-full rounded border border-blue-400 bg-white dark:bg-slate-900 px-2 text-xs text-slate-900 dark:text-white"
                                />
                                <input
                                  type="text"
                                  value={editMilestoneDesc}
                                  onChange={e => setEditMilestoneDesc(e.target.value)}
                                  placeholder="Description"
                                  className="h-7 w-full rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 text-[11px]"
                                />
                                <div className="flex items-center justify-between gap-1.5">
                                  <input
                                    type="date"
                                    value={editMilestoneDate}
                                    onChange={e => setEditMilestoneDate(e.target.value)}
                                    className="h-7 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-1.5 text-[11px]"
                                  />
                                  <div className="flex gap-1">
                                    <button type="button" onClick={() => setEditingMilestoneId(null)} className="px-2 py-1 text-[11px] text-slate-500">Cancel</button>
                                    <button type="button" onClick={() => void handleSaveMilestoneEdit(task.id)} className="rounded bg-blue-600 px-2 py-1 text-[11px] font-bold text-white">Save</button>
                                  </div>
                                </div>
                              </div>
                            ) : (
                              <div className="flex items-start gap-2">
                                <input
                                  type="checkbox"
                                  checked={task.done}
                                  onChange={() => void toggleProjectTask(activeWorkspace.id, task.id)}
                                  className="mt-0.5 h-3.5 w-3.5 rounded border-slate-300 text-blue-600"
                                />
                                <div className="flex-1 min-w-0">
                                  <p className="font-semibold text-slate-800 dark:text-slate-100 leading-snug">{task.label}</p>
                                  {task.description && <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">{task.description}</p>}
                                  {task.targetDate && (
                                    <span className="mt-1 inline-flex items-center gap-1 rounded bg-blue-50 dark:bg-blue-950/60 px-1.5 py-0.5 text-[10px] font-medium text-blue-700 dark:text-blue-300">
                                      <Calendar className="h-2.5 w-2.5" /> {task.targetDate}
                                    </span>
                                  )}
                                </div>
                                <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100">
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setEditingMilestoneId(task.id);
                                      setEditMilestoneTitle(task.label);
                                      setEditMilestoneDesc(task.description || '');
                                      setEditMilestoneDate(task.targetDate || '');
                                    }}
                                    aria-label="Edit milestone"
                                    className="p-0.5 text-slate-400 hover:text-blue-600"
                                  >
                                    <Edit3 className="h-3.5 w-3.5" />
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => void removeProjectTask(activeWorkspace.id, task.id)}
                                    aria-label="Delete milestone"
                                    className="p-0.5 text-slate-400 hover:text-rose-500"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    {completedTasks.length > 0 && (
                      <div className="space-y-1.5 pt-1">
                        <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Completed ({completedTasks.length})</span>
                        {completedTasks.map(task => (
                          <div key={task.id} className="group flex items-start gap-2 rounded-xl border border-slate-200/70 dark:border-slate-800 bg-slate-50/40 dark:bg-slate-900/30 px-2.5 py-2 text-xs">
                            <input
                              type="checkbox"
                              checked={task.done}
                              onChange={() => void toggleProjectTask(activeWorkspace.id, task.id)}
                              className="mt-0.5 h-3.5 w-3.5 rounded border-slate-300 text-emerald-600"
                            />
                            <div className="flex-1 min-w-0">
                              <span className="line-through text-slate-400 block leading-snug">{task.label}</span>
                            </div>
                            <button
                              type="button"
                              onClick={() => void removeProjectTask(activeWorkspace.id, task.id)}
                              aria-label="Delete completed milestone"
                              className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-rose-500"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          ) : rightTab === 'notes' ? (
            <div className="flex flex-1 flex-col gap-3 p-4 overflow-y-auto">
              <div className="flex flex-1 flex-col">
                <div className="mb-1.5 flex items-center justify-between">
                  <label className="text-xs font-bold text-slate-800 dark:text-slate-100">
                    {activeWorkspace.name} — Workspace Notes
                  </label>
                  <button
                    type="button"
                    disabled={notesSaving}
                    onClick={() => void handleSaveWorkspaceNotes()}
                    className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {notesSaving ? <LoaderCircle className="h-3 w-3 animate-spin" /> : <Save className="h-3 w-3" />}
                    {notesSaving ? 'Saving...' : 'Save Notes'}
                  </button>
                </div>
                {notesSavedAt && (
                  <span className="mb-1 text-[10px] font-medium text-emerald-600 dark:text-emerald-400">
                    Synced to cloud at {notesSavedAt}
                  </span>
                )}
                <textarea
                  value={activeNotesValue}
                  onChange={e => setNotesDraftByWs(prev => ({ ...prev, [activeWorkspaceId]: e.target.value }))}
                  onBlur={() => void handleSaveWorkspaceNotes()}
                  rows={9}
                  placeholder="Write workspace-specific hypotheses, comparisons, and findings..."
                  className="flex-1 w-full resize-none rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 p-3 text-xs leading-relaxed text-slate-800 dark:text-slate-100 outline-none focus:border-blue-500"
                />
              </div>
              {scratchpad && scratchpad.trim() && (
                <div className="rounded-xl border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40 p-2.5">
                  <div className="flex items-center justify-between text-[10.5px] font-semibold text-slate-500">
                    <span>Legacy / Shared Scratchpad Reference</span>
                    <button
                      type="button"
                      onClick={() =>
                        setNotesDraftByWs(prev => ({
                          ...prev,
                          [activeWorkspaceId]: `${activeNotesValue ? `${activeNotesValue}\n\n` : ''}${scratchpad}`,
                        }))
                      }
                      className="text-blue-600 dark:text-blue-400 hover:underline"
                    >
                      Append to Workspace Notes
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <>
              {/* Persistent Chat Session Selector Bar */}
              <div className="border-b border-slate-100 dark:border-slate-800 px-3 py-2 space-y-2 shrink-0 bg-slate-50/50 dark:bg-slate-900/30">
                <div className="flex items-center gap-1.5">
                  {editingSessionId && editingSessionId === activeSessionId ? (
                    <form
                      onSubmit={e => {
                        e.preventDefault();
                        if (editingSessionTitle.trim()) {
                          void updateChatSessionInWorkspace(activeWorkspaceId, activeSessionId, { title: editingSessionTitle.trim() });
                        }
                        setEditingSessionId(null);
                      }}
                      className="flex flex-1 items-center gap-1"
                    >
                      <input
                        type="text"
                        value={editingSessionTitle}
                        onChange={e => setEditingSessionTitle(e.target.value)}
                        autoFocus
                        className="h-7 flex-1 rounded border border-blue-400 bg-white dark:bg-slate-900 px-2 text-[11px]"
                      />
                      <button type="submit" className="text-emerald-600"><Check className="h-3.5 w-3.5" /></button>
                      <button type="button" onClick={() => setEditingSessionId(null)} className="text-slate-400"><X className="h-3.5 w-3.5" /></button>
                    </form>
                  ) : (
                    <>
                      <select
                        aria-label="Workspace chat session"
                        value={activeSessionId}
                        onChange={e => setActiveChatSessionByWorkspace(prev => ({ ...prev, [activeWorkspaceId]: e.target.value }))}
                        className="h-7 flex-1 min-w-0 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 text-[11px] font-semibold text-slate-800 dark:text-slate-100 outline-none"
                      >
                        {workspaceSessions.length === 0 ? (
                          <option value="">New Chat Session</option>
                        ) : (
                          workspaceSessions.map(s => (
                            <option key={s.id} value={s.id}>
                              {s.pinned ? '★ ' : ''}{s.title}
                            </option>
                          ))
                        )}
                      </select>
                      {activeSessionId && (
                        <>
                          <button
                            type="button"
                            onClick={() => {
                              const curr = workspaceSessions.find(s => s.id === activeSessionId);
                              if (curr) {
                                setEditingSessionId(curr.id);
                                setEditingSessionTitle(curr.title);
                              }
                            }}
                            title="Rename session"
                            className="h-7 w-7 inline-flex items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 text-slate-400 hover:text-blue-600"
                          >
                            <Edit3 className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void deleteChatSessionInWorkspace(activeWorkspaceId, activeSessionId)}
                            title="Delete session"
                            className="h-7 w-7 inline-flex items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 text-slate-400 hover:text-rose-500"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </>
                      )}
                      <button
                        type="button"
                        onClick={() => void handleNewChatSession()}
                        title="Start new persistent chat session"
                        className="inline-flex h-7 items-center gap-1 rounded-lg bg-blue-600 px-2 text-[10.5px] font-bold text-white hover:bg-blue-700"
                      >
                        <Plus className="h-3 w-3" /> New
                      </button>
                    </>
                  )}
                </div>

                {/* Scope Selector */}
                <div className="flex flex-wrap items-center gap-1 text-[10.5px]">
                  <button
                    type="button"
                    onClick={() => setChatScopeMode('workspace')}
                    className={`rounded-md px-2 py-0.5 font-semibold ${
                      chatScopeMode === 'workspace'
                        ? 'bg-blue-100 dark:bg-blue-900/60 text-blue-800 dark:text-blue-200'
                        : 'text-slate-500 dark:text-slate-400 hover:text-slate-800'
                    }`}
                  >
                    Workspace ({activeWorkspacePapers.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setChatScopeMode('folder')}
                    className={`rounded-md px-2 py-0.5 font-semibold ${
                      chatScopeMode === 'folder'
                        ? 'bg-amber-100 dark:bg-amber-900/60 text-amber-800 dark:text-amber-200'
                        : 'text-slate-500 dark:text-slate-400 hover:text-slate-800'
                    }`}
                  >
                    Folder ({folderFilteredPapers.length})
                  </button>
                  <button
                    type="button"
                    disabled={selectedIds.length === 0}
                    onClick={() => setChatScopeMode('selected')}
                    className={`rounded-md px-2 py-0.5 font-semibold disabled:opacity-45 ${
                      chatScopeMode === 'selected'
                        ? 'bg-violet-100 dark:bg-violet-900/60 text-violet-800 dark:text-violet-200'
                        : 'text-slate-500 dark:text-slate-400 hover:text-slate-800'
                    }`}
                  >
                    Selected ({selectedIds.length})
                  </button>
                </div>
              </div>

              {chatHistoryError && (
                <div className="mx-3 mt-2 rounded-lg border border-rose-200 dark:border-rose-800/60 bg-rose-50 dark:bg-rose-950/40 px-2.5 py-1.5 text-[11px] text-rose-700 dark:text-rose-300">
                  {chatHistoryError}
                </div>
              )}

              {/* Chat Message List */}
              <div className="flex-1 space-y-3 overflow-y-auto p-3.5 scrollbar-thin">
                {chatHistoryLoading ? (
                  <div className="flex items-center justify-center gap-2 py-8 text-xs text-slate-400">
                    <LoaderCircle className="h-4 w-4 animate-spin text-blue-600" /> Loading chat history...
                  </div>
                ) : activeChatMessages.length === 0 ? (
                  <div className="space-y-3.5 py-3">
                    <div className="text-center">
                      <span className="mx-auto mb-2 flex h-9 w-9 items-center justify-center rounded-xl bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400">
                        <Sparkles className="h-4 w-4" />
                      </span>
                      <h3 className="text-xs font-bold text-slate-900 dark:text-white">
                        Ask {activeWorkspace.name}
                      </h3>
                      <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                        Persistent cloud chat scoped to this workspace with [S#] citations and Knowledge Graph evidence.
                      </p>
                    </div>
                    <div className="space-y-1.5">
                      {quickProjectPrompts.map(item => (
                        <button
                          key={item}
                          type="button"
                          onClick={() => void handleSendChat(item)}
                          className="w-full rounded-xl border border-slate-200 dark:border-slate-700/80 bg-slate-50/70 dark:bg-slate-800/40 px-3 py-2 text-left text-[11px] font-medium text-slate-700 dark:text-slate-200 transition hover:border-blue-300 hover:bg-blue-50/50 dark:hover:bg-slate-800"
                        >
                          {item}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  activeChatMessages.map(msg => {
                    const isUser = msg.sender === 'user';
                    const isExpanded = expandedCitationsMsgId === msg.id;
                    return (
                      <div key={msg.id} className={`flex flex-col ${isUser ? 'items-end' : 'items-start'}`}>
                        <div
                          className={`max-w-[94%] rounded-2xl px-3 py-2.5 text-xs leading-relaxed ${
                            isUser
                              ? 'bg-blue-600 text-white'
                              : 'border border-slate-200 dark:border-slate-700/80 bg-slate-50 dark:bg-slate-900/70 text-slate-800 dark:text-slate-100'
                          }`}
                        >
                          {!isUser && (
                            <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
                              <span
                                className={`rounded-full border px-1.5 py-0.5 text-[9.5px] font-bold tracking-wide ${
                                  msg.answerType === 'retrieval_only'
                                    ? 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-800/60 dark:bg-amber-950/40 dark:text-amber-300'
                                    : msg.answerType === 'insufficient_context'
                                      ? 'border-slate-200 bg-slate-100 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
                                      : msg.answerType === 'error'
                                        ? 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-800/60 dark:bg-rose-950/40 dark:text-rose-300'
                                        : 'border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-800/60 dark:bg-blue-950/40 dark:text-blue-300'
                                }`}
                              >
                                {msg.answerType === 'retrieval_only'
                                  ? 'Retrieval Only'
                                  : msg.answerType === 'insufficient_context'
                                    ? 'Insufficient Evidence'
                                    : msg.answerType === 'error'
                                      ? 'Service Error'
                                      : 'Grounded Answer'}
                              </span>
                              {msg.graphPartial && (
                                <span className="rounded-full border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[9.5px] font-semibold text-amber-700 dark:border-amber-800/60 dark:bg-amber-950/40 dark:text-amber-300">
                                  Partial Graph
                                </span>
                              )}
                            </div>
                          )}
                          <p className="whitespace-pre-wrap">{msg.content}</p>

                          {!isUser && msg.relatedConcepts && msg.relatedConcepts.length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-1 pt-1.5 border-t border-slate-200/70 dark:border-slate-700/70">
                              {msg.relatedConcepts.map(concept => (
                                <span
                                  key={concept}
                                  className="rounded-full bg-emerald-50 dark:bg-emerald-950/60 px-2 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-300"
                                >
                                  {concept}
                                </span>
                              ))}
                            </div>
                          )}

                          {!isUser && msg.citations && msg.citations.length > 0 && (
                            <div className="mt-2 border-t border-slate-200/70 dark:border-slate-700/70 pt-2">
                              <button
                                type="button"
                                onClick={() => setExpandedCitationsMsgId(isExpanded ? null : msg.id)}
                                className="inline-flex items-center gap-1 text-[10.5px] font-semibold text-blue-600 dark:text-blue-400"
                              >
                                {msg.citations.length} grounded citations
                                {isExpanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                              </button>
                              {isExpanded && (
                                <div className="mt-1.5 space-y-1.5">
                                  {msg.citations.map(cit => {
                                    const targetPaper = activeWorkspacePapers.find(p => p.id === (cit.paperId || cit.id));
                                    return (
                                      <div key={`${cit.id}-${cit.index}`} className="rounded-lg bg-white dark:bg-slate-800 p-2 text-[10.5px]">
                                        <div className="flex flex-wrap items-center justify-between gap-1">
                                          <p className="font-semibold text-slate-800 dark:text-slate-200">
                                            [S{cit.index}] {cit.title}
                                            {cit.page != null ? ` (p.${cit.page})` : cit.section ? ` · ${cit.section}` : ''}
                                          </p>
                                          {cit.accessType && (
                                            <span className="rounded bg-slate-100 dark:bg-slate-700 px-1.5 py-0.5 text-[9.5px] font-medium text-slate-600 dark:text-slate-300">
                                              {cit.accessType === 'private_upload'
                                                ? 'Private PDF'
                                                : cit.accessType === 'abstract_only'
                                                  ? 'Abstract'
                                                  : 'Open Access'}
                                            </span>
                                          )}
                                        </div>
                                        <p className="mt-0.5 text-slate-500 dark:text-slate-400 line-clamp-3">
                                          {cit.supportingPassage}
                                        </p>
                                        <div className="mt-1.5 flex flex-wrap items-center gap-2.5 text-[10px]">
                                          {targetPaper && (
                                            <button
                                              type="button"
                                              onClick={() => openExaminer(targetPaper, 'chunks', cit.chunkId || null)}
                                              className="font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                                            >
                                              View in Examiner
                                            </button>
                                          )}
                                          {targetPaper && (targetPaper.accessType === 'private_upload' || targetPaper.assetId) && (
                                            <button
                                              type="button"
                                              onClick={() => {
                                                openExaminer(targetPaper, 'overview', null);
                                                void handlePreviewPrivatePdf(targetPaper);
                                              }}
                                              className="font-semibold text-emerald-600 dark:text-emerald-400 hover:underline"
                                            >
                                              Preview PDF
                                            </button>
                                          )}
                                          {(cit.doiUrl || cit.url) && (
                                            <a
                                              href={cit.doiUrl || cit.url}
                                              target="_blank"
                                              rel="noreferrer"
                                              className="inline-flex items-center gap-1 font-medium text-blue-600 dark:text-blue-400 hover:underline"
                                            >
                                              <ExternalLink className="h-2.5 w-2.5" />
                                              {cit.doi ? `DOI ${cit.doi}` : 'Source URL'}
                                            </a>
                                          )}
                                        </div>
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                        {!isUser && (
                          <div className="mt-1 flex items-center gap-2 px-1">
                            {(msg.answerType === 'error' || msg.answerType === 'retrieval_only') && msg.retryQuestion && (
                              <button
                                type="button"
                                onClick={() => void handleSendChat(msg.retryQuestion)}
                                className="inline-flex items-center gap-1 text-[10px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                              >
                                <RefreshCw className="h-2.5 w-2.5" />
                                Retry
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => {
                                void navigator.clipboard.writeText(msg.content);
                                setCopiedMsgId(msg.id);
                                window.setTimeout(() => setCopiedMsgId(null), 1500);
                              }}
                              className="inline-flex items-center gap-1 text-[10px] text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
                            >
                              {copiedMsgId === msg.id ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                              {copiedMsgId === msg.id ? 'Copied' : 'Copy'}
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
                {chatLoading && (
                  <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                    <LoaderCircle className="h-3.5 w-3.5 animate-spin text-blue-600" />
                    Searching workspace passages &amp; graph evidence...
                  </div>
                )}
                <div ref={chatEndRef} />
              </div>

              {/* Chat Composer */}
              <form
                onSubmit={e => {
                  e.preventDefault();
                  void handleSendChat();
                }}
                className="border-t border-slate-100 dark:border-slate-800 p-3 shrink-0"
              >
                <div className="flex items-center gap-2 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 p-1.5 focus-within:border-blue-500">
                  <input
                    type="text"
                    value={chatPrompt}
                    onChange={e => setChatPrompt(e.target.value)}
                    placeholder={`Ask about ${activeWorkspace.name}...`}
                    className="min-w-0 flex-1 bg-transparent px-2 text-xs text-slate-900 dark:text-white outline-none placeholder:text-slate-400"
                  />
                  {chatLoading ? (
                    <button
                      type="button"
                      onClick={stopWorkspaceChat}
                      aria-label="Stop generation"
                      className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-rose-600 text-white hover:bg-rose-700"
                    >
                      <Square className="h-3.5 w-3.5 fill-current" />
                    </button>
                  ) : (
                    <button
                      type="submit"
                      disabled={!chatPrompt.trim()}
                      aria-label="Send message"
                      className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-45"
                    >
                      <Send className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </form>
            </>
          )}
        </aside>
      </div>

      {/* ════════════════════════════════════════════════════════════════ */}
      {/* MODAL: UPLOAD / ADD PAPERS TO WORKSPACE                          */}
      {/* ════════════════════════════════════════════════════════════════ */}
      {isAddModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs"
          onClick={() => setIsAddModalOpen(false)}
        >
          <div
            className="w-full max-w-2xl max-h-[88vh] overflow-y-auto rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-[#0E172A] p-5 sm:p-6 shadow-2xl"
            onClick={e => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 pb-3 border-b border-slate-100 dark:border-slate-800">
              <div>
                <h2 className="text-base font-bold text-slate-900 dark:text-white">
                  Add or Upload Papers to &ldquo;{activeWorkspace.name}&rdquo;
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Assign a workspace folder and upload local files, import identifiers, or attach search results.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setIsAddModalOpen(false)}
                aria-label="Close modal"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-700 dark:hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-100 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/50 px-3 py-2 text-xs">
              <span className="font-semibold text-slate-600 dark:text-slate-300">
                Assign added papers to folder:
              </span>
              <select
                aria-label="Target folder for added paper"
                value={targetUploadFolderId}
                onChange={e => setTargetUploadFolderId(e.target.value)}
                className="h-8 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 text-xs font-medium text-slate-800 dark:text-slate-100 outline-none"
              >
                <option value="">Unfiled</option>
                {folderItems.map(folder => (
                  <option key={folder.id} value={folder.id}>{folder.name}</option>
                ))}
              </select>
            </div>

            <div className="mt-3 flex flex-wrap gap-1.5 border-b border-slate-100 dark:border-slate-800 pb-3">
              {([
                { id: 'upload', label: 'Upload PDF / File', icon: FileUp },
                { id: 'identifier', label: 'DOI / arXiv / OpenAlex', icon: Plus },
                { id: 'search', label: 'Search OpenAlex', icon: Search },
                { id: 'library', label: `Saved Library (${libraryCandidates.length})`, icon: BookOpen },
              ] as Array<{ id: AddModalTab; label: string; icon: typeof Upload }>).map(tab => {
                const Icon = tab.icon;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setAddTab(tab.id)}
                    className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                      addTab === tab.id
                        ? 'bg-blue-600 text-white'
                        : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    {tab.label}
                  </button>
                );
              })}
            </div>

            {addTab === 'upload' && (
              <div className="mt-4 space-y-3">
                <label
                  onDragOver={e => { e.preventDefault(); setIsDraggingFile(true); }}
                  onDragLeave={() => setIsDraggingFile(false)}
                  onDrop={e => {
                    e.preventDefault();
                    setIsDraggingFile(false);
                    const file = e.dataTransfer.files?.[0];
                    if (file) void processSelectedFile(file);
                  }}
                  className={`flex cursor-pointer flex-col items-center justify-center rounded-2xl border-2 border-dashed p-6 text-center transition ${
                    isDraggingFile
                      ? 'border-blue-500 bg-blue-50/70 dark:bg-blue-950/40'
                      : 'border-slate-300 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-900/50 hover:border-blue-400'
                  }`}
                >
                  <Upload className="mb-2 h-7 w-7 text-blue-600 dark:text-blue-400" />
                  <p className="text-xs font-bold text-slate-800 dark:text-slate-200">
                    {uploadFileName ? `Selected: ${uploadFileName}` : 'Drop a research PDF (.pdf, max 40 MB) here'}
                  </p>
                  <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                    Or click to browse from your computer
                  </p>
                  <input
                    type="file"
                    accept=".pdf,application/pdf"
                    className="hidden"
                    onChange={e => {
                      const file = e.target.files?.[0];
                      if (file) void processSelectedFile(file);
                    }}
                  />
                </label>

                {uploadPhase !== 'idle' && (
                  <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-900/50 p-3 space-y-2">
                    <div className="flex items-center justify-between text-[11px] font-semibold text-slate-700 dark:text-slate-200">
                      <span>
                        Status:{' '}
                        <span className="uppercase tracking-wider text-blue-600 dark:text-blue-400">
                          {uploadPhase}
                        </span>
                        {uploadFile ? ` · ${(uploadFile.size / (1024 * 1024)).toFixed(2)} MB` : ''}
                      </span>
                      {uploadPhase === 'uploading' && <span>{uploadProgressPct}%</span>}
                    </div>
                    {uploadPhase === 'uploading' && (
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                        <div
                          className="h-full rounded-full bg-blue-600 transition-all duration-150"
                          style={{ width: `${uploadProgressPct}%` }}
                        />
                      </div>
                    )}
                  </div>
                )}

                <div className="grid gap-2.5 sm:grid-cols-2">
                  <input
                    type="text"
                    value={uploadTitle}
                    onChange={e => setUploadTitle(e.target.value)}
                    placeholder="Paper title *"
                    className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500 sm:col-span-2"
                  />
                  <input
                    type="text"
                    value={uploadAuthors}
                    onChange={e => setUploadAuthors(e.target.value)}
                    placeholder="Authors (comma-separated)"
                    className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      type="text"
                      value={uploadYear}
                      onChange={e => setUploadYear(e.target.value)}
                      placeholder="Year"
                      className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                    />
                    <input
                      type="text"
                      value={uploadIdentifier}
                      onChange={e => setUploadIdentifier(e.target.value)}
                      placeholder="DOI or arXiv ID (optional)"
                      className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                    />
                  </div>
                  <textarea
                    value={uploadAbstract}
                    onChange={e => setUploadAbstract(e.target.value)}
                    rows={3}
                    placeholder="Abstract or summary notes (optional)"
                    className="rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-2.5 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500 sm:col-span-2"
                  />
                </div>

                {uploadError && <p className="text-xs font-medium text-rose-600 dark:text-rose-400">{uploadError}</p>}
                {uploadFeedback && <p className="text-xs font-medium text-emerald-600 dark:text-emerald-400">{uploadFeedback}</p>}

                <div className="flex flex-wrap justify-end gap-2 pt-2">
                  {(uploadFile || uploadTitle.trim() || uploadError) && (
                    <button
                      type="button"
                      disabled={uploadBusy}
                      onClick={resetUploadForm}
                      className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-slate-200 dark:border-slate-700 px-3 text-xs font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
                    >
                      Clear
                    </button>
                  )}
                  {uploadedPaperIdForStatus && uploadPhase === 'failed' && (
                    <button
                      type="button"
                      disabled={uploadBusy}
                      onClick={() => {
                        const failedPaper = activeWorkspacePapers.find(p => p.id === uploadedPaperIdForStatus);
                        if (failedPaper) void handleRetryPrivateIngestion(failedPaper);
                      }}
                      className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-amber-300 bg-amber-50 px-3.5 text-xs font-semibold text-amber-800 hover:bg-amber-100"
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> Retry Indexing
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={uploadBusy || !uploadFile || !uploadTitle.trim()}
                    onClick={() => void handleUploadSubmit()}
                    className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-blue-600 px-4 text-xs font-bold text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {uploadBusy ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                    {uploadBusy ? `Uploading (${uploadProgressPct}%)...` : 'Upload Private PDF & Index'}
                  </button>
                </div>
              </div>
            )}

            {addTab === 'identifier' && (
              <form onSubmit={e => void handleImportByIdentifier(e)} className="mt-4 space-y-3">
                <p className="text-xs text-slate-600 dark:text-slate-300">
                  Enter an arXiv ID (e.g. <code className="rounded bg-slate-100 dark:bg-slate-800 px-1">1706.03762</code>), DOI, or OpenAlex URL to fetch metadata, start Vector + Knowledge Graph indexing, and attach it to this workspace.
                </p>
                <div className="flex gap-2">
                  <input
                    type="text"
                    required
                    value={identifierInput}
                    onChange={e => setIdentifierInput(e.target.value)}
                    placeholder="Paste DOI, arXiv ID, or OpenAlex URL..."
                    className="h-10 flex-1 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                  />
                  <button
                    type="submit"
                    disabled={identifierLoading || !identifierInput.trim()}
                    className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-blue-600 px-4 text-xs font-bold text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {identifierLoading ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                    Import &amp; Index
                  </button>
                </div>
                {identifierError && <p className="text-xs font-medium text-rose-600 dark:text-rose-400">{identifierError}</p>}
              </form>
            )}

            {addTab === 'search' && (
              <div className="mt-4 space-y-3">
                <form onSubmit={e => void handleModalSearch(e)} className="flex gap-2">
                  <input
                    type="text"
                    value={modalSearchQuery}
                    onChange={e => setModalSearchQuery(e.target.value)}
                    placeholder="Search OpenAlex papers by title, topic, or author..."
                    className="h-10 flex-1 rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                  />
                  <button
                    type="submit"
                    disabled={modalSearchLoading || !modalSearchQuery.trim()}
                    className="inline-flex h-10 items-center gap-1.5 rounded-xl bg-blue-600 px-4 text-xs font-bold text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {modalSearchLoading ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
                    Search
                  </button>
                </form>
                {modalSearchError && <p className="text-xs text-rose-600 dark:text-rose-400">{modalSearchError}</p>}
                <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                  {modalSearchResults.map(paper => {
                    const alreadyIn = activeWorkspacePapers.some(p => p.id === paper.id);
                    return (
                      <div
                        key={paper.id}
                        className="flex items-start justify-between gap-3 rounded-xl border border-slate-200 dark:border-slate-700 p-3 text-xs"
                      >
                        <div className="min-w-0 flex-1">
                          <p className="font-bold text-slate-900 dark:text-white">{paper.title}</p>
                          <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                            {paper.authors.slice(0, 3).join(', ')} {paper.year ? `· ${paper.year}` : ''}
                          </p>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            type="button"
                            disabled={alreadyIn || addingPaperId === paper.id}
                            onClick={() => void handleAddSearchResultPaper(paper, false)}
                            className="h-8 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 text-[11px] font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
                          >
                            {alreadyIn ? 'Added' : 'Add'}
                          </button>
                          <button
                            type="button"
                            disabled={alreadyIn || addingPaperId === paper.id}
                            onClick={() => void handleAddSearchResultPaper(paper, true)}
                            className="h-8 rounded-lg bg-blue-600 px-2.5 text-[11px] font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
                          >
                            Add &amp; Index
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {addTab === 'library' && (
              <div className="mt-4 max-h-80 space-y-2 overflow-y-auto pr-1">
                {libraryCandidates.length === 0 ? (
                  <p className="py-6 text-center text-xs text-slate-500 dark:text-slate-400">
                    All papers in your library are already attached to this workspace, or your library is empty.
                  </p>
                ) : (
                  libraryCandidates.map(paper => (
                    <div
                      key={paper.id}
                      className="flex items-start justify-between gap-3 rounded-xl border border-slate-200 dark:border-slate-700 p-3 text-xs"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="font-bold text-slate-900 dark:text-white">{paper.title}</p>
                        <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                          {paper.authors.slice(0, 3).join(', ')} {paper.year ? `· ${paper.year}` : ''}
                          {savedPaperIds.includes(paper.id) ? ' · Saved' : ''}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => void attachPaperAndFolder(paper)}
                        className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg bg-blue-600 px-3 text-[11px] font-semibold text-white hover:bg-blue-700"
                      >
                        <Plus className="h-3 w-3" /> Add
                      </button>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
