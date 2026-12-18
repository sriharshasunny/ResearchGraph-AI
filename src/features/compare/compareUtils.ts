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

export const isObviousImageAsset = (paper: { title?: string; url?: string; pdfUrl?: string }) =>
  /\.(?:eps|png|jpe?g|gif|svg|tiff?)(?:$|[?#])/i.test(`${paper.url || ''} ${paper.pdfUrl || ''} ${paper.title || ''}`);

export const escapeMarkdownCell = (value: string) => value.replace(/\|/g, '\\|');
