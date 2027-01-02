import { exactPaperIdentifier } from './paperIdentifier';
import type { Paper } from '../types';
import { supabase } from '../lib/supabase';
import { buildAuthorizedPdfPath, buildPrivateUploadFormData } from '../context/workspaceIsolation';

export { buildAuthorizedPdfPath, buildPrivateUploadFormData };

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
  best_oa_location?: {
    landing_page_url?: string | null;
    pdf_url?: string | null;
    source?: { display_name?: string | null } | null;
  } | null;
  locations?: Array<{
    landing_page_url?: string | null;
    pdf_url?: string | null;
    source?: { display_name?: string | null } | null;
  }> | null;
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

// Local Vite development uses a same-origin proxy so the hosted API remains
// reachable without requiring local CORS changes. Explicit env configuration
// takes precedence for developers running a local or alternate backend.
const backendBaseUrl = (
  import.meta.env.VITE_API_BASE_URL ||
  (import.meta.env.DEV ? '/backend' : 'https://researchgraph-ai-qdl5.onrender.com')
).replace(/\/$/, '');

export interface PdfSourceCandidate {
  url: string;
  provider: string;
  host: string;
  source_kind: 'direct_pdf' | 'repository_landing_page' | 'publisher_article_page' | 'metadata_only';
  label: string;
}

export interface RetrievalAttempt {
  provider: string;
  host: string;
  source_kind: string;
  attempt_number: number;
  http_status?: number | null;
  error_code?: string | null;
  duration_ms: number;
  recovered?: boolean;
}

export interface IngestionStatus {
  paper_id: string;
  canonical_paper_id?: string;
  status: 'discovered' | 'metadata_available' | 'downloading' | 'extracting' | 'indexing' | 'ready' | 'abstract_only' | 'failed';
  processing_status?: 'uploaded' | 'processing' | 'indexed' | 'failed';
  stage?: string;
  message?: string;
  error?: string;
  chunk_count?: number;
  vector_ready?: boolean;
  graph_ready?: boolean;
  full_text_ready?: boolean;
  indexed_scope?: 'full_text' | 'abstract_only' | 'none';
  updated_at?: string;
  retrieval_status?: string;
  retrieval_error_code?: string | null;
  retrieval_message?: string;
  recovered_from_alternate?: boolean;
  winning_provider?: string | null;
  winning_source_kind?: string | null;
  source_article_url?: string | null;
  repository_urls?: string[];
  pdf_candidates?: PdfSourceCandidate[];
  attempt_count?: number;
  attempts?: RetrievalAttempt[];
}

