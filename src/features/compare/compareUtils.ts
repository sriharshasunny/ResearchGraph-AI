import type { RagCitation } from '../../services/api';

export const COMPARISON_ASPECTS = [
  { key: 'publication', label: 'Publication information', group: 'Overview' },
  { key: 'problem', label: 'Research problem', group: 'Overview' },
  { key: 'objective', label: 'Objective', group: 'Overview' },
  { key: 'main_contribution', label: 'Main contributions', group: 'Overview' },
  { key: 'strengths', label: 'Strengths', group: 'Overview' },
  { key: 'method', label: 'Proposed methodology', group: 'Methodology' },
  { key: 'architecture', label: 'Model / architecture', group: 'Methodology' },
  { key: 'algorithms', label: 'Algorithms', group: 'Methodology' },
  { key: 'dataset', label: 'Datasets', group: 'Data & Training' },
  { key: 'training', label: 'Training procedures', group: 'Data & Training' },
  { key: 'metrics', label: 'Evaluation metrics', group: 'Results' },
  { key: 'results', label: 'Experimental results', group: 'Results' },
  { key: 'baselines', label: 'Baselines', group: 'Results' },
  { key: 'limitations', label: 'Limitations', group: 'Limitations' },
  { key: 'future_work', label: 'Future work', group: 'Limitations' },
  { key: 'reproducibility', label: 'Reproducibility', group: 'Limitations' },
] as const;

export type ComparisonAspect = (typeof COMPARISON_ASPECTS)[number];

export const DUPLICATE_SELECTION_MESSAGE = 'This paper is already selected. Choose a different research paper.';
export const BACKEND_DUPLICATE_MESSAGE = 'The same research paper was selected more than once. Please choose two different papers.';
export const SELECT_ONE_MORE_MESSAGE = 'Select one more unique paper to compare.';

export interface PaperIdentityLike {
  id: string;
  doi?: string | null;
  url?: string | null;
  pdfUrl?: string | null;
  title?: string;
}

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DOI_BODY_REGEX = /^10\.\d{4,9}\/\S+$/i;

export const normalizeDoiIdentifier = (raw?: string | null): string | null => {
  if (!raw || typeof raw !== 'string') return null;
  let value = raw.trim();
  if (!value) return null;
  value = value.replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, '');
  value = value.replace(/^doi:\s*/i, '');
  value = value.trim().toLowerCase();
  if (!DOI_BODY_REGEX.test(value)) return null;
  return value;
};

