import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUpRight,
  BookOpen,
  Bot,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Database,
  ExternalLink,
  FilePlus2,
  FileText,
  FileUp,
  FolderKanban,
  FolderPlus,
  GitCompare,
  Layers,
  LoaderCircle,
  MessageSquare,
  Network,
  NotebookPen,
  Plus,
  RefreshCw,
  Search,
  Send,
  Sparkles,
  Square,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { useApp, type ReadingStatus } from '../../context/AppContext';
import { useAuth } from '../../context/AuthContext';
import {
  normalizeAuthenticatedUserId,
  readUserStorageJson,
  writeUserStorageJson,
} from '../../lib/userStorage';
import {
  askResearchQuestion,
  getPaperChunks,
  getPaperDetails,
  getPaperGraph,
  getPaperIngestionStatus,
  ingestPaper,
  searchPapers,
  type IngestionStatus,
  type PaperChunkSummary,
  type ResearchGraph,
} from '../../services/api';
import type { ChatMessage, Paper } from '../../types';

type AddModalTab = 'upload' | 'identifier' | 'search' | 'library';
type ExamineTab = 'overview' | 'notes' | 'chunks' | 'graph';
type RightPanelTab = 'chat' | 'notes';
type StatusFilter = 'all' | ReadingStatus | 'indexed';

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DOI_REGEX = /\b(10\.\d{4,9}\/[-._;()/:A-Z0-9]+)\b/i;
const ARXIV_REGEX = /\b(?:arxiv[:\s]*)?(\d{4}\.\d{4,5}(?:v\d+)?)\b/i;

function isWorkspaceChatHistory(value: unknown): value is Record<string, ChatMessage[]> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  return Object.values(value as Record<string, unknown>).every(messages =>
    Array.isArray(messages) && messages.every(message => {
      if (!message || typeof message !== 'object') return false;
      const item = message as Partial<ChatMessage>;
      return typeof item.id === 'string' &&
        (item.sender === 'user' || item.sender === 'assistant') &&
        typeof item.content === 'string' &&
        typeof item.timestamp === 'string';
    }),
  );
}

function isWorkspaceScratchpads(value: unknown): value is Record<string, string> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  return Object.values(value as Record<string, unknown>).every(item => typeof item === 'string');
}