export interface PaperAssetSummary {
  id: string;
  paper_id: string;
  asset_kind: string;
  storage_bucket: string;
  storage_path: string;
  file_name: string;
  content_type: string;
  byte_size: number;
  checksum_sha256: string;
  version_number: number;
  processing_status: 'uploaded' | 'processing' | 'indexed' | 'failed';
  published_generation_id?: string | null;
  error_message?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface PrivatePdfUploadResponse {
  paper_id: string;
  workspace_id: string;
  folder_id?: string | null;
  paper: OwnedPaperSummary & {
    id: string;
    external_id?: string | null;
    internal_paper_id?: string;
    source?: string | null;
    processing_status?: 'uploaded' | 'processing' | 'indexed' | 'failed';
    asset_id?: string;
    metadata_status?: 'verified' | 'extracted_from_pdf' | 'needs_review';
    metadata_source?: string;
    needs_review?: boolean;
  };
  asset: PaperAssetSummary;
  duplicate_reused: boolean;
  processing_status: 'uploaded' | 'processing' | 'indexed' | 'failed';
  ingestion: IngestionStatus;
}

export interface RagCitation {
  index: number;
  source_id?: string;
  source_type?: 'abstract' | 'full_text' | 'metadata' | 'graph' | string;
  paper_id: string;
  title: string;
  authors?: string[];
  year?: number | null;
  venue?: string | null;
  doi?: string | null;
  doi_url?: string | null;
  url?: string | null;
  page?: number | null;
  section?: string | null;
  chunk_id: string;
  supporting_passage: string;
  access_type?: 'open_access_pdf' | 'private_upload' | 'abstract_only' | 'metadata_only' | string;
  score?: number | null;
}

export interface RagMetadata {
  retrieval_mode?: string;
  retrieved_count?: number;
  context_chars?: number;
  truncated_count?: number;
  dropped_count?: number;
  distinct_papers?: number;
  graph_partial?: boolean;
  llm_unavailable?: boolean;
  invalid_citations_rejected?: number[];
  invalid_source_refs?: string[];
}

export interface RagResponse {
  answer: string;
  answer_type: 'grounded_generation' | 'retrieval_only' | 'insufficient_context' | 'general_knowledge' | 'workspace_metadata';
  citations: RagCitation[];
  vector_evidence?: Array<{
    index: number;
    paper_id: string;
    title: string;
    chunk_id: string;
    page?: number | null;
    section?: string | null;
    access_type?: string;
    score?: number | null;
    supporting_passage: string;
  }>;
  graph_evidence: Array<{
    source_id?: string;
    source_type?: 'graph' | string;
    paper_id?: string;
    paper_title?: string;
    relation?: string;
    entity?: string;
    entity_type?: string;
    evidence?: string;
    chunk_id?: string;
    page?: number | null;
    section?: string | null;
    confidence?: number | null;
  }>;
  shared_entities?: SharedGraphConnection[];
  graph_connections?: Array<Record<string, unknown>>;
  graph_partial?: boolean;
  answer_plan?: {
    intent?: string;
    route_intent?: string;
    requested_information?: string[];
    response_style?: string;
    explanation_depth?: string;
    output_format?: string;
    selected_source_types?: string[];
    interpretation_mode?: string;
  };
  rag_metadata?: RagMetadata;
  scope_metadata?: { scope_mode: string; intent?: string; authorized_paper_count: number; retrieved_paper_count: number; graph_evidence_count: number; citations_count: number; covered_paper_count?: number };
}

export interface ResearchGraph {
  paper_id?: string;
  indexed: boolean;
  graph_consistent?: boolean;
  nodes: Array<{
    id: string;
    label: string;
    type: string;
    paperId?: string | null;
    sourceUrl?: string | null;
    shared?: boolean;
    aliases?: string[];
  }>;
  edges: Array<{
    id: string;
    source: string;
    target: string;
    relation: string;
    evidence?: string;
    chunkId?: string;
    confidence?: number;
    paperId?: string;
    page?: number | null;
    section?: string | null;
    extractionMethod?: string | null;
    generationId?: string;
  }>;
}

export interface GraphDiscoveryResponse {
  indexed: boolean;
  graph_consistent: boolean;
  paper_ids: string[];
  shared_entities: SharedGraphConnection[];
  graph_connections: Array<{
    paper_id?: string;
    paper_title?: string;
    relation: string;
    subject_id?: string;
    subject: string;
    subject_type: string;
    object_id?: string;
    object: string;
    object_type: string;
    evidence: string;
    chunk_id?: string | null;
    page?: number | null;
    section?: string | null;
    confidence?: number | null;
    extraction_method?: string | null;
  }>;
  multihop_paths: Array<{
    paper_id?: string;
    paper_title?: string;
    via_entity?: string;
    entity?: string;
    entity_type?: string;
    relation?: string;
    evidence?: string;
    chunk_id?: string | null;
    page?: number | null;
    section?: string | null;
    hop?: number;
  }>;
  research_capabilities: {
    methods: string[];
    models: string[];
    datasets: string[];
    algorithms: string[];
    tasks: string[];
    metrics: string[];
    findings: string[];
    concepts: string[];
    shared_entities: SharedGraphConnection[];
    per_paper_entities: Record<string, Record<string, string[]>>;
    preliminary_gap_candidates: Array<{
      kind: string;
      status: string;
      verified_global_gap: boolean;
      observation: string;
      covered_paper_ids: string[];
      uncovered_paper_ids: string[];
      verification_note: string;
    }>;
  };
}

export interface SharedGraphConnection {
  entity: string;
  entity_type: string;
  paper_ids: string[];
  paper_titles: string[];
  relations: string[];
  evidences: string[];
}

export interface WorkflowContradiction {
  status: 'potential_contradiction' | 'different_experimental_conditions' | 'not_directly_comparable' | 'insufficient_evidence';
  paper_a_id: string;
  paper_a_title: string;
  paper_a_claim: string;
  paper_b_id: string;
  paper_b_title: string;
  paper_b_claim: string;
  paper_a_citation?: string | null;
  paper_b_citation?: string | null;
  comparable: boolean;
  shared_datasets: string[];
  explanation: string;
  citation_ids?: string[];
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
    source_type?: string | null;
    access_type?: string | null;
    doi?: string | null;
    source_url?: string | null;
    abstract: string;
    abstract_provenance?: { page?: number; section?: string; source?: string } | null;
    vector_ready: boolean;
    graph_consistent: boolean;
  }>;
  matrix: Record<string, Record<string, string>>;
  cell_citations?: Record<string, Record<string, number[]>>;
  synthesis?: {
    recommendation?: string;
    key_conflicts?: string;
    connections_narrative?: string;
  } | null;
  synthesis_status?: 'not_requested' | 'complete' | 'unavailable' | 'failed';
  contradictions?: WorkflowContradiction[];
  summary: {
    recommendation: string;
    key_conflicts: string;
    connections_narrative: string;
  };
  shared_connections: SharedGraphConnection[];
  shared_technical_connections?: SharedGraphConnection[];
  shared_concepts?: SharedGraphConnection[];
  connections_graph: ResearchGraph;
  citations: RagCitation[];
  graph_evidence: Array<Record<string, unknown>>;
}

export interface LiteratureReviewTheme {
  name: string;
  theme_type: string;
  summary: string;
  paper_ids: string[];
  citation_indices: number[];
  entities: string[];
}

export interface LiteratureReviewGap {
  label: string;
  gap_type: string;
  title: string;
  description: string;
  paper_ids: string[];
  citation_indices: number[];
  scope_note: string;
}

export interface LiteratureReviewSectionResponse {
  title: string;
  content: string;
  citation_indices?: number[];
}

export interface LiteratureReviewResponse {
  answer_type: 'grounded_generation' | 'retrieval_only' | 'insufficient_context';
  topic: string;
  scope?: string;
  structure?: string;
  citation_style?: string;
  paper_ids?: string[];
  sections: LiteratureReviewSectionResponse[];
  themes?: LiteratureReviewTheme[];
  gaps?: LiteratureReviewGap[];
  citations: RagCitation[];
  shared_connections: SharedGraphConnection[];
  graph_consistent?: boolean;
  inconsistent_graph_paper_ids?: string[];
  corpus_boundary_disclaimer?: string;
}

