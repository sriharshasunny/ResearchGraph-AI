import type { Paper } from '../types';
import { supabase } from '../lib/supabase';

interface OpenAlexWork {
  id: string;
  title?: string | null;
  authorships?: Array<{ author?: { display_name?: string | null } }>;
  publication_year?: number | null;
  cited_by_count?: number | null;
  abstract_inverted_index?: Record<string, number[]> | null;
  doi?: string | null;
  primary_location?: {
    landing_page_url?: string | null;
    pdf_url?: string | null;
    source?: { display_name?: string | null } | null;
  } | null;
  best_oa_location?: { pdf_url?: string | null } | null;
  open_access?: { is_oa?: boolean | null; oa_url?: string | null } | null;
}

export interface PaperSearchOptions {
  year?: number;
  openAccessOnly?: boolean;
  sort?: 'relevance' | 'newest' | 'citations';
  page?: number;
}

export interface PaperSearchResult {
  papers: Paper[];
  totalCount?: number;
}

const backendBaseUrl = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

export interface IngestionStatus {
  paper_id: string;
  canonical_paper_id?: string;
  status: 'discovered' | 'metadata_available' | 'downloading' | 'extracting' | 'indexing' | 'ready' | 'abstract_only' | 'failed';
  stage?: string;
  message?: string;
  error?: string;
  chunk_count?: number;
  vector_ready?: boolean;
  graph_ready?: boolean;
  updated_at?: string;
}

export interface RagCitation {
  index: number;
  paper_id: string;
  title: string;
  doi?: string | null;
  url?: string | null;
  page?: number | null;
  section?: string | null;
  chunk_id: string;
  supporting_passage: string;
}

export interface RagResponse {
  answer: string;
  answer_type: 'grounded_generation' | 'retrieval_only' | 'insufficient_context';
  citations: RagCitation[];
  graph_evidence: Array<{ paper_id?: string; paper_title?: string; relation?: string; entity?: string; entity_type?: string; evidence?: string; page?: number }>;
}

export interface ResearchGraph {
  paper_id?: string;
  indexed: boolean;
  graph_consistent?: boolean;
  nodes: Array<{ id: string; label: string; type: string; paperId?: string | null; sourceUrl?: string | null; shared?: boolean }>;
  edges: Array<{ id: string; source: string; target: string; relation: string; evidence?: string; chunkId?: string; confidence?: number; paperId?: string; page?: number }>;
}

export interface SharedGraphConnection {
  entity: string;
  entity_type: string;
  paper_ids: string[];
  paper_titles: string[];
  relations: string[];
  evidences: string[];
}

export interface CompareResponse {
  answer_type: 'grounded_generation' | 'retrieval_only' | 'insufficient_context';
  paper_ids: string[];
  papers: Array<{
    paper_id: string;
    title: string;
    authors: string[];
    year?: number | null;
    venue?: string | null;
    doi?: string | null;
    source_url?: string | null;
    abstract: string;
    vector_ready: boolean;
    graph_consistent: boolean;
  }>;
  matrix: Record<string, Record<string, string>>;
  summary: {
    recommendation: string;
    key_conflicts: string;
    connections_narrative: string;
  };
  shared_connections: SharedGraphConnection[];
  connections_graph: ResearchGraph;
  citations: RagCitation[];
  graph_evidence: Array<Record<string, unknown>>;
}

export interface LiteratureReviewResponse {
  answer_type: 'grounded_generation' | 'retrieval_only' | 'insufficient_context';
  topic: string;
  sections: Array<{ title: string; content: string }>;
  citations: RagCitation[];
  shared_connections: SharedGraphConnection[];
}

