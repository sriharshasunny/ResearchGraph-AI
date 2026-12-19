export interface Paper {
  id: string;
  title: string;
  authors: string[];
  year: number;
  citations: number;
  abstract: string;
  abstractProvenance?: { page?: number; section?: string; source?: string };
  venue?: string;
  doi?: string;
  url?: string;
  pdfUrl?: string;
  source?: string;
  openAccess?: boolean;
  citationCountAvailable?: boolean;
  field?: string;
  tldr?: string;
  keyFindings?: string[];
  bibtex?: string;
  vectorReady?: boolean;
  graphReady?: boolean;
  ingestionStatus?: string;
  graphDiagnostics?: Record<string, unknown>;
  accessType?: 'open_access_pdf' | 'private_upload' | 'abstract_only' | 'metadata_only' | 'unknown';
  processingStatus?: 'uploaded' | 'processing' | 'indexed' | 'failed';
  assetId?: string;
  localUpload?: boolean;
  localFileName?: string;
  extractedTextPreview?: string;
  metadataStatus?: 'verified' | 'extracted_from_pdf' | 'needs_review';
  metadataSource?: string;
  needsReview?: boolean;
}

export type WorkspaceColor = 'blue' | 'violet' | 'emerald' | 'amber' | 'rose' | 'cyan';

export interface WorkspaceFolderItem {
  id: string;
  workspaceId: string;
  name: string;
  isDefault: boolean;
  sortOrder: number;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface ProjectTaskItem {
  id: string;
  label: string;
  description?: string;
  targetDate?: string | null;
  done: boolean;
  completedAt?: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface WorkspaceChatSessionItem {
  id: string;
  workspaceId: string;
  title: string;
  scopeMode: 'workspace' | 'folder' | 'selected';
  scopedPaperIds: string[];
  pinned: boolean;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface WorkspaceItem {
  id: string;
  name: string;
  description: string;
  paperIds: string[];
  isBackendSynced: boolean;
  createdAt?: string | null;
  updatedAt?: string | null;
  pinned?: boolean;
  color?: WorkspaceColor;
  folders?: string[];
  folderItems?: WorkspaceFolderItem[];
  paperFolders?: Record<string, string>;
  paperReadingStatuses?: Record<string, 'to_read' | 'reading' | 'completed'>;
  paperNotesMap?: Record<string, string>;
  tasks?: ProjectTaskItem[];
  notes?: string;
  preferences?: Record<string, unknown>;
}

export interface ChatMessage {
  id: string;
  sender: 'user' | 'assistant';
  content: string;
  timestamp: string;
  citations?: {
    id: string;
    index: number;
    sourceId?: string;
    sourceType?: 'abstract' | 'full_text' | 'metadata' | 'graph' | string;
    title: string;
    paperId?: string;
    chunkId?: string;
    url?: string;
    doi?: string;
    doiUrl?: string;
    page?: number | null;
    section?: string | null;
    supportingPassage?: string;
    accessType?: string;
    score?: number | null;
  }[];
  answerType?: 'grounded_generation' | 'retrieval_only' | 'insufficient_context' | 'general_knowledge' | 'workspace_metadata' | 'error';
  graphPartial?: boolean;
  graphEvidence?: Array<{ paper_id?: string; paper_title?: string; relation?: string; entity?: string; entity_type?: string; evidence?: string; chunk_id?: string; page?: number | null; section?: string | null; confidence?: number | null }>;
  ragMetadata?: {
    retrievalMode?: string;
    retrievedCount?: number;
    distinctPapers?: number;
    graphPartial?: boolean;
    llmUnavailable?: boolean;
    invalidCitationsRejected?: number[];
  };
  retryQuestion?: string;
  papers?: Paper[];
  codeSnippet?: { language: string; code: string };
  table?: { headers: string[]; rows: string[][] };
  relatedConcepts?: string[];
}

export type PageType = 'dashboard' | 'workspace' | 'search' | 'graph' | 'chat' | 'details' | 'papers' | 'saved' | 'compare' | 'literature' | 'gaps' | 'history';