export interface WorkspaceSummary {
  id: string;
  name: string;
  description: string;
  color?: string;
  pinned?: boolean;
  notes?: string;
  preferences?: Record<string, unknown>;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface WorkspaceFolderSummary {
  id: string;
  workspace_id: string;
  name: string;
  is_default: boolean;
  sort_order: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface WorkspacePaperStateSummary {
  workspace_id: string;
  paper_id: string;
  folder_id: string | null;
  reading_status: 'to_read' | 'reading' | 'completed';
  notes: string;
  added_at?: string | null;
  updated_at?: string | null;
}

export interface WorkspaceMilestoneSummary {
  id: string;
  workspace_id: string;
  title: string;
  description: string;
  target_date?: string | null;
  completed: boolean;
  completed_at?: string | null;
  sort_order: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface WorkspaceChatSessionSummary {
  id: string;
  workspace_id: string;
  title: string;
  scope_mode: 'workspace' | 'folder' | 'selected';
  scoped_paper_ids: string[];
  pinned: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface WorkspaceChatMessageSummary {
  id: string;
  session_id: string;
  workspace_id: string;
  role: 'user' | 'assistant';
  content: string;
  answer_type?: 'grounded_generation' | 'retrieval_only' | 'insufficient_context' | 'general_knowledge' | 'workspace_metadata' | 'error' | null;
  citations: RagCitation[];
  related_concepts: string[];
  scoped_paper_ids: string[];
  created_at?: string | null;
}

export interface ResearchChatSession {
  id: string; title: string; scope_mode: 'workspace' | 'library' | 'selected' | 'general';
  workspace_id?: string | null; scoped_paper_ids: string[]; pinned: boolean; created_at: string; updated_at: string;
}
export interface ResearchChatMessage {
  id: string; session_id: string; role: 'user' | 'assistant'; content: string; answer_type?: string | null;
  citations: RagCitation[]; graph_evidence: Array<Record<string, unknown>>; related_concepts: string[];
  scoped_paper_ids: string[]; created_at: string;
}
export interface ResearchActivityEvent {
  id: string; event_type: string; category: string; title: string; description?: string | null;
  entity_type?: string | null; entity_id?: string | null; workspace_id?: string | null; session_id?: string | null;
  paper_id?: string | null; status?: string | null; metadata: Record<string, unknown>; created_at: string;
}

export interface WorkspaceOrganizerBundle {
  workspace: WorkspaceSummary;
  folders: WorkspaceFolderSummary[];
  paper_states: WorkspacePaperStateSummary[];
  milestones: WorkspaceMilestoneSummary[];
  chat_sessions: WorkspaceChatSessionSummary[];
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
  metadata_status?: 'verified' | 'extracted_from_pdf' | 'needs_review';
  metadata_source?: string;
  needs_review?: boolean;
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
  if (init?.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  let response: Response;
  try {
    response = await fetch(`${backendBaseUrl}${path}`, { ...init, headers });
  } catch (cause) {
    if (init?.signal?.aborted) throw cause;
    throw new Error('Could not reach the ResearchGraph API. The service may be waking up or temporarily unavailable. Try again shortly.');
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => {
    if (response.ok) throw new Error('The research service returned an unreadable response.');
    return {};
  }) as { detail?: string };
  if (response.status === 401) {
    throw new Error('Your sign-in session is invalid or expired. Please sign in again.');
  }
  if (!response.ok) throw new Error(data.detail || `Research request failed (${response.status}).`);
  return data as T;
};

export const ingestPaper = (
  paperId: string,
  options?: { preferredSourceUrl?: string; signal?: AbortSignal },
) => backendRequest<IngestionStatus>('/api/papers/ingest', {
  method: 'POST',
  body: JSON.stringify({
    paper_id: paperId,
    ...(options?.preferredSourceUrl ? { preferred_source_url: options.preferredSourceUrl } : {}),
  }),
  signal: options?.signal,
});

export const getPaperIngestionStatus = (paperId: string) => backendRequest<IngestionStatus>(`/api/paper-status?paper_id=${encodeURIComponent(paperId)}`);

export const getPaperDetails = async (paperId: string, signal?: AbortSignal): Promise<Paper> => {
  const data = await backendRequest<{
    id: string;
    title: string;
    authors: Array<string | { name: string }>;
    abstract?: string;
    abstract_provenance?: Paper['abstractProvenance'];
    year?: number;
    doi?: string;
    venue?: string;
    source?: string;
    source_url?: string;
    pdf_url?: string;
    open_access?: boolean;
    vector_ready?: boolean;
    graph_ready?: boolean;
    ingestion_status?: string;
    graph_diagnostics?: Record<string, unknown>;
    metadata_status?: 'verified' | 'extracted_from_pdf' | 'needs_review';
    metadata_source?: string;
    needs_review?: boolean;
    access_type?: Paper['accessType'];
  }>(`/api/paper?id=${encodeURIComponent(paperId)}`, { signal });
  return {
    id: data.id,
    title: data.title,
    authors: data.authors.map(author => typeof author === 'string' ? author : author.name),
    year: data.year || 0,
    citations: 0,
    citationCountAvailable: false,
    abstract: data.abstract || '',
    abstractProvenance: data.abstract_provenance,
    venue: data.venue,
    doi: data.doi,
    source: data.source,
    url: data.source_url,
    pdfUrl: data.pdf_url,
    openAccess: data.open_access,
    accessType: data.access_type,
    vectorReady: data.vector_ready,
    graphReady: data.graph_ready,
    ingestionStatus: data.ingestion_status,
    graphDiagnostics: data.graph_diagnostics,
    metadataStatus: data.metadata_status,
    metadataSource: data.metadata_source,
    needsReview: data.needs_review,
  };
};

const privateAiHeaders = (consented: boolean) =>
  consented ? { 'X-ResearchGraph-Private-AI-Consent': 'allow-once' } : undefined;

export const askResearchQuestion = (
  question: string,
  paperIds: string[],
  signal?: AbortSignal,
  workspaceId?: string,
  scopeMode?: 'workspace' | 'folder' | 'library' | 'selected' | 'general',
  folderId?: string | null,
  allowPrivateAi = false,
) => backendRequest<RagResponse>('/api/rag/query', {
  method: 'POST',
  body: JSON.stringify({ question, allow_private_ai: allowPrivateAi, paper_ids: paperIds, ...(workspaceId ? { workspace_id: workspaceId } : {}), ...(scopeMode ? { scope_mode: scopeMode } : {}), ...(scopeMode === 'folder' ? { folder_id: folderId ?? null } : {}) }),
  signal,
});

export const listResearchSessions = (signal?: AbortSignal) => backendRequest<{ sessions: ResearchChatSession[] }>('/api/research/sessions', { signal });
export const createResearchSession = (input: Partial<ResearchChatSession>) => backendRequest<ResearchChatSession>('/api/research/sessions', { method: 'POST', body: JSON.stringify(input) });
export const updateResearchSession = (id: string, input: Partial<ResearchChatSession>) => backendRequest<ResearchChatSession>(`/api/research/sessions/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(input) });
export const deleteResearchSession = (id: string) => backendRequest<void>(`/api/research/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' });
export const listResearchMessages = (id: string, signal?: AbortSignal) => backendRequest<{ messages: ResearchChatMessage[] }>(`/api/research/sessions/${encodeURIComponent(id)}/messages`, { signal });
export const appendResearchMessage = (id: string, input: Partial<ResearchChatMessage>) => backendRequest<ResearchChatMessage>(`/api/research/sessions/${encodeURIComponent(id)}/messages`, { method: 'POST', body: JSON.stringify(input) });
export const askResearchSession = (id: string, question: string, signal?: AbortSignal, allowPrivateAi = false) => backendRequest<{
  session: ResearchChatSession; user_message: ResearchChatMessage; assistant_message: ResearchChatMessage; response: RagResponse;
}>(`/api/research/sessions/${encodeURIComponent(id)}/ask`, { method: 'POST', body: JSON.stringify({ question, allow_private_ai: allowPrivateAi }), signal });
export interface AiSettings {
  models: string[];
  preference: import('../features/ai/modelSettings').AiPreference;
  configured: boolean;
  health: import('../features/ai/modelSettings').AiHealth | null;
}

export const getAiSettings = (signal?: AbortSignal) =>
  backendRequest<AiSettings>('/api/ai/settings', { signal, cache: 'no-store' });

export const patchAiSettings = (preference: AiSettings['preference'], signal?: AbortSignal) =>
  backendRequest<AiSettings>('/api/ai/settings', {
    method: 'PATCH',
    body: JSON.stringify(preference),
    signal,
  });

export const getAiHealth = (signal?: AbortSignal) =>
  backendRequest<Pick<AiSettings, 'health'>>('/api/ai/health', { signal, cache: 'no-store' });

export interface ResearcherProfile {
  owner_id: string;
  full_name: string;
  role_title: string;
  affiliation: string;
  bio: string;
  orcid: string;
  scholar_url: string;
  visibility: 'public' | 'private';
  research_fields: string[];
  persisted: boolean;
  updated_at: string | null;
}

export const getResearcherProfile = (signal?: AbortSignal) =>
  backendRequest<ResearcherProfile>('/api/profile', { signal });

export const saveResearcherProfile = (input: {
  full_name: string;
  role_title: string;
  affiliation: string;
  bio: string;
  orcid: string;
  scholar_url: string;
  visibility: 'public' | 'private';
  research_fields: string[];
}) =>
  backendRequest<ResearcherProfile>('/api/profile', {
    method: 'PATCH',
    body: JSON.stringify(input),
  });

export interface ResearchActivitySummary {
  total_activities: number;
  filtered_activities: number;
  paper_count: number;
  workspace_count: number;
  session_count: number;
  by_category: Record<string, number>;
}

export const listActivityEvents = (params: { limit?: number; cursor?: string; category?: string; search?: string; from?: string; to?: string } = {}, signal?: AbortSignal) => {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => { if (value) query.set(key, String(value)); });
  return backendRequest<{ events: ResearchActivityEvent[]; next_cursor: string | null; has_more: boolean }>(`/api/activity/events?${query}`, { signal });
};
export const getActivitySummary = (params: { category?: string; search?: string; from?: string; to?: string } = {}, signal?: AbortSignal) => {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => { if (value) query.set(key, String(value)); });
  return backendRequest<ResearchActivitySummary>(`/api/activity/summary?${query}`, { signal });
};
export const backfillActivityHistory = () => backendRequest<{ created: Record<string, number>; total_created: number }>('/api/activity/backfill', { method: 'POST' });
export const deleteActivityEvent = (id: string) => backendRequest<void>(`/api/activity/events/${encodeURIComponent(id)}`, { method: 'DELETE' });
export const clearActivityEvents = () => backendRequest<void>('/api/activity/events', { method: 'DELETE' });
export const recordActivityEvent = (input: {
  event_type: 'paper_opened' | 'paper_search_performed' | 'graph_opened' | 'graph_search_performed' | 'graph_exploration_performed' | 'literature_review_exported';
  title: string;
  description?: string;
  paper_id?: string;
  workspace_id?: string;
  session_id?: string;
  metadata?: Record<string, unknown>;
  idempotency_key?: string;
}) => backendRequest<{ id?: string }>('/api/activity/events', { method: 'POST', body: JSON.stringify(input) });

export const comparePapers = (
  paperIds: string[],
  options: { workspaceId?: string; focusQuestion?: string; includeSynthesis?: boolean; allowPrivateAi?: boolean } = {},
  signal?: AbortSignal,
) => backendRequest<CompareResponse>('/api/compare', {
  method: 'POST',
  body: JSON.stringify({
    paper_ids: paperIds,
    allow_private_ai: options.allowPrivateAi === true,
    ...(options.workspaceId ? { workspace_id: options.workspaceId } : {}),
    ...(options.focusQuestion ? { focus_question: options.focusQuestion } : {}),
    ...(options.includeSynthesis !== undefined ? { include_synthesis: options.includeSynthesis } : {}),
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
    allowPrivateAi?: boolean;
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
    allow_private_ai: params.allowPrivateAi === true,
  }),
  signal,
});

export const listOwnedPapers = (signal?: AbortSignal) => backendRequest<{ papers: OwnedPaperSummary[] }>('/api/papers', { signal });
export const listWorkspaces = (signal?: AbortSignal) => backendRequest<{ workspaces: WorkspaceSummary[] }>('/api/workspaces', { signal });
export const createWorkspace = (
  name: string,
  description = '',
  options: { color?: string; pinned?: boolean; notes?: string; preferences?: Record<string, unknown> } = {},
) =>
  backendRequest<WorkspaceSummary>('/api/workspaces', {
    method: 'POST',
    body: JSON.stringify({ name, description, ...options }),
  });
export const updateWorkspace = (
  workspaceId: string,
  patch: {
    name?: string;
    description?: string;
    color?: string;
    pinned?: boolean;
    notes?: string;
    preferences?: Record<string, unknown>;
  },
) =>
  backendRequest<WorkspaceSummary>(`/api/workspaces/${encodeURIComponent(workspaceId)}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  });
export const deleteWorkspace = (workspaceId: string) =>
  backendRequest<{ id: string; deleted: boolean }>(`/api/workspaces/${encodeURIComponent(workspaceId)}`, {
    method: 'DELETE',
  });
export const getWorkspaceOrganizer = (workspaceId: string, signal?: AbortSignal) =>
  backendRequest<WorkspaceOrganizerBundle>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/organizer`,
    { signal },
  );

export const listWorkspaceFolders = (workspaceId: string, signal?: AbortSignal) =>
  backendRequest<{ workspace_id: string; folders: WorkspaceFolderSummary[] }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/folders`,
    { signal },
  );
export const createWorkspaceFolder = (workspaceId: string, name: string) =>
  backendRequest<WorkspaceFolderSummary>(`/api/workspaces/${encodeURIComponent(workspaceId)}/folders`, {
    method: 'POST',
    body: JSON.stringify({ name }),
  });
export const renameWorkspaceFolder = (workspaceId: string, folderId: string, name: string) =>
  backendRequest<WorkspaceFolderSummary>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/folders/${encodeURIComponent(folderId)}`,
    { method: 'PATCH', body: JSON.stringify({ name }) },
  );
export const deleteWorkspaceFolder = (workspaceId: string, folderId: string) =>
  backendRequest<{ workspace_id: string; folder_id: string; deleted: boolean }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/folders/${encodeURIComponent(folderId)}`,
    { method: 'DELETE' },
  );

export const listWorkspacePaperIds = (workspaceId: string, signal?: AbortSignal) =>
  backendRequest<{ workspace_id: string; paper_ids: string[] }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/papers`,
    { signal },
  );
export const addPaperToWorkspace = (
  workspaceId: string,
  paperId: string,
  options: { folder_id?: string | null; reading_status?: 'to_read' | 'reading' | 'completed' } = {},
) =>
  backendRequest<{ workspace_id: string; paper_id: string }>(`/api/workspaces/${encodeURIComponent(workspaceId)}/papers`, {
    method: 'POST',
    body: JSON.stringify({ paper_id: paperId, ...options }),
  });
export const updateWorkspacePaperState = (
  workspaceId: string,
  paperId: string,
  patch: {
    folder_id?: string | null;
    clear_folder?: boolean;
    reading_status?: 'to_read' | 'reading' | 'completed';
    notes?: string;
  },
) =>
  backendRequest<WorkspacePaperStateSummary>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/papers/${encodeURIComponent(paperId)}`,
    { method: 'PATCH', body: JSON.stringify(patch) },
  );
export const removePaperFromWorkspace = (workspaceId: string, paperId: string) =>
  backendRequest<{ workspace_id: string; paper_id: string; removed: boolean }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/papers/${encodeURIComponent(paperId)}`,
    { method: 'DELETE' },
  );

export const listWorkspaceMilestones = (workspaceId: string, signal?: AbortSignal) =>
  backendRequest<{ workspace_id: string; milestones: WorkspaceMilestoneSummary[] }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/milestones`,
    { signal },
  );
export const createWorkspaceMilestone = (
  workspaceId: string,
  payload: { title: string; description?: string; target_date?: string | null },
) =>
  backendRequest<WorkspaceMilestoneSummary>(`/api/workspaces/${encodeURIComponent(workspaceId)}/milestones`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
export const updateWorkspaceMilestone = (
  workspaceId: string,
  milestoneId: string,
  patch: {
    title?: string;
    description?: string;
    target_date?: string | null;
    clear_target_date?: boolean;
    completed?: boolean;
  },
) =>
  backendRequest<WorkspaceMilestoneSummary>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/milestones/${encodeURIComponent(milestoneId)}`,
    { method: 'PATCH', body: JSON.stringify(patch) },
  );