export const normalizeArxivIdentifier = (raw?: string | null): string | null => {
  if (!raw || typeof raw !== 'string') return null;
  let value = raw.trim();
  if (!value) return null;
  value = value.replace(/^https?:\/\/arxiv\.org\/(?:abs|pdf)\//i, '');
  value = value.replace(/^arxiv:\s*/i, '');
  value = value.replace(/\.pdf$/i, '');
  value = value.split(/[?#]/, 1)[0].trim().toLowerCase();
  value = value.replace(/v\d+$/i, '');
  if (!/^(?:\d{4}\.\d{4,5}|[a-z-]+\/\d{7})$/i.test(value)) return null;
  return value;
};

export const normalizeOpenAlexIdentifier = (raw?: string | null): string | null => {
  if (!raw || typeof raw !== 'string') return null;
  let value = raw.trim();
  if (!value) return null;
  value = value.replace(/^https?:\/\/openalex\.org\//i, '');
  value = value.replace(/^openalex:\s*/i, '');
  value = value.split(/[?#]/, 1)[0].trim().toUpperCase();
  if (!/^W\d+$/.test(value)) return null;
  return value;
};

/**
 * Return all reliable normalized identity keys for a paper record.
 * Never uses title alone as a definitive identity.
 */
export const getPaperIdentityKeys = (paper: PaperIdentityLike): string[] => {
  const keys: string[] = [];
  const add = (key: string | null) => {
    if (key && !keys.includes(key)) keys.push(key);
  };

  const rawId = typeof paper.id === 'string' ? paper.id.trim() : '';
  if (UUID_REGEX.test(rawId)) {
    add(`uuid:${rawId.toLowerCase()}`);
  }

  for (const candidate of [paper.doi, rawId, paper.url]) {
    const doi = normalizeDoiIdentifier(candidate);
    if (doi) add(`doi:${doi}`);
  }

  for (const candidate of [rawId, paper.url, paper.pdfUrl]) {
    const arxiv = normalizeArxivIdentifier(candidate);
    if (arxiv) add(`arxiv:${arxiv}`);
  }

  for (const candidate of [rawId, paper.url]) {
    const openalex = normalizeOpenAlexIdentifier(candidate);
    if (openalex) add(`openalex:${openalex}`);
  }

  if (keys.length === 0 && rawId) {
    add(`raw:${rawId.toLowerCase()}`);
  }

  return keys;
};

export const getPrimaryPaperIdentity = (paper: PaperIdentityLike): string => {
  const keys = getPaperIdentityKeys(paper);
  const priority = ['uuid:', 'doi:', 'arxiv:', 'openalex:', 'raw:'];
  for (const prefix of priority) {
    const found = keys.find(key => key.startsWith(prefix));
    if (found) return found;
  }
  return paper.id.trim().toLowerCase();
};

export const areSamePaper = (a: PaperIdentityLike, b: PaperIdentityLike): boolean => {
  const rawA = a.id.trim().toLowerCase();
  const rawB = b.id.trim().toLowerCase();
  if (rawA && rawA === rawB) return true;
  const keysA = new Set(getPaperIdentityKeys(a));
  return getPaperIdentityKeys(b).some(key => keysA.has(key));
};

export const deduplicateComparisonPapers = <T extends PaperIdentityLike>(
  papers: T[],
): { unique: T[]; duplicateCount: number } => {
  const seenKeys = new Set<string>();
  const seenRawIds = new Set<string>();
  const unique: T[] = [];
  let duplicateCount = 0;

  for (const paper of papers) {
    const rawId = paper.id.trim().toLowerCase();
    const keys = getPaperIdentityKeys(paper);
    const isDuplicate =
      (rawId && seenRawIds.has(rawId)) || keys.some(key => seenKeys.has(key));

    if (isDuplicate) {
      duplicateCount += 1;
      continue;
    }

    if (rawId) seenRawIds.add(rawId);
    for (const key of keys) seenKeys.add(key);
    unique.push(paper);
  }

  return { unique, duplicateCount };
};

export const hasDuplicatePaperIdentities = (papers: PaperIdentityLike[]): boolean =>
  deduplicateComparisonPapers(papers).duplicateCount > 0;

export const getInitialComparisonSelection = <T extends PaperIdentityLike>(
  workspacePapers: T[],
  allPapers: T[],
): string[] => {
  const eligibleWorkspace = deduplicateComparisonPapers(
    workspacePapers.filter(paper => !isObviousImageAsset(paper)),
  ).unique;
  if (eligibleWorkspace.length >= 2) {
    return eligibleWorkspace.slice(0, 3).map(paper => paper.id);
  }
  const eligibleAll = deduplicateComparisonPapers(
    allPapers.filter(paper => !isObviousImageAsset(paper)),
  ).unique;
  return eligibleAll.slice(0, Math.min(3, eligibleAll.length)).map(paper => paper.id);
};

export const resolveExplicitComparisonSelection = <T extends PaperIdentityLike>(
  comparisonPaperIds: string[],
  allPapers: T[],
): { papers: T[]; duplicateCount: number } => {
  const byId = new Map(allPapers.map(paper => [paper.id, paper]));
  const ordered: T[] = [];
  for (const id of comparisonPaperIds) {
    const found = byId.get(id);
    if (found && !isObviousImageAsset(found)) {
      ordered.push(found);
    }
  }
  const { unique, duplicateCount } = deduplicateComparisonPapers(ordered);
  return { papers: unique.slice(0, 10), duplicateCount };
};

export const formatCompareApiError = (error: unknown): string => {
  const message = error instanceof Error ? error.message : String(error || '');
  if (
    /selected more than once|duplicate paper|already selected|409/i.test(message)
  ) {
    return BACKEND_DUPLICATE_MESSAGE;
  }
  return message || 'Comparison evidence could not be loaded.';
};

export const buildComparisonCacheKey = (
  userId: string | null | undefined,
  workspaceId: string,
  paperIds: string[],
  focusQuestion: string,
) => JSON.stringify([userId || 'anonymous', workspaceId, paperIds, focusQuestion.trim()]);

export const citationsForPaper = (citations: RagCitation[], paperId: string, indices: number[]) => {
  const wanted = new Set(indices);
  return citations.filter(citation => citation.paper_id === paperId && wanted.has(citation.index));
};

export const isObviousImageAsset = (paper: { title?: string | null; url?: string | null; pdfUrl?: string | null }) =>
  /\.(?:eps|png|jpe?g|gif|svg|tiff?)(?:$|[?#])/i.test(`${paper.url || ''} ${paper.pdfUrl || ''} ${paper.title || ''}`);

export const escapeMarkdownCell = (value: string) => value.replace(/\|/g, '\\|');
