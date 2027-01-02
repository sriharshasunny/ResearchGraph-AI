import type { RagCitation, ResearchWorkflowResponse } from '../../services/api';

// A citation number identifies one passage, not a paper or an array position.
export function gapCitations(result: Pick<ResearchWorkflowResponse, 'citations' | 'authorized_scope'> | null) {
  const map = new Map<string, RagCitation>();
  const seen = new Set<string>();
  const allowed = new Set(result?.authorized_scope?.paper_ids);
  for (const citation of result?.citations ?? []) {
    const key = `S${citation.index}`;
    if (seen.has(key)) {
      map.delete(key);
      continue;
    }
    seen.add(key);
    if (Number.isInteger(citation.index) && citation.index > 0 && allowed.has(citation.paper_id)
      && citation.chunk_id?.trim() && citation.supporting_passage?.trim()) map.set(key, citation);
  }
  return map;
}