export const deleteWorkspaceMilestone = (workspaceId: string, milestoneId: string) =>
  backendRequest<{ workspace_id: string; milestone_id: string; deleted: boolean }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/milestones/${encodeURIComponent(milestoneId)}`,
    { method: 'DELETE' },
  );

export const listWorkspaceChatSessions = (workspaceId: string, signal?: AbortSignal) =>
  backendRequest<{ workspace_id: string; sessions: WorkspaceChatSessionSummary[] }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/chat/sessions`,
    { signal },
  );
export const createWorkspaceChatSession = (
  workspaceId: string,
  payload: { title?: string; scope_mode?: 'workspace' | 'folder' | 'selected'; scoped_paper_ids?: string[] } = {},
) =>
  backendRequest<WorkspaceChatSessionSummary>(`/api/workspaces/${encodeURIComponent(workspaceId)}/chat/sessions`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
export const updateWorkspaceChatSession = (
  workspaceId: string,
  sessionId: string,
  patch: { title?: string; pinned?: boolean; scope_mode?: 'workspace' | 'folder' | 'selected'; scoped_paper_ids?: string[] },
) =>
  backendRequest<WorkspaceChatSessionSummary>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/chat/sessions/${encodeURIComponent(sessionId)}`,
    { method: 'PATCH', body: JSON.stringify(patch) },
  );
export const deleteWorkspaceChatSession = (workspaceId: string, sessionId: string) =>
  backendRequest<{ workspace_id: string; session_id: string; deleted: boolean }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/chat/sessions/${encodeURIComponent(sessionId)}`,
    { method: 'DELETE' },
  );