export interface WorkspaceSummary {
  id: string;
  name: string;
  description: string;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface OwnedPaperSummary {
  id: string;
  external_id?: string | null;
  title: string;
  authors: Array<string | { name: string }>;
  year?: number | null;
  venue?: string | null;
  abstract: string;
  doi?: string | null;
  source_url?: string | null;
  pdf_url?: string | null;
  open_access?: boolean | null;
  access_type?: string;
  ingestion_status?: string;
  vector_ready?: boolean;
  graph_ready?: boolean;
}

const backendRequest = async <T,>(path: string, init?: RequestInit): Promise<T> => {
  if (!backendBaseUrl) throw new Error('Research backend is not configured. Set VITE_API_BASE_URL to your FastAPI service URL.');

  // Supabase manages session refresh; use its current access token for every
  // user-scoped FastAPI request. Do not accept a caller-supplied auth header.
  const { data: sessionData, error: sessionError } = await supabase.auth.getSession();
  const accessToken = sessionData.session?.access_token;
  if (sessionError || !accessToken) {
    throw new Error('Please sign in to access your research workspace.');
  }

  const headers = new Headers(init?.headers);
  headers.set('Accept', 'application/json');
  headers.set('Authorization', `Bearer ${accessToken}`);
  if (init?.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  let response: Response;
  try {
    response = await fetch(`${backendBaseUrl}${path}`, { ...init, headers });
  } catch {
    throw new Error('Research backend is unavailable. Set VITE_API_BASE_URL to the deployed FastAPI service.');
  }
  const data = await response.json().catch(() => ({})) as { detail?: string };
  if (response.status === 401) {
    throw new Error('Your sign-in session is invalid or expired. Please sign in again.');
  }
  if (!response.ok) throw new Error(data.detail || `Research request failed (${response.status}).`);
  return data as T;
};

export const ingestPaper = (paperId: string) => backendRequest<IngestionStatus>('/api/papers/ingest', {
  method: 'POST', body: JSON.stringify({ paper_id: paperId }),
});

export const getPaperIngestionStatus = (paperId: string) => backendRequest<IngestionStatus>(`/api/paper-status?paper_id=${encodeURIComponent(paperId)}`);

export const getPaperDetails = async (paperId: string): Promise<Paper> => {
  const data = await backendRequest<{ id: string; title: string; authors: Array<string | { name: string }>; abstract?: string; year?: number; doi?: string; venue?: string; source?: string; source_url?: string; pdf_url?: string; open_access?: boolean }>(`/api/paper?id=${encodeURIComponent(paperId)}`);
  return {
    id: data.id,
    title: data.title,
    authors: data.authors.map(author => typeof author === 'string' ? author : author.name),
    year: data.year || 0,
    citations: 0,
    citationCountAvailable: false,
    abstract: data.abstract || 'Abstract not available.',
    venue: data.venue,
    doi: data.doi,
    source: data.source,
    url: data.source_url,
    pdfUrl: data.pdf_url,
    openAccess: data.open_access,
  };
};

export const askResearchQuestion = (
  question: string,
  paperIds: string[],
  signal?: AbortSignal,
  workspaceId?: string,
) => backendRequest<RagResponse>('/api/rag/query', {
  method: 'POST',
  body: JSON.stringify({ question, paper_ids: paperIds, ...(workspaceId ? { workspace_id: workspaceId } : {}) }),
  signal,
});

export const comparePapers = (
  paperIds: string[],
  options: { workspaceId?: string; focusQuestion?: string } = {},
  signal?: AbortSignal,
) => backendRequest<CompareResponse>('/api/compare', {
  method: 'POST',
  body: JSON.stringify({
    paper_ids: paperIds,
    ...(options.workspaceId ? { workspace_id: options.workspaceId } : {}),
    ...(options.focusQuestion ? { focus_question: options.focusQuestion } : {}),
  }),
  signal,
});

export const generateLiteratureReview = (
  params: {
    paperIds: string[];
    workspaceId?: string;
    topic: string;
    scope: string;
    structure: string;
    citationStyle: string;
  },
  signal?: AbortSignal,
) => backendRequest<LiteratureReviewResponse>('/api/literature-review', {
  method: 'POST',
  body: JSON.stringify({
    paper_ids: params.paperIds,
    ...(params.workspaceId ? { workspace_id: params.workspaceId } : {}),
    topic: params.topic,
    scope: params.scope,
    structure: params.structure,
    citation_style: params.citationStyle,
  }),
  signal,
});

export const listOwnedPapers = () => backendRequest<{ papers: OwnedPaperSummary[] }>('/api/papers');
export const listWorkspaces = () => backendRequest<{ workspaces: WorkspaceSummary[] }>('/api/workspaces');
export const createWorkspace = (name: string, description = '') => backendRequest<WorkspaceSummary>('/api/workspaces', {
  method: 'POST',
  body: JSON.stringify({ name, description }),
});
export const listWorkspacePaperIds = (workspaceId: string) =>
  backendRequest<{ workspace_id: string; paper_ids: string[] }>(`/api/workspaces/${encodeURIComponent(workspaceId)}/papers`);
export const addPaperToWorkspace = (workspaceId: string, paperId: string) =>
  backendRequest<{ workspace_id: string; paper_id: string }>(`/api/workspaces/${encodeURIComponent(workspaceId)}/papers`, {
    method: 'POST',
    body: JSON.stringify({ paper_id: paperId }),
  });
export const removePaperFromWorkspace = (workspaceId: string, paperId: string) =>
  backendRequest<{ workspace_id: string; paper_id: string; removed: boolean }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/papers/${encodeURIComponent(paperId)}`,
    { method: 'DELETE' },
  );

export interface PaperChunkSummary {
  id?: string;
  chunk_index?: number;
  page?: number | null;
  section?: string | null;
  text: string;
}

export const getPaperChunks = (paperId: string, limit = 25) =>
  backendRequest<{ paper_id: string; chunks: PaperChunkSummary[] }>(
    `/api/papers/${encodeURIComponent(paperId)}/chunks?limit=${encodeURIComponent(String(limit))}`,
  );

export const getPaperGraph = (paperId: string) => backendRequest<ResearchGraph>(`/api/graph/paper?paper_id=${encodeURIComponent(paperId)}`);
export const getResearchGraph = (workspaceId?: string) =>
  backendRequest<ResearchGraph>(workspaceId ? `/api/graph?workspace_id=${encodeURIComponent(workspaceId)}` : '/api/graph');

export const searchGraph = (query: string, workspaceId?: string) =>
  backendRequest<{ results: ResearchGraph['nodes'] }>(
    workspaceId
      ? `/api/graph/search?q=${encodeURIComponent(query)}&workspace_id=${encodeURIComponent(workspaceId)}`
      : `/api/graph/search?q=${encodeURIComponent(query)}`,
  );

const restoreAbstract = (invertedIndex?: Record<string, number[]> | null) => {
  if (!invertedIndex) return 'Abstract not available.';

  const entries = Object.entries(invertedIndex).flatMap(([word, positions]) =>
    positions.map(position => [position, word] as const)
  );
  if (entries.length === 0) return 'Abstract not available.';

  const words: string[] = [];
  for (const [position, word] of entries) words[position] = word;
  return words.filter(Boolean).join(' ') || 'Abstract not available.';
};

const academicUrl = (value?: string | null) => {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.toString() : undefined;
  } catch {
    return undefined;
  }
};

const toPaper = (work: OpenAlexWork): Paper => {
  const doi = work.doi?.replace(/^https?:\/\/doi\.org\//i, '');
  const url = academicUrl(work.primary_location?.landing_page_url) || academicUrl(work.id);
  const pdfUrl = academicUrl(work.primary_location?.pdf_url)
    || academicUrl(work.best_oa_location?.pdf_url)
    || academicUrl(work.open_access?.oa_url);

  return {
    id: work.id,
    title: work.title || 'Untitled paper',
    authors: (work.authorships || [])
      .map(authorship => authorship.author?.display_name)
      .filter((author): author is string => Boolean(author)),
    year: work.publication_year || 0,
    citations: work.cited_by_count ?? 0,
    abstract: restoreAbstract(work.abstract_inverted_index),
    venue: work.primary_location?.source?.display_name || undefined,
    doi,
    url,
    pdfUrl,
    source: 'OpenAlex',
    openAccess: Boolean(work.open_access?.is_oa),
    citationCountAvailable: work.cited_by_count !== null && work.cited_by_count !== undefined,
    bibtex: undefined,
  };
};

export const searchPapers = async (query: string, options: PaperSearchOptions = {}, signal?: AbortSignal): Promise<PaperSearchResult> => {
  const trimmedQuery = query.trim();
  if (!trimmedQuery) return { papers: [], totalCount: 0 };

  const url = new URL('https://api.openalex.org/works');
  url.searchParams.set('search', trimmedQuery);
  url.searchParams.set('per-page', '25');
  url.searchParams.set('page', String(Math.max(1, options.page || 1)));
  const sort = options.sort === 'newest'
    ? 'publication_date:desc'
    : options.sort === 'citations'
      ? 'cited_by_count:desc'
      : 'relevance_score:desc';
  url.searchParams.set('sort', sort);
  const filters: string[] = [];
  if (options.year) filters.push(`publication_year:${options.year}`);
  if (options.openAccessOnly) filters.push('open_access.is_oa:true');
  if (filters.length) url.searchParams.set('filter', filters.join(','));
  url.searchParams.set('select', 'id,title,authorships,publication_year,cited_by_count,abstract_inverted_index,doi,primary_location,best_oa_location,open_access');

  const response = await fetch(url, { signal, headers: { Accept: 'application/json' } });
  if (!response.ok) {
    throw new Error(`Paper search failed (${response.status}). Please try again.`);
  }

  const data = await response.json() as { meta?: { count?: number }; results?: OpenAlexWork[] };
  return { papers: (data.results || []).map(toPaper), totalCount: data.meta?.count };
};
