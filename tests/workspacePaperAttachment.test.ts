import assert from 'node:assert/strict';
import test from 'node:test';
import { persistWorkspacePaperAttachment } from '../src/context/workspacePaperAttachment.ts';

const paper = { id: 'https://openalex.org/W123', title: 'Search result' } as never;
const canonicalId = '11111111-1111-4111-8111-111111111111';

test('cloud paper attachment resolves external IDs, then persists the canonical relationship', async () => {
  const calls: string[][] = [];
  const result = await persistWorkspacePaperAttachment(paper, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', null, {
    ingest: async id => { calls.push(['ingest', id]); return { canonical_paper_id: canonicalId }; },
    attach: async (workspace, id) => { calls.push(['attach', workspace, id]); },
  });
  assert.equal(result.id, canonicalId);
  assert.deepEqual(calls, [['ingest', paper.id], ['attach', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', canonicalId]]);
});

test('failed cloud attachment does not resolve as persisted', async () => {
  await assert.rejects(persistWorkspacePaperAttachment(paper, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', null, {
    ingest: async () => ({ canonical_paper_id: canonicalId }),
    attach: async () => { throw new Error('relationship write failed'); },
  }), /relationship write failed/);
});

test('browser-only uploads cannot be falsely added to a cloud workspace', async () => {
  await assert.rejects(persistWorkspacePaperAttachment({ ...paper, id: 'upload-local-1' }, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', null, {
    ingest: async () => { throw new Error('must not ingest'); },
    attach: async () => { throw new Error('must not attach'); },
  }), /browser-only upload/);
});