export const listWorkspaceChatMessages = (workspaceId: string, sessionId: string, signal?: AbortSignal) =>
  backendRequest<{ workspace_id: string; session_id: string; messages: WorkspaceChatMessageSummary[] }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
    { signal },
  );
export const appendWorkspaceChatMessage = (
  workspaceId: string,
  sessionId: string,
  payload: {
    role: 'user' | 'assistant';
    content: string;
    answer_type?: 'grounded_generation' | 'retrieval_only' | 'insufficient_context' | 'general_knowledge' | 'workspace_metadata' | 'error' | null;
    citations?: RagCitation[];
    related_concepts?: string[];
    scoped_paper_ids?: string[];
  },
) =>
  backendRequest<WorkspaceChatMessageSummary>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
    { method: 'POST', body: JSON.stringify(payload) },
  );

export const uploadWorkspacePaperPdf = async (
  workspaceId: string,
  formData: FormData,
  options: { allowPrivateAi?: boolean; onProgress?: (percent: number) => void; signal?: AbortSignal } = {},
): Promise<PrivatePdfUploadResponse> => {
  if (!backendBaseUrl) {
    throw new Error('Research backend is not configured. Set VITE_API_BASE_URL to your FastAPI service URL.');
  }
  const { data: sessionData, error: sessionError } = await supabase.auth.getSession();
  const accessToken = sessionData.session?.access_token;
  if (sessionError || !accessToken) {
    throw new Error('Please sign in to upload private research PDFs.');
  }

  return new Promise<PrivatePdfUploadResponse>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${backendBaseUrl}/api/workspaces/${encodeURIComponent(workspaceId)}/papers/upload`);
    xhr.setRequestHeader('Accept', 'application/json');
    if (options.allowPrivateAi) xhr.setRequestHeader('X-ResearchGraph-Private-AI-Consent', 'allow-once');
    xhr.setRequestHeader('Authorization', `Bearer ${accessToken}`);
    // Do NOT set Content-Type manually so browser adds multipart/form-data boundary.

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        options.onProgress?.(Math.min(100, Math.round((event.loaded / event.total) * 100)));
      }
    };

    const onAbort = () => {
      xhr.abort();
      reject(new Error('Upload aborted.'));
    };
    if (options.signal) {
      if (options.signal.aborted) {
        onAbort();
        return;
      }
      options.signal.addEventListener('abort', onAbort, { once: true });
    }

    xhr.onload = () => {
      if (options.signal) options.signal.removeEventListener('abort', onAbort);
      let parsed: { detail?: string } = {};
      try {
        parsed = JSON.parse(xhr.responseText || '{}') as { detail?: string };
      } catch {
        parsed = {};
      }
      if (xhr.status === 401) {
        reject(new Error('Your sign-in session is invalid or expired. Please sign in again.'));
        return;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(parsed as unknown as PrivatePdfUploadResponse);
        return;
      }
      reject(new Error(parsed.detail || `PDF upload failed (${xhr.status}).`));
    };

    xhr.onerror = () => {
      if (options.signal) options.signal.removeEventListener('abort', onAbort);
      reject(new Error('Research backend is unavailable during upload. Check your connection and try again.'));
    };

    xhr.send(formData);
  });
};

export const retryWorkspacePaperIngestion = (workspaceId: string, paperId: string, allowPrivateAi = false) =>
  backendRequest<{
    paper_id: string;
    asset: PaperAssetSummary;
    processing_status: 'uploaded' | 'processing' | 'indexed' | 'failed';
    ingestion: IngestionStatus;
  }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/papers/${encodeURIComponent(paperId)}/retry`,
    { method: 'POST', headers: privateAiHeaders(allowPrivateAi) },
  );

