export interface Paper {
  id: string;
  title: string;
  authors: string[];
  year: number;
  citations: number;
  abstract: string;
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
  localUpload?: boolean;
  localFileName?: string;
  extractedTextPreview?: string;
}

export interface WorkspaceItem {
  id: string;
  name: string;
  description: string;
  paperIds: string[];
  isBackendSynced: boolean;
  createdAt?: string | null;
  updatedAt?: string | null;
}

export interface ChatMessage {
  id: string;
  sender: 'user' | 'assistant';
  content: string;
  timestamp: string;
  citations?: { id: string; index: number; title: string; url?: string; doi?: string; page?: number | null; section?: string | null; supportingPassage?: string }[];
  answerType?: 'grounded_generation' | 'retrieval_only' | 'insufficient_context' | 'error';
  papers?: Paper[];
  codeSnippet?: { language: string; code: string };
  table?: { headers: string[]; rows: string[][] };
  relatedConcepts?: string[];
}

export type PageType = 'dashboard' | 'workspace' | 'search' | 'graph' | 'chat' | 'details' | 'papers' | 'saved' | 'compare' | 'literature' | 'gaps' | 'history';
