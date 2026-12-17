import type { Paper } from '../types';

const CANONICAL_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

type IngestionResult = { paper_id?: string; canonical_paper_id?: string };

/** Persist a cloud attachment using an owner-authorized canonical paper UUID. */
export async function persistWorkspacePaperAttachment(
  paper: Paper,
  workspaceId: string,
  folderId: string | null,
  actions: {
    ingest: (paperId: string) => Promise<IngestionResult>;
    attach: (workspaceId: string, paperId: string, folderId: string | null) => Promise<unknown>;
  },
): Promise<Paper> {
  let canonicalPaper = paper;
  if (!CANONICAL_UUID.test(paper.id)) {
    if (paper.id.startsWith('upload-')) {
      throw new Error('This browser-only upload cannot be attached to a cloud workspace. Upload or import it into the cloud workspace first.');
    }
    const resolved = await actions.ingest(paper.id);
    const canonicalId = resolved.canonical_paper_id || resolved.paper_id;
    if (!canonicalId || !CANONICAL_UUID.test(canonicalId)) {
      throw new Error('The server did not return a canonical paper ID, so this paper was not added to the cloud workspace.');
    }
    canonicalPaper = { ...paper, id: canonicalId };
  }

  await actions.attach(workspaceId, canonicalPaper.id, folderId);
  return canonicalPaper;
}