export interface MetadataRepairSnapshot {
  title?: string | null;
  authors?: string[];
  year?: number | null;
  venue?: string | null;
  abstract?: string | null;
  doi?: string | null;
  metadata_status?: 'verified' | 'extracted_from_pdf' | 'needs_review' | null;
  metadata_source?: string | null;
}

export interface MetadataRepairResponse {
  paper_id: string;
  doi?: string | null;
  old: MetadataRepairSnapshot;
  proposed: MetadataRepairSnapshot;
  changed_fields: string[];
  should_update: boolean;
  applied: boolean;
  dry_run: boolean;
  metadata_status: 'verified' | 'extracted_from_pdf' | 'needs_review';
  metadata_source: string;
  needs_review: boolean;
  conflict_detected: boolean;
  reason: string;
  repaired_at?: string;
  paper?: OwnedPaperSummary & {
    metadata_status?: 'verified' | 'extracted_from_pdf' | 'needs_review';
    metadata_source?: string;
    needs_review?: boolean;
  };
}

export interface WorkspaceMetadataRepairBatchResponse {
  workspace_id: string;
  dry_run: boolean;
  total_papers: number;
  changes_proposed: number;
  updated_count: number;
  needs_review_count: number;
  results: MetadataRepairResponse[];
}

export const repairWorkspacePaperMetadata = (
  workspaceId: string,
  paperId: string,
  options: { dryRun?: boolean } = {},
) =>
  backendRequest<MetadataRepairResponse>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/papers/${encodeURIComponent(paperId)}/repair-metadata`,
    { method: 'POST', body: JSON.stringify({ dry_run: Boolean(options.dryRun) }) },
  );

export const repairWorkspaceMetadataBatch = (
  workspaceId: string,
  options: { dryRun?: boolean } = { dryRun: true },
) =>
  backendRequest<WorkspaceMetadataRepairBatchResponse>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/repair-metadata`,
    { method: 'POST', body: JSON.stringify({ dry_run: options.dryRun !== false }) },
  );

export const deleteWorkspacePaperAsset = (workspaceId: string, paperId: string, assetId: string) =>
  backendRequest<{ deleted: boolean; asset_id: string; paper_id: string; index_purged: boolean; remaining_assets: number }>(
    `/api/workspaces/${encodeURIComponent(workspaceId)}/papers/${encodeURIComponent(paperId)}/assets/${encodeURIComponent(assetId)}`,
    { method: 'DELETE' },
  );