function parseBibtexBasic(raw: string): Partial<Paper> {
  const titleMatch = raw.match(/title\s*=\s*[{"]([^}"]+)[}"]/i);
  const authorMatch = raw.match(/author\s*=\s*[{"]([^}"]+)[}"]/i);
  const yearMatch = raw.match(/year\s*=\s*[{"]?(\d{4})[}"]?/i);
  const doiMatch = raw.match(/doi\s*=\s*[{"]([^}"]+)[}"]/i);
  const abstractMatch = raw.match(/abstract\s*=\s*[{"]([^}"]+)[}"]/i);
  const venueMatch = raw.match(/(?:journal|booktitle)\s*=\s*[{"]([^}"]+)[}"]/i);
  return {
    title: titleMatch?.[1]?.trim(),
    authors: authorMatch?.[1]?.split(/\s+and\s+/i).map(s => s.trim()).filter(Boolean),
    year: yearMatch?.[1] ? Number(yearMatch[1]) : undefined,
    doi: doiMatch?.[1]?.trim(),
    abstract: abstractMatch?.[1]?.trim(),
    venue: venueMatch?.[1]?.trim(),
  };
}

function cleanTitleFromFileName(name: string): string {
  return name
    .replace(/\.[^.]+$/, '')
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim() || 'Uploaded Research Paper';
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
    addPaperToWorkspaceState,
    removePaperFromWorkspaceState,
    refreshRemoteWorkspaces,
    workspaceSyncLoading,
    workspaceSyncError,
    paperReadingStatus,
    setPaperReadingStatus,
    paperNotes,
    setPaperNote,
    scratchpad,
    toggleComparisonPaper,
    clearComparison,
    setSelectedPaperId,
    setActivePage,
  } = useApp();
  const { user } = useAuth();
  const storageUserId = normalizeAuthenticatedUserId(user?.id);

  // Workspace creation modal
  const [isNewWorkspaceOpen, setIsNewWorkspaceOpen] = useState(false);
  const [newWorkspaceName, setNewWorkspaceName] = useState('');
  const [newWorkspaceDesc, setNewWorkspaceDesc] = useState('');
  const [creatingWorkspace, setCreatingWorkspace] = useState(false);

  // Add / Upload modal
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [addTab, setAddTab] = useState<AddModalTab>('upload');

  // Upload file form state
  const [uploadFileName, setUploadFileName] = useState('');
  const [uploadTitle, setUploadTitle] = useState('');
  const [uploadAuthors, setUploadAuthors] = useState('');
  const [uploadYear, setUploadYear] = useState(String(new Date().getFullYear()));
  const [uploadIdentifier, setUploadIdentifier] = useState('');
  const [uploadAbstract, setUploadAbstract] = useState('');
  const [uploadPreviewText, setUploadPreviewText] = useState('');
  const [uploadBusy, setUploadBusy] = useState(false);
  const [uploadFeedback, setUploadFeedback] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [isDraggingFile, setIsDraggingFile] = useState(false);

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

  // Workspace paper list & selection
  const [paperFilter, setPaperFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [ingestionByPaper, setIngestionByPaper] = useState<Record<string, IngestionStatus>>({});
  const [ingestingPaperId, setIngestingPaperId] = useState<string | null>(null);
  const [workspaceActionError, setWorkspaceActionError] = useState<string | null>(null);
  const pollCountRef = useRef(0);

  // Inline Examiner state
  const [examinedPaperId, setExaminedPaperId] = useState<string | null>(null);
  const [examineTab, setExamineTab] = useState<ExamineTab>('overview');
  const [chunksByPaper, setChunksByPaper] = useState<Record<string, PaperChunkSummary[]>>({});
  const [chunksLoading, setChunksLoading] = useState(false);
  const [chunksError, setChunksError] = useState<string | null>(null);
  const [graphByPaper, setGraphByPaper] = useState<Record<string, ResearchGraph>>({});
  const [graphLoading, setGraphLoading] = useState(false);
  const [graphError, setGraphError] = useState<string | null>(null);

  // Right panel: Workspace Chatbot + Scratchpad
  const [rightTab, setRightTab] = useState<RightPanelTab>('chat');
  const [chatHistoryByWorkspace, setChatHistoryByWorkspace] = useState<Record<string, ChatMessage[]>>({});
  const [workspaceScratchpads, setWorkspaceScratchpads] = useState<Record<string, string>>({});
  const [chatStorageOwnerId, setChatStorageOwnerId] = useState<string | null>(null);
  const [scratchpadStorageOwnerId, setScratchpadStorageOwnerId] = useState<string | null>(null);
  const [chatPrompt, setChatPrompt] = useState('');
  const [chatScopeMode, setChatScopeMode] = useState<'workspace' | 'selected'>('workspace');
  const [chatLoading, setChatLoading] = useState(false);
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null);
  const [expandedCitationsMsgId, setExpandedCitationsMsgId] = useState<string | null>(null);
  const chatControllerRef = useRef<AbortController | null>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const storageReady = Boolean(
    storageUserId &&
    chatStorageOwnerId === storageUserId &&
    scratchpadStorageOwnerId === storageUserId,
  );
  const activeChatMessages = useMemo(
    () => storageReady ? chatHistoryByWorkspace[activeWorkspaceId] || [] : [],
    [chatHistoryByWorkspace, activeWorkspaceId, storageReady],
  );
  const activeWorkspaceScratchpad = storageReady
    ? workspaceScratchpads[activeWorkspaceId] ?? ''
    : '';

  // Restore chat threads and notes scoped to both the signed-in user and active workspace.
  useEffect(() => {
    if (!storageUserId) {
      setChatHistoryByWorkspace({});
      setWorkspaceScratchpads({});
      setChatStorageOwnerId(null);
      setScratchpadStorageOwnerId(null);
      return;
    }

    setChatStorageOwnerId(null);
    setScratchpadStorageOwnerId(null);
    setChatHistoryByWorkspace(
      readUserStorageJson<Record<string, ChatMessage[]>>(
        storageUserId,
        'workspace_chat_history',
        {},
        isWorkspaceChatHistory,
      ),
    );

    const storedScratchpads = readUserStorageJson<Record<string, string>>(
      storageUserId,
      'workspace_scratchpads',
      {},
      isWorkspaceScratchpads,
    );
    // Keep legacy user-level notes by assigning them to the workspace active at migration time.
    const nextScratchpads =
      Object.keys(storedScratchpads).length === 0 && scratchpad.trim()
        ? { [activeWorkspaceId]: scratchpad }
        : storedScratchpads;
    setWorkspaceScratchpads(nextScratchpads);
    setChatStorageOwnerId(storageUserId);
    setScratchpadStorageOwnerId(storageUserId);
  }, [storageUserId]);

  useEffect(() => {
    if (!storageUserId || chatStorageOwnerId !== storageUserId) return;
    writeUserStorageJson(storageUserId, 'workspace_chat_history', chatHistoryByWorkspace);
  }, [storageUserId, chatStorageOwnerId, chatHistoryByWorkspace]);

  useEffect(() => {
    if (!storageUserId || scratchpadStorageOwnerId !== storageUserId) return;
    writeUserStorageJson(storageUserId, 'workspace_scratchpads', workspaceScratchpads);
  }, [storageUserId, scratchpadStorageOwnerId, workspaceScratchpads]);

  const handleSwitchWorkspace = useCallback(
    (workspaceId: string) => {
      chatControllerRef.current?.abort();
      chatControllerRef.current = null;
      setChatLoading(false);
      setChatPrompt('');
      setChatScopeMode('workspace');
      setSelectedIds([]);
      setExaminedPaperId(null);
      setActiveWorkspaceId(workspaceId);
    },
    [setActiveWorkspaceId],
  );

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [activeChatMessages, chatLoading]);

  useEffect(() => {
    return () => {
      chatControllerRef.current?.abort();
    };
  }, []);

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
      if (pollCountRef.current > 100) {
        window.clearInterval(timer);
        return;
      }
      void Promise.all(
        activeEntries.map(async ([localId, status]) => {
          try {
            const next = await getPaperIngestionStatus(status.canonical_paper_id || localId);
            setIngestionByPaper(prev => ({ ...prev, [localId]: next }));
            if (next.status === 'ready' || next.status === 'abstract_only') {
              void refreshRemoteWorkspaces();
            }
          } catch {
            // Keep last known status
          }
        }),
      );
    }, 3000);
    return () => window.clearInterval(timer);
  }, [ingestionByPaper, refreshRemoteWorkspaces]);

  const filteredWorkspacePapers = useMemo(() => {
    const q = paperFilter.trim().toLowerCase();
    return activeWorkspacePapers.filter(paper => {
      const matchesQuery =
        !q ||
        paper.title.toLowerCase().includes(q) ||
        paper.authors.some(a => a.toLowerCase().includes(q)) ||
        (paper.doi || '').toLowerCase().includes(q);
      if (!matchesQuery) return false;
      if (statusFilter === 'all') return true;
      if (statusFilter === 'indexed') {
        const live = ingestionByPaper[paper.id];
        return Boolean(paper.vectorReady || live?.vector_ready || live?.status === 'ready');
      }
      return paperReadingStatus[paper.id] === statusFilter;
    });
  }, [activeWorkspacePapers, ingestionByPaper, paperFilter, paperReadingStatus, statusFilter]);

  const examinedPaper = useMemo(
    () =>
      activeWorkspacePapers.find(p => p.id === examinedPaperId) ||
      activeWorkspacePapers[0] ||
      null,
    [activeWorkspacePapers, examinedPaperId],
  );

  const libraryCandidates = useMemo(() => {
    const inWorkspace = new Set(activeWorkspacePapers.map(p => p.id));
    return allPapers.filter(p => !inWorkspace.has(p.id));
  }, [activeWorkspacePapers, allPapers]);

  const workspaceStats = useMemo(() => {
    let vectorCount = 0;
    let graphCount = 0;
    let readingCount = 0;
    for (const paper of activeWorkspacePapers) {
      const live = ingestionByPaper[paper.id];
      if (paper.vectorReady || live?.vector_ready || live?.status === 'ready') vectorCount += 1;
      if (paper.graphReady || live?.graph_ready) graphCount += 1;
      if (paperReadingStatus[paper.id] === 'reading') readingCount += 1;
    }
    return {
      total: activeWorkspacePapers.length,
      vectorCount,
      graphCount,
      readingCount,
    };
  }, [activeWorkspacePapers, ingestionByPaper, paperReadingStatus]);

  const handleCreateWorkspace = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!newWorkspaceName.trim() || creatingWorkspace) return;
    setCreatingWorkspace(true);
    try {
      await createUserWorkspace(newWorkspaceName.trim(), newWorkspaceDesc.trim());
      setNewWorkspaceName('');
      setNewWorkspaceDesc('');
      setIsNewWorkspaceOpen(false);
    } finally {
      setCreatingWorkspace(false);
    }
  };

  const resetUploadForm = () => {
    setUploadFileName('');
    setUploadTitle('');
    setUploadAuthors('');
    setUploadYear(String(new Date().getFullYear()));
    setUploadIdentifier('');
    setUploadAbstract('');
    setUploadPreviewText('');
    setUploadError(null);
    setUploadFeedback(null);
  };

  const processSelectedFile = async (file: File) => {
    setUploadError(null);
    setUploadFeedback(null);
    setUploadFileName(file.name);

    const ext = file.name.split('.').pop()?.toLowerCase() || '';
    const allowed = ['pdf', 'txt', 'md', 'bib'];
    if (!allowed.includes(ext)) {
      setUploadError('Please select a PDF, TXT, Markdown, or BibTeX (.bib) file.');
      return;
    }

    const baseTitle = cleanTitleFromFileName(file.name);
    const arxivFromName = file.name.match(ARXIV_REGEX)?.[1];

    try {
      const slice = file.slice(0, 262_144);
      const buffer = await slice.arrayBuffer();
      const decoded = new TextDecoder('utf-8', { fatal: false }).decode(buffer);

      if (ext === 'bib') {
        const parsed = parseBibtexBasic(decoded);
        setUploadTitle(parsed.title || baseTitle);
        setUploadAuthors((parsed.authors || []).join(', '));
        if (parsed.year) setUploadYear(String(parsed.year));
        if (parsed.doi) setUploadIdentifier(parsed.doi);
        if (parsed.abstract) setUploadAbstract(parsed.abstract);
        setUploadPreviewText(decoded.slice(0, 2500));
        return;
      }

      if (ext === 'txt' || ext === 'md') {
        const lines = decoded.split(/\r?\n/).map(l => l.trim()).filter(Boolean);
        setUploadTitle(lines[0]?.slice(0, 180) || baseTitle);
        const doiMatch = decoded.match(DOI_REGEX)?.[1];
        const arxivMatch = decoded.match(ARXIV_REGEX)?.[1] || arxivFromName;
        if (doiMatch) setUploadIdentifier(doiMatch);
        else if (arxivMatch) setUploadIdentifier(`arxiv:${arxivMatch}`);
        setUploadAbstract(lines.slice(1, 5).join(' ').slice(0, 1200));
        setUploadPreviewText(decoded.slice(0, 4000));
        return;
      }

      // PDF inspection: extract PDF Title metadata / embedded DOI or arXiv identifier when present
      const pdfTitleMatch = decoded.match(/\/Title\s*\(([^()]{3,160})\)/);
      const pdfAuthorMatch = decoded.match(/\/Author\s*\(([^()]{2,120})\)/);
      const doiInPdf = decoded.match(DOI_REGEX)?.[1];
      const arxivInPdf = decoded.match(ARXIV_REGEX)?.[1] || arxivFromName;

      setUploadTitle(
        pdfTitleMatch?.[1]?.replace(/\\([()\\])/g, '$1').trim() || baseTitle,
      );
      if (pdfAuthorMatch?.[1]) {
        setUploadAuthors(pdfAuthorMatch[1].replace(/\\([()\\])/g, '$1').trim());
      }
      if (doiInPdf) setUploadIdentifier(doiInPdf);
      else if (arxivInPdf) setUploadIdentifier(`arxiv:${arxivInPdf}`);

      // Collect readable ASCII text chunks if uncompressed streams are present
      const asciiRuns = decoded.match(/[A-Za-z0-9 ,.;:()\-/'"]{30,}/g) || [];
      const readableSample = asciiRuns
        .filter(run => !run.includes('endobj') && !run.includes('stream') && !run.includes('FlateDecode'))
        .slice(0, 12)
        .join(' ')
        .replace(/\s+/g, ' ')
        .trim();
      setUploadPreviewText(
        readableSample || `Uploaded PDF file "${file.name}" (${Math.max(1, Math.round(file.size / 1024))} KB). Add a DOI/arXiv ID above to index full text & Knowledge Graph in the backend.`,
      );
    } catch {
      setUploadTitle(baseTitle);
      if (arxivFromName) setUploadIdentifier(`arxiv:${arxivFromName}`);
      setUploadError('Could not inspect file bytes; fill in the title/identifier manually to add it.');
    }
  };

  const handleUploadSubmit = async (indexWithBackend: boolean) => {
    setUploadError(null);
    setUploadFeedback(null);
    const cleanedTitle = uploadTitle.trim();
    if (!cleanedTitle) {
      setUploadError('Please provide a paper title.');
      return;
    }

    setUploadBusy(true);
    try {
      const parsedAuthors = uploadAuthors
        .split(',')
        .map(a => a.trim())
        .filter(Boolean);
      const numericYear = Number(uploadYear);
      const cleanedId = uploadIdentifier.trim();

      if (indexWithBackend && cleanedId) {
        let resolvedMeta: Paper | null = null;
        try {
          resolvedMeta = await getPaperDetails(cleanedId);
        } catch {
          resolvedMeta = null;
        }
        const status = await ingestPaper(cleanedId);
        const canonicalId = status.canonical_paper_id || cleanedId;
        const paperObj: Paper = {
          id: canonicalId,
          title: resolvedMeta?.title || cleanedTitle,
          authors: resolvedMeta?.authors?.length ? resolvedMeta.authors : parsedAuthors,
          year: resolvedMeta?.year || (Number.isFinite(numericYear) ? numericYear : 0),
          citations: resolvedMeta?.citations ?? 0,
          citationCountAvailable: resolvedMeta?.citationCountAvailable ?? false,
          abstract: resolvedMeta?.abstract || uploadAbstract.trim() || 'Abstract not available.',
          venue: resolvedMeta?.venue,
          doi: resolvedMeta?.doi || (DOI_REGEX.test(cleanedId) ? cleanedId : undefined),
          url: resolvedMeta?.url,
          pdfUrl: resolvedMeta?.pdfUrl,
          source: 'Workspace Upload',
          openAccess: resolvedMeta?.openAccess,
          localFileName: uploadFileName || undefined,
          extractedTextPreview: uploadPreviewText || undefined,
          ingestionStatus: status.status,
          vectorReady: Boolean(status.vector_ready),
          graphReady: Boolean(status.graph_ready),
        };
        setIngestionByPaper(prev => ({ ...prev, [canonicalId]: status }));
        await addPaperToWorkspaceState(paperObj);
        setExaminedPaperId(canonicalId);
        setUploadFeedback('Added to workspace and started backend vector + graph indexing.');
        resetUploadForm();
        setIsAddModalOpen(false);
        return;
      }

      const localPaperId = cleanedId || `upload-${Date.now()}`;
      const localPaper: Paper = {
        id: localPaperId,
        title: cleanedTitle,
        authors: parsedAuthors,
        year: Number.isFinite(numericYear) && numericYear > 1900 ? numericYear : new Date().getFullYear(),
        citations: 0,
        citationCountAvailable: false,
        abstract:
          uploadAbstract.trim() ||
          uploadPreviewText.slice(0, 600) ||
          `Local workspace upload${uploadFileName ? ` (${uploadFileName})` : ''}.`,
        doi: DOI_REGEX.test(cleanedId) ? cleanedId : undefined,
        source: 'Local Upload',
        localUpload: true,
        localFileName: uploadFileName || undefined,
        extractedTextPreview: uploadPreviewText || undefined,
      };
      await addPaperToWorkspaceState(localPaper);
      setExaminedPaperId(localPaper.id);
      resetUploadForm();
      setIsAddModalOpen(false);
    } catch (error) {
      setUploadError(error instanceof Error ? error.message : 'Failed to upload or index paper.');
    } finally {
      setUploadBusy(false);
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
      await addPaperToWorkspaceState(importedPaper);
      setExaminedPaperId(canonicalId);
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
        await addPaperToWorkspaceState(syncedPaper);
        setExaminedPaperId(canonicalId);
      } else {
        await addPaperToWorkspaceState(paper);
        setExaminedPaperId(paper.id);
      }
    } catch (error) {
      setWorkspaceActionError(error instanceof Error ? error.message : 'Could not add paper to workspace.');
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
        await addPaperToWorkspaceState({
          ...paper,
          id: canonicalId,
          ingestionStatus: status.status,
          vectorReady: Boolean(status.vector_ready),
          graphReady: Boolean(status.graph_ready),
        });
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

  const openExaminer = (paper: Paper, tab: ExamineTab = 'overview') => {
    setExaminedPaperId(paper.id);
    setExamineTab(tab);
    if (tab === 'chunks' && !chunksByPaper[paper.id]) {
      void loadChunksForExaminer(paper.id);
    }
    if (tab === 'graph' && !graphByPaper[paper.id]) {
      void loadGraphForExaminer(paper.id);
    }
  };

  const toggleSelectPaper = (paperId: string) => {
    setSelectedIds(prev => (prev.includes(paperId) ? prev.filter(id => id !== paperId) : [...prev, paperId]));
  };

  const handleComparePapersFromWorkspace = () => {
    const candidateIds =
      selectedIds.length >= 2
        ? selectedIds.slice(0, 10)
        : activeWorkspacePapers.map(p => p.id).slice(0, 10);
    if (candidateIds.length < 2) return;
    clearComparison();
    // toggleComparisonPaper applies functional updates in order; do not inspect
    // the comparison state captured by this render because it may be stale.
    for (const id of candidateIds) {
      toggleComparisonPaper(id);
    }
    setActivePage('compare');
  };

  const handleSendChat = useCallback(async (overridePrompt?: string, explicitPaperIds?: string[]) => {
    const question = (overridePrompt ?? chatPrompt).trim();
    if (!question || chatLoading) return;

    const userMsg: ChatMessage = {
      id: `ws-user-${Date.now()}`,
      sender: 'user',
      content: question,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    };

    setChatHistoryByWorkspace(prev => ({
      ...prev,
      [activeWorkspaceId]: [...(prev[activeWorkspaceId] || []), userMsg],
    }));
    if (!overridePrompt) setChatPrompt('');
    setChatLoading(true);

    const targetPaperIds =
      explicitPaperIds ??
      (chatScopeMode === 'selected' && selectedIds.length > 0
        ? selectedIds
        : activeWorkspacePapers.map(p => p.id));

    const backendPaperIds = targetPaperIds.filter(id => !id.startsWith('upload-'));
    const backendWorkspaceId =
      activeWorkspace.isBackendSynced && UUID_REGEX.test(activeWorkspace.id)
        ? activeWorkspace.id
        : undefined;

    const controller = new AbortController();
    chatControllerRef.current = controller;

    try {
      if (backendPaperIds.length === 0 && !backendWorkspaceId) {
        const localTitles = activeWorkspacePapers
          .filter(p => targetPaperIds.includes(p.id))
          .map(p => `• ${p.title}`)
          .join('\n');
        setChatHistoryByWorkspace(prev => ({
          ...prev,
          [activeWorkspaceId]: [
            ...(prev[activeWorkspaceId] || []),
            {
              id: `ws-ai-${Date.now()}`,
              sender: 'assistant',
              content: activeWorkspacePapers.length === 0
                ? 'This workspace has no papers yet. Upload or add papers from Search / DOI / arXiv first so I can answer with grounded citations.'
                : `The papers in scope are local browser uploads without a backend vector index yet:\n${localTitles}\n\nAttach a DOI / arXiv ID or add open-access papers to run full RAG + Knowledge Graph retrieval.`,
              timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
              answerType: 'insufficient_context',
            },
          ],
        }));
        return;
      }

      const response = await askResearchQuestion(
        question,
        backendPaperIds,
        controller.signal,
        backendWorkspaceId,
      );
      if (controller.signal.aborted) return;
      setChatHistoryByWorkspace(prev => ({
        ...prev,
        [activeWorkspaceId]: [
          ...(prev[activeWorkspaceId] || []),
          {
            id: `ws-ai-${Date.now()}`,
            sender: 'assistant',
            content: response.answer,
            timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
            answerType: response.answer_type,
            citations: response.citations.map(c => ({
              id: c.paper_id,
              index: c.index,
              title: c.title,
              url: c.url || undefined,
              doi: c.doi || undefined,
              page: c.page,
              section: c.section,
              supportingPassage: c.supporting_passage,
            })),
            relatedConcepts: Array.from(
              new Set(
                (response.graph_evidence || [])
                  .map(g => g.entity)
                  .filter((e): e is string => Boolean(e)),
              ),
            ).slice(0, 6),
          },
        ],
      }));
    } catch (error) {
      if (controller.signal.aborted) return;
      setChatHistoryByWorkspace(prev => ({
        ...prev,
        [activeWorkspaceId]: [
          ...(prev[activeWorkspaceId] || []),
          {
            id: `ws-err-${Date.now()}`,
            sender: 'assistant',
            content: error instanceof Error ? error.message : 'Workspace chatbot could not complete the request.',
            timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
            answerType: 'error',
          },
        ],
      }));
    } finally {
      // An older, aborted request must not clear the loading state of a newer chat request.
      if (chatControllerRef.current === controller) {
        chatControllerRef.current = null;
        setChatLoading(false);
      }
    }
  }, [
    activeWorkspace.id,
    activeWorkspace.isBackendSynced,
    activeWorkspaceId,
    activeWorkspacePapers,
    chatLoading,
    chatPrompt,
    chatScopeMode,
    selectedIds,
  ]);

  const stopWorkspaceChat = () => {
    chatControllerRef.current?.abort();
    chatControllerRef.current = null;
    setChatLoading(false);
  };

  const quickWorkspacePrompts = [
    'Summarize the key findings across all papers in this workspace.',
    'Compare the methods, datasets, and limitations of these studies.',
    'What shared concepts or methodologies connect the papers here?',
    'What open research gaps remain based on these papers?',
  ];

  return (
    <div className="min-h-full bg-[#F5F7FB] dark:bg-[#080E1A] px-4 py-5 sm:px-6 lg:px-7 transition-colors duration-200">
      <div className="mx-auto max-w-[1520px] space-y-4">

        {/* ── MULTI-WORKSPACE BAR ── */}
        <section
          aria-label="Workspace selector"
          className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-[#0E172A] p-4 shadow-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky-50 dark:bg-sky-950/60 text-sky-600 dark:text-sky-400 border border-sky-100 dark:border-sky-800/50">
                <FolderKanban className="h-5 w-5" />
              </span>
              <div>
                <div className="flex items-center gap-2">
                  <h1 className="text-lg font-bold text-slate-900 dark:text-white tracking-tight">
                    Research Workspaces
                  </h1>
                  <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                    {workspaces.length} {workspaces.length === 1 ? 'workspace' : 'workspaces'}
                  </span>
                </div>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Organize separate projects, upload & index papers, examine evidence, and chat per workspace.
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void refreshRemoteWorkspaces()}
                disabled={workspaceSyncLoading}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800/80 px-3 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:border-blue-300 dark:hover:border-slate-600 disabled:opacity-60"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${workspaceSyncLoading ? 'animate-spin' : ''}`} />
                Sync
              </button>
              <button
                type="button"
                onClick={() => setIsNewWorkspaceOpen(v => !v)}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 text-xs font-bold text-white shadow-xs transition hover:bg-blue-700"
              >
                <FolderPlus className="h-3.5 w-3.5" />
                New Workspace
              </button>
            </div>
          </div>

          {workspaceSyncError && (
            <p className="mt-2.5 rounded-lg border border-amber-200 dark:border-amber-800/60 bg-amber-50 dark:bg-amber-950/40 px-3 py-1.5 text-xs text-amber-800 dark:text-amber-300">
              {workspaceSyncError}
            </p>
          )}

          {/* Workspace Switcher Pills */}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {workspaces.map(ws => {
              const isSelected = ws.id === activeWorkspace.id;
              return (
                <button
                  key={ws.id}
                  type="button"
                  onClick={() => handleSwitchWorkspace(ws.id)}
                  className={`group inline-flex items-center gap-2 rounded-xl border px-3 py-2 text-left text-xs transition ${
                    isSelected
                      ? 'border-blue-500 bg-blue-50/90 dark:bg-blue-950/60 text-blue-900 dark:text-blue-200 shadow-xs'
                      : 'border-slate-200 dark:border-slate-700/80 bg-slate-50/70 dark:bg-slate-800/40 text-slate-700 dark:text-slate-300 hover:border-blue-300 dark:hover:border-slate-600'
                  }`}
                >
                  <span className={`h-2 w-2 rounded-full ${isSelected ? 'bg-blue-600 dark:bg-blue-400' : 'bg-slate-400'}`} />
                  <span className="font-semibold max-w-[180px] truncate">{ws.name}</span>
                  <span className={`rounded-md px-1.5 py-0.5 text-[10px] font-bold ${
                    isSelected
                      ? 'bg-blue-600/15 text-blue-700 dark:text-blue-300'
                      : 'bg-slate-200/70 dark:bg-slate-700 text-slate-600 dark:text-slate-300'
                  }`}>
                    {ws.paperIds.length}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Inline Create Workspace Drawer */}
          {isNewWorkspaceOpen && (
            <form
              onSubmit={e => void handleCreateWorkspace(e)}
              className="mt-3 grid gap-2.5 rounded-xl border border-blue-200 dark:border-blue-800/50 bg-blue-50/40 dark:bg-blue-950/20 p-3.5 sm:grid-cols-[1fr_1.4fr_auto]"
            >
              <input
                type="text"
                required
                value={newWorkspaceName}
                onChange={e => setNewWorkspaceName(e.target.value)}
                placeholder="Workspace name (e.g., Medical Vision RAG)"
                className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
              />
              <input
                type="text"
                value={newWorkspaceDesc}
                onChange={e => setNewWorkspaceDesc(e.target.value)}
                placeholder="Short focus or research goal (optional)"
                className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
              />
              <div className="flex items-center gap-2">
                <button
                  type="submit"
                  disabled={creatingWorkspace || !newWorkspaceName.trim()}
                  className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 text-xs font-bold text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {creatingWorkspace ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                  Create
                </button>
                <button
                  type="button"
                  onClick={() => setIsNewWorkspaceOpen(false)}
                  className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 text-xs text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Cancel
                </button>
              </div>
            </form>
          )}
        </section>

        {/* ── ACTIVE WORKSPACE COMMAND HEADER ── */}
        <section className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-[#0E172A] p-4 shadow-xs">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-bold text-slate-900 dark:text-white truncate">
                  {activeWorkspace.name}
                </h2>
                <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                  activeWorkspace.isBackendSynced
                    ? 'bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300'
                    : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                }`}>
                  {activeWorkspace.isBackendSynced ? 'Cloud Synced' : 'Browser Workspace'}
                </span>
              </div>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                {activeWorkspace.description || 'Active workspace for curated papers, uploads, graph inspection, and grounded Q&A.'}
              </p>
              <div className="mt-2.5 flex flex-wrap items-center gap-2 text-[11px] font-semibold">
                <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 dark:bg-slate-800 px-2.5 py-1 text-slate-700 dark:text-slate-200">
                  <FileText className="h-3 w-3 text-blue-600 dark:text-blue-400" />
                  {workspaceStats.total} papers
                </span>
                <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 dark:bg-blue-950/50 px-2.5 py-1 text-blue-700 dark:text-blue-300">
                  <Database className="h-3 w-3" />
                  {workspaceStats.vectorCount} vector ready
                </span>
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 dark:bg-emerald-950/50 px-2.5 py-1 text-emerald-700 dark:text-emerald-300">
                  <Network className="h-3 w-3" />
                  {workspaceStats.graphCount} graph ready
                </span>
                <span className="inline-flex items-center gap-1 rounded-full bg-violet-50 dark:bg-violet-950/50 px-2.5 py-1 text-violet-700 dark:text-violet-300">
                  <BookOpen className="h-3 w-3" />
                  {workspaceStats.readingCount} reading now
                </span>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => { setAddTab('upload'); setIsAddModalOpen(true); }}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 text-xs font-bold text-white shadow-xs transition hover:bg-blue-700"
              >
                <Upload className="h-3.5 w-3.5" />
                Upload / Add Papers
              </button>
              <button
                type="button"
                disabled={activeWorkspacePapers.length < 2 && selectedIds.length < 2}
                onClick={handleComparePapersFromWorkspace}
                title={activeWorkspacePapers.length < 2 ? 'Add at least 2 papers to compare' : 'Compare workspace papers with RAG & Knowledge Graph'}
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
                Graph
              </button>
              <button
                type="button"
                onClick={() => setActivePage('literature')}
                className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-purple-200 dark:border-purple-800/60 bg-purple-50 dark:bg-purple-950/40 px-3 text-xs font-semibold text-purple-800 dark:text-purple-300 hover:bg-purple-100 dark:hover:bg-purple-900/50"
              >
                <BookOpen className="h-3.5 w-3.5" />
                Literature Review
              </button>
            </div>
          </div>

          {workspaceActionError && (
            <div role="alert" className="mt-3 flex items-center justify-between rounded-xl border border-rose-200 dark:border-rose-800/60 bg-rose-50 dark:bg-rose-950/40 px-3.5 py-2 text-xs text-rose-800 dark:text-rose-200">
              <span>{workspaceActionError}</span>
              <button type="button" onClick={() => setWorkspaceActionError(null)} className="ml-2 text-rose-600 dark:text-rose-300 hover:underline">
                Dismiss
              </button>
            </div>
          )}
        </section>

        {/* ── MAIN WORKSPACE SPLIT: PAPERS + EXAMINER (LEFT) & CHATBOT + NOTES (RIGHT) ── */}
        <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(380px,0.95fr)]">

          {/* LEFT: WORKSPACE PAPERS + INLINE EXAMINER */}
          <div className="space-y-4">
            <section className="rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-[#0E172A] shadow-xs overflow-hidden">
              {/* Filter toolbar */}
              <div className="flex flex-col gap-3 border-b border-slate-100 dark:border-slate-800 p-4 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex flex-wrap items-center gap-1">
                  {([
                    { id: 'all', label: `All (${activeWorkspacePapers.length})` },
                    { id: 'reading', label: 'Reading' },
                    { id: 'to_read', label: 'To Read' },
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

                <div className="relative w-full sm:w-64">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    value={paperFilter}
                    onChange={e => setPaperFilter(e.target.value)}
                    placeholder="Filter workspace papers..."
                    className="h-8 w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 pl-8 pr-3 text-xs text-slate-900 dark:text-white outline-none focus:border-blue-500"
                  />
                </div>
              </div>

              {/* Multi-select action bar */}
              {selectedIds.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-blue-100 dark:border-blue-900/60 bg-blue-50/70 dark:bg-blue-950/40 px-4 py-2 text-xs">
                  <span className="font-semibold text-blue-900 dark:text-blue-200">
                    {selectedIds.length} {selectedIds.length === 1 ? 'paper' : 'papers'} selected
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setChatScopeMode('selected');
                        setRightTab('chat');
                        void handleSendChat(
                          `Analyze the ${selectedIds.length} selected paper(s) and highlight their core methods and evidence.`,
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

              {/* Paper Cards */}
              {filteredWorkspacePapers.length === 0 ? (
                <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
                  <span className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400">
                    <FilePlus2 className="h-6 w-6" />
                  </span>
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                    {activeWorkspacePapers.length === 0
                      ? 'This workspace has no papers yet'
                      : 'No papers match the current filter'}
                  </h3>
                  <p className="mt-1 max-w-md text-xs text-slate-500 dark:text-slate-400">
                    Upload a local PDF/BibTeX, import by DOI or arXiv ID, search OpenAlex, or pull from your Saved Library.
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
                    const isExamined = examinedPaperId === paper.id;
                    const readingState = paperReadingStatus[paper.id] || 'to_read';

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
                              <div className="flex items-center gap-1.5 shrink-0">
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
                              {paper.localUpload && (
                                <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-600 dark:text-slate-300">
                                  <FileUp className="h-3 w-3" /> Local Upload{paper.localFileName ? `: ${paper.localFileName}` : ''}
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
                                  void handleSendChat(`Summarize the main contributions, methodology, and findings of "${paper.title}".`, [paper.id]);
                                }}
                                className="inline-flex h-7 items-center gap-1 rounded-lg border border-violet-200 dark:border-violet-800/60 bg-violet-50 dark:bg-violet-950/40 px-2.5 text-[11px] font-semibold text-violet-700 dark:text-violet-300 hover:bg-violet-100 dark:hover:bg-violet-900/50"
                              >
                                <MessageSquare className="h-3 w-3" />
                                Ask AI
                              </button>
                              {!isVectorReady && (!paper.localUpload || Boolean(paper.doi)) && (
                                <button
                                  type="button"
                                  disabled={ingestingPaperId === paper.id || isProcessing}
                                  onClick={() => void handleStartIngestionForPaper(paper)}
                                  className="inline-flex h-7 items-center gap-1 rounded-lg border border-blue-200 dark:border-blue-800/60 bg-blue-50 dark:bg-blue-950/40 px-2.5 text-[11px] font-semibold text-blue-700 dark:text-blue-300 hover:bg-blue-100 disabled:opacity-60"
                                >
                                  <Database className="h-3 w-3" />
                                  {ingestingPaperId === paper.id ? 'Starting...' : isProcessing ? 'Indexing...' : 'Index'}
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

            {/* INLINE DEEP PAPER EXAMINER */}
            {examinedPaper && (
              <section
                aria-label="Paper examiner"
                className="rounded-2xl border border-blue-200/80 dark:border-blue-800/60 bg-white dark:bg-[#0E172A] shadow-xs overflow-hidden"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800 px-4 py-3">
                  <div className="min-w-0">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-blue-600 dark:text-blue-400">
                      Paper Examiner
                    </span>
                    <h3 className="truncate text-sm font-bold text-slate-900 dark:text-white">
                      {examinedPaper.title}
                    </h3>
                  </div>
                  <div className="flex items-center gap-1">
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
                        {examinedPaper.pdfUrl && (
                          <a
                            href={examinedPaper.pdfUrl}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1 font-medium text-emerald-600 dark:text-emerald-400 hover:bg-emerald-50 dark:hover:bg-slate-800"
                          >
                            <FileText className="h-3 w-3" /> Open PDF
                          </a>
                        )}
                      </div>
                    </div>
                  )}

                  {examineTab === 'notes' && (
                    <div className="space-y-2">
                      <label className="block text-xs font-semibold text-slate-700 dark:text-slate-200">
                        Personal annotations for this paper
                      </label>
                      <textarea
                        value={paperNotes[examinedPaper.id] || ''}
                        onChange={e => setPaperNote(examinedPaper.id, e.target.value)}
                        rows={5}
                        placeholder="Record key findings, equations, datasets, limitations, or follow-up hypotheses..."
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
                          No indexed passages returned yet. Click &ldquo;Index&rdquo; on this paper to run vector chunking.
                        </p>
                      ) : (
                        <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
                          {(chunksByPaper[examinedPaper.id] || []).map((chunk, idx) => (
                            <div
                              key={chunk.id || idx}
                              className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-900/60 p-2.5 text-xs"
                            >
                              <div className="mb-1 flex items-center gap-2 text-[10px] font-semibold text-slate-400">
                                <span>Chunk #{chunk.chunk_index ?? idx + 1}</span>
                                {chunk.page != null && <span>· Page {chunk.page}</span>}
                                {chunk.section && <span>· {chunk.section}</span>}
                              </div>
                              <p className="leading-relaxed text-slate-700 dark:text-slate-300">{chunk.text}</p>
                            </div>
                          ))}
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
                            <div className="max-h-40 space-y-1 overflow-y-auto pt-1 text-[11px] text-slate-600 dark:text-slate-300">
                              {(graphByPaper[examinedPaper.id]?.edges || []).slice(0, 8).map(edge => (
                                <div key={edge.id} className="rounded-lg bg-slate-50 dark:bg-slate-900 px-2.5 py-1.5">
                                  <span className="font-semibold text-blue-600 dark:text-blue-400">{edge.relation}</span>
                                  {edge.evidence && <span className="ml-2 text-slate-500 dark:text-slate-400">— {edge.evidence}</span>}
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </section>
            )}
          </div>

          {/* RIGHT: EMBEDDED WORKSPACE CHATBOT & SCRATCHPAD */}
          <aside className="flex flex-col rounded-2xl border border-slate-200/90 dark:border-slate-800 bg-white dark:bg-[#0E172A] shadow-xs overflow-hidden xl:sticky xl:top-[84px] xl:h-[calc(100vh-120px)] min-h-[540px]">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 px-4 py-3 shrink-0">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setRightTab('chat')}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                    rightTab === 'chat'
                      ? 'bg-blue-600 text-white shadow-xs'
                      : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                  }`}
                >
                  <Bot className="h-3.5 w-3.5" />
                  Workspace Chatbot
                </button>
                <button
                  type="button"
                  onClick={() => setRightTab('notes')}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                    rightTab === 'notes'
                      ? 'bg-blue-600 text-white shadow-xs'
                      : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                  }`}
                >
                  <NotebookPen className="h-3.5 w-3.5" />
                  Scratchpad
                </button>
              </div>
              {rightTab === 'chat' && (
                <button
                  type="button"
                  onClick={() => setActivePage('chat')}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-600 dark:text-blue-400 hover:underline"
                >
                  Full Chat <ArrowUpRight className="h-3 w-3" />
                </button>
              )}
            </div>

            {rightTab === 'notes' ? (
              <div className="flex flex-1 flex-col p-4">
                <div className="mb-2 flex items-center justify-between gap-2">
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Capture insights, research questions, and experiment notes for {activeWorkspace.name}.
                  </p>
                  <span className="shrink-0 text-[10px] font-medium text-emerald-600 dark:text-emerald-400">
                    Saved in this browser
                  </span>
                </div>
                <textarea
                  value={activeWorkspaceScratchpad}
                  onChange={e => setWorkspaceScratchpads(prev => ({ ...prev, [activeWorkspaceId]: e.target.value }))}
                  className="flex-1 w-full resize-none rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 p-3 text-xs leading-relaxed text-slate-800 dark:text-slate-100 outline-none focus:border-blue-500"
                  placeholder="Write workspace research notes..."
                />
              </div>
            ) : (
              <>
                {/* Scope Selector */}
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/40 px-4 py-2 text-[11px] shrink-0">
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setChatScopeMode('workspace')}
                      className={`rounded-md px-2 py-1 font-semibold ${
                        chatScopeMode === 'workspace'
                          ? 'bg-blue-100 dark:bg-blue-900/60 text-blue-800 dark:text-blue-200'
                          : 'text-slate-500 dark:text-slate-400 hover:text-slate-800'
                      }`}
                    >
                      All Workspace ({activeWorkspacePapers.length})
                    </button>
                    <button
                      type="button"
                      disabled={selectedIds.length === 0}
                      onClick={() => setChatScopeMode('selected')}
                      className={`rounded-md px-2 py-1 font-semibold disabled:opacity-45 ${
                        chatScopeMode === 'selected'
                          ? 'bg-violet-100 dark:bg-violet-900/60 text-violet-800 dark:text-violet-200'
                          : 'text-slate-500 dark:text-slate-400 hover:text-slate-800'
                      }`}
                    >
                      Selected ({selectedIds.length})
                    </button>
                  </div>
                  {activeChatMessages.length > 0 && (
                    <button
                      type="button"
                      onClick={() =>
                        setChatHistoryByWorkspace(prev => ({ ...prev, [activeWorkspaceId]: [] }))
                      }
                      className="text-slate-400 hover:text-rose-600 dark:hover:text-rose-400"
                    >
                      Clear chat
                    </button>
                  )}
                </div>

                {/* Chat Message List */}
                <div className="flex-1 space-y-3 overflow-y-auto p-4 scrollbar-thin">
                  {activeChatMessages.length === 0 ? (
                    <div className="space-y-4 py-4">
                      <div className="text-center">
                        <span className="mx-auto mb-2 flex h-10 w-10 items-center justify-center rounded-2xl bg-blue-50 dark:bg-blue-950/60 text-blue-600 dark:text-blue-400">
                          <Sparkles className="h-5 w-5" />
                        </span>
                        <h3 className="text-xs font-bold text-slate-900 dark:text-white">
                          Chat with {activeWorkspace.name}
                        </h3>
                        <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                          Ask questions grounded in passages and Knowledge Graph evidence inside this workspace.
                        </p>
                      </div>
                      <div className="space-y-1.5">
                        {quickWorkspacePrompts.map(item => (
                          <button
                            key={item}
                            type="button"
                            onClick={() => void handleSendChat(item)}
                            className="w-full rounded-xl border border-slate-200 dark:border-slate-700/80 bg-slate-50/70 dark:bg-slate-800/40 px-3 py-2 text-left text-[11.5px] font-medium text-slate-700 dark:text-slate-200 transition hover:border-blue-300 hover:bg-blue-50/50 dark:hover:bg-slate-800"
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
                            className={`max-w-[92%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                              isUser
                                ? 'bg-blue-600 text-white'
                                : 'border border-slate-200 dark:border-slate-700/80 bg-slate-50 dark:bg-slate-900/70 text-slate-800 dark:text-slate-100'
                            }`}
                          >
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
                                    {msg.citations.map(cit => (
                                      <div key={`${cit.id}-${cit.index}`} className="rounded-lg bg-white dark:bg-slate-800 p-2 text-[10.5px]">
                                        <p className="font-semibold text-slate-800 dark:text-slate-200">
                                          [S{cit.index}] {cit.title}
                                          {cit.page != null ? ` (p.${cit.page})` : ''}
                                        </p>
                                        <p className="mt-0.5 text-slate-500 dark:text-slate-400 line-clamp-3">
                                          {cit.supportingPassage}
                                        </p>
                                      </div>
                                    ))}
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                          {!isUser && (
                            <button
                              type="button"
                              onClick={() => {
                                void navigator.clipboard.writeText(msg.content);
                                setCopiedMsgId(msg.id);
                                window.setTimeout(() => setCopiedMsgId(null), 1500);
                              }}
                              className="mt-1 inline-flex items-center gap-1 px-1 text-[10px] text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
                            >
                              {copiedMsgId === msg.id ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                              {copiedMsgId === msg.id ? 'Copied' : 'Copy'}
                            </button>
                          )}
                        </div>
                      );
                    })
                  )}
                  {chatLoading && (
                    <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                      <LoaderCircle className="h-3.5 w-3.5 animate-spin text-blue-600" />
                      Searching workspace passages & graph evidence...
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
                      placeholder={`Ask about papers in ${activeWorkspace.name}...`}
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
      </div>

      {/* ── MODAL: UPLOAD / ADD PAPERS TO WORKSPACE ── */}
      {isAddModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs"
          onClick={() => setIsAddModalOpen(false)}
        >
          <div
            className="w-full max-w-2xl max-h-[88vh] overflow-y-auto rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-[#0E172A] p-5 sm:p-6 shadow-2xl"
            onClick={e => e.stopPropagation()}
          >
            <div className="flex items-center justify-between pb-3 border-b border-slate-100 dark:border-slate-800">
              <div>
                <h2 className="text-base font-bold text-slate-900 dark:text-white">
                  Add or Upload Papers to &ldquo;{activeWorkspace.name}&rdquo;
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Upload local PDF/BibTeX files, import DOI/arXiv IDs, search OpenAlex, or attach saved library papers.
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

            {/* Modal Tabs */}
            <div className="mt-4 flex flex-wrap gap-1.5 border-b border-slate-100 dark:border-slate-800 pb-3">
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

            {/* TAB 1: UPLOAD FILE */}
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
                    {uploadFileName ? `Selected: ${uploadFileName}` : 'Drop a PDF, BibTeX (.bib), TXT, or Markdown file here'}
                  </p>
                  <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                    Or click to browse from your computer
                  </p>
                  <input
                    type="file"
                    accept=".pdf,.bib,.txt,.md"
                    className="hidden"
                    onChange={e => {
                      const file = e.target.files?.[0];
                      if (file) void processSelectedFile(file);
                    }}
                  />
                </label>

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
                  <button
                    type="button"
                    disabled={uploadBusy || !uploadTitle.trim()}
                    onClick={() => void handleUploadSubmit(false)}
                    className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-slate-200 dark:border-slate-700 px-3.5 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" /> Add to Workspace
                  </button>
                  {uploadIdentifier.trim() && (
                    <button
                      type="button"
                      disabled={uploadBusy || !uploadTitle.trim()}
                      onClick={() => void handleUploadSubmit(true)}
                      className="inline-flex h-9 items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 text-xs font-bold text-white hover:bg-blue-700 disabled:opacity-50"
                    >
                      {uploadBusy ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Database className="h-3.5 w-3.5" />}
                      Add & Index in Backend
                    </button>
                  )}
                </div>
              </div>
            )}

            {/* TAB 2: IMPORT BY IDENTIFIER */}
            {addTab === 'identifier' && (
              <form onSubmit={e => void handleImportByIdentifier(e)} className="mt-4 space-y-3">
                <p className="text-xs text-slate-600 dark:text-slate-300">
                  Enter an arXiv ID (e.g. <code className="rounded bg-slate-100 dark:bg-slate-800 px-1">1706.03762</code>), DOI (e.g. <code className="rounded bg-slate-100 dark:bg-slate-800 px-1">10.48550/arXiv.1706.03762</code>), or OpenAlex URL to fetch metadata, start Vector + Knowledge Graph indexing, and attach it to this workspace.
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
                    Import & Index
                  </button>
                </div>
                {identifierError && <p className="text-xs font-medium text-rose-600 dark:text-rose-400">{identifierError}</p>}
              </form>
            )}

            {/* TAB 3: SEARCH OPENALEX */}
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
                            Add & Index
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* TAB 4: SAVED LIBRARY */}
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
                        onClick={() => void addPaperToWorkspaceState(paper)}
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