export const getWorkspacePaperAsset = (workspaceId: string, paperId: string, signal?: AbortSignal) =>
  backendRequest<{
    asset: PaperAssetSummary;
    processing_status: 'uploaded' | 'processing' | 'indexed' | 'failed';
    ingestion?: IngestionStatus | null;
  }>(`/api/workspaces/${encodeURIComponent(workspaceId)}/papers/${encodeURIComponent(paperId)}/asset`, { signal });

export const fetchAuthorizedPdfBlob = async (
  paperId: string,
  options: { workspaceId?: string; disposition?: 'inline' | 'attachment'; signal?: AbortSignal } = {},
): Promise<Blob> => {
  if (!backendBaseUrl) {
    throw new Error('Research backend is not configured. Set VITE_API_BASE_URL to your FastAPI service URL.');
  }
  const { data: sessionData, error: sessionError } = await supabase.auth.getSession();
  const accessToken = sessionData.session?.access_token;
  if (sessionError || !accessToken) {
    throw new Error('Please sign in to access private PDFs.');
  }
  const path = buildAuthorizedPdfPath(paperId, options);
  const response = await fetch(`${backendBaseUrl}${path}`, {
    method: 'GET',
    headers: {
      Accept: 'application/pdf',
      Authorization: `Bearer ${accessToken}`,
    },
    signal: options.signal,
  });
  if (response.status === 401) {
    throw new Error('Your sign-in session is invalid or expired. Please sign in again.');
  }
  if (!response.ok) {
    const err = await response.json().catch(() => ({})) as { detail?: string };
    throw new Error(err.detail || `Could not retrieve private PDF (${response.status}).`);
  }
  return response.blob();
};

export interface PaperChunkSummary {
  id?: string;
  chunk_id?: string;
  chunk_index?: number;
  page?: number | null;
  section?: string | null;
  text: string;
  metadata?: { chunk_index?: number; page?: number | null; section?: string | null };
}

export const getPaperChunks = (paperId: string, limit = 25) =>
  backendRequest<{ paper_id: string; chunks: PaperChunkSummary[] }>(
    `/api/papers/${encodeURIComponent(paperId)}/chunks?limit=${encodeURIComponent(String(limit))}`,
  );

export interface PaperSummaryResponse {
  paper_id: string;
  mode: 'simple' | 'expert';
  answer_type: 'grounded_generation' | 'retrieval_only' | 'insufficient_context';
  summary: string;
  key_findings: string[];
  methodology: string;
  results_metrics: string;
  limitations: string;
  citations: RagCitation[];
  rag_metadata: { retrieved_count: number; invalid_citations_rejected: number[] };
}

export const generatePaperSummary = (paperId: string, mode: 'simple' | 'expert' = 'simple', allowPrivateAi = false) =>
  backendRequest<PaperSummaryResponse>(`/api/papers/${encodeURIComponent(paperId)}/summary`, {
    method: 'POST',
    body: JSON.stringify({ mode, allow_private_ai: allowPrivateAi }),
  });

export interface GraphRebuildResponse {
  paper_id: string;
  status: string;
  vector_generation_id?: string | null;
  graph_generation_id?: string | null;
  entity_count: number;
  relationship_count: number;
  graph_diagnostics?: Record<string, unknown>;
  message: string;
}

export const rebuildPaperGraph = (paperId: string, allowPrivateAi = false) =>
  backendRequest<GraphRebuildResponse>(`/api/papers/${encodeURIComponent(paperId)}/graph/rebuild`, {
    method: 'POST',
    headers: privateAiHeaders(allowPrivateAi),
  });

export type WorkflowType =
  | 'literature_review'
  | 'paper_comparison'
  | 'research_gap_analysis'
  | 'research_question_analysis'
  | 'methodology_discovery'
  | 'dataset_discovery'
  | 'model_analysis';

export interface WorkflowGapCandidate {
  gap_id: string;
  title: string;
  description: string;
  gap_status:
    | 'author_reported_open_problem'
    | 'corpus_observed_underexplored_combination'
    | 'cross_domain_research_hypothesis'
    | 'requires_external_literature_validation'
    | 'insufficient_corpus_evidence';
  verified_global_novelty: boolean;
  supporting_papers: string[];
  supporting_passages: string[];
  citation_ids: string[];
  related_entities: string[];
  observed_corpus_coverage: string;
  reason_to_investigate: string;
  alternative_explanations: string;
  evidence_strength: 'strong' | 'moderate' | 'limited' | 'insufficient';
  recommended_searches: string[];
}

export interface GroundedClaimItem {
  claim_id: string;
  text: string;
  category: string;
  citation_ids: string[];
  supporting_source_count: number;
  evidence_strength: 'strong' | 'moderate' | 'limited' | 'unverified';
}

export interface ResearchWorkflowResponse {
  workflow_type: WorkflowType;
  status: 'completed' | 'partial' | 'insufficient_evidence' | 'failed';
  question: string;
  authorized_scope: { workspace_id?: string | null; paper_ids: string[] };
  scope_coverage: {
    selected_paper_count: number;
    contributing_paper_count: number;
    contributing_paper_ids: string[];
    missing_evidence_paper_ids: string[];
    vector_ready_count: number;
    graph_consistent_count: number;
    inconsistent_graph_paper_ids: string[];
    evidence_item_count: number;
  };
  sections: Array<{ title: string; content: string; citation_ids: string[] }>;
  key_findings: string[];
  claims: GroundedClaimItem[];
  comparison?: CompareResponse | null;
  contradictions: WorkflowContradiction[];
  gap_candidates: WorkflowGapCandidate[];
  discovery?: GraphDiscoveryResponse | null;
  question_analysis?: {
    identified_concepts: string[];
    directly_supported_answers: string;
    reasonable_interpretations: string;
    insufficiently_supported_areas: string[];
  } | null;
  follow_up_questions: string[];
  evidence_ledger?: Array<Record<string, unknown>>;
  citations: RagCitation[];
  limitations: string[];
  retrieval_metadata: Record<string, unknown>;
  model_metadata: Record<string, unknown>;
  workflow_execution_id?: string | null;
  deliverable_id?: string | null;
}

export interface WorkflowDeliverableItem {
  id: string;
  owner_id: string;
  workspace_id?: string | null;
  workflow_type: WorkflowType;
  title: string;
  question: string;
  status: 'completed' | 'partial' | 'insufficient_evidence' | 'failed';
  scoped_paper_ids: string[];
  output_payload: Record<string, unknown>;
  citations: RagCitation[];
  workflow_execution_id?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export const runResearchWorkflow = (
  payload: {
    workflow_type: WorkflowType;
    question?: string;
    workspace_id?: string;
    paper_ids?: string[];
    focus_areas?: string[];
    allow_external_gap_ranking?: boolean;
    detail_level?: 'concise' | 'standard' | 'comprehensive';
    save_deliverable?: boolean;
    deliverable_title?: string;
  },
  signal?: AbortSignal,
) =>
  backendRequest<ResearchWorkflowResponse>('/api/workflows/run', {
    method: 'POST',
    body: JSON.stringify(payload),
    signal,
  });

export const saveWorkflowDeliverable = (payload: {
  workflow_type: WorkflowType;
  title: string;
  question?: string;
  status?: 'completed' | 'partial' | 'insufficient_evidence' | 'failed';
  workspace_id?: string;
  paper_ids?: string[];
  output_payload: Record<string, unknown>;
  citations?: RagCitation[];
  workflow_execution_id?: string | null;
}) =>
  backendRequest<WorkflowDeliverableItem>('/api/workflows/deliverables', {
    method: 'POST',
    body: JSON.stringify(payload),
  });

export const listWorkflowDeliverables = (workspaceId?: string, workflowType?: WorkflowType) => {
  const params = new URLSearchParams();
  if (workspaceId) params.set('workspace_id', workspaceId);
  if (workflowType) params.set('workflow_type', workflowType);
  const qs = params.toString();
  return backendRequest<{ deliverables: WorkflowDeliverableItem[] }>(
    qs ? `/api/workflows/deliverables?${qs}` : '/api/workflows/deliverables',
  );
};

export const getWorkflowDeliverable = (deliverableId: string) =>
  backendRequest<WorkflowDeliverableItem>(`/api/workflows/deliverables/${encodeURIComponent(deliverableId)}`);

export const deleteWorkflowDeliverable = (deliverableId: string) =>
  backendRequest<{ deleted: boolean; id: string }>(`/api/workflows/deliverables/${encodeURIComponent(deliverableId)}`, {
    method: 'DELETE',
  });

export const getPaperGraph = (paperId: string) => backendRequest<ResearchGraph>(`/api/graph/paper?paper_id=${encodeURIComponent(paperId)}`);
export const getResearchGraph = (workspaceId?: string, limit = 500) =>
  backendRequest<ResearchGraph>(
    workspaceId
      ? `/api/graph?workspace_id=${encodeURIComponent(workspaceId)}&limit=${encodeURIComponent(String(limit))}`
      : `/api/graph?limit=${encodeURIComponent(String(limit))}`,
  );

export const searchGraph = (query: string, workspaceId?: string, entityType?: string) => {
  const params = new URLSearchParams({ q: query });
  if (workspaceId) params.set('workspace_id', workspaceId);
  if (entityType && entityType !== 'All') params.set('entity_type', entityType);
  return backendRequest<{ results: ResearchGraph['nodes'] }>(`/api/graph/search?${params.toString()}`);
};

export const discoverGraphInsights = (options?: {
  workspaceId?: string;
  paperIds?: string[];
  query?: string;
  entityType?: string;
  relationType?: string;
  maxHops?: number;
}) => {
  const params = new URLSearchParams();
  if (options?.workspaceId) params.set('workspace_id', options.workspaceId);
  if (options?.paperIds && options.paperIds.length > 0) params.set('paper_ids', options.paperIds.join(','));
  if (options?.query) params.set('q', options.query);
  if (options?.entityType && options.entityType !== 'All') params.set('entity_type', options.entityType);
  if (options?.relationType) params.set('relation_type', options.relationType);
  if (options?.maxHops) params.set('max_hops', String(options.maxHops));
  const qs = params.toString();
  return backendRequest<GraphDiscoveryResponse>(qs ? `/api/graph/discover?${qs}` : '/api/graph/discover');
};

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

const isLikelyDirectPdfUrl = (url: string | undefined): boolean => {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    const host = parsed.hostname.toLowerCase();
    const path = parsed.pathname.toLowerCase();
    if (host.endsWith('arxiv.org') && path.startsWith('/pdf/')) return true;
    return path.endsWith('.pdf') || path.includes('/pdf/') || path.endsWith('/pdf');
  } catch {
    return false;
  }
};

const toPaper = (work: OpenAlexWork): Paper => {
  const doi = work.doi?.replace(/^https?:\/\/doi\.org\//i, '');
  const url = academicUrl(work.primary_location?.landing_page_url)
    || academicUrl(work.best_oa_location?.landing_page_url)
    || academicUrl(work.open_access?.oa_url)
    || academicUrl(work.id);
  const altPdf = (work.locations || [])
    .map(loc => academicUrl(loc.pdf_url))
    .find((candidate): candidate is string => Boolean(candidate));
  const oaUrl = academicUrl(work.open_access?.oa_url);
  // Keep pdfUrl strictly for direct PDF URLs; never treat an HTML landing page as a downloadable PDF.
  const pdfUrl = academicUrl(work.best_oa_location?.pdf_url)
    || academicUrl(work.primary_location?.pdf_url)
    || altPdf
    || (isLikelyDirectPdfUrl(oaUrl) ? oaUrl : undefined);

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

  const identifier = exactPaperIdentifier(trimmedQuery);
  if (identifier) {
    const paper = await getPaperDetails(identifier, signal);
    const matches = (!options.year || Number(options.year) === paper.year) && (!options.openAccessOnly || paper.openAccess);
    return { papers: matches && (options.page || 1) === 1 ? [paper] : [], totalCount: matches ? 1 : 0 };
  }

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
