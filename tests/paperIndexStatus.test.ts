import assert from 'node:assert/strict';
import test from 'node:test';
import { isCurrentPaperStatusResponse, paperStatusPatch, resolvePaperIndexStatus } from '../src/context/paperIndexStatus.ts';
import type { Paper } from '../src/types.ts';
import type { IngestionStatus } from '../src/services/api.ts';

const paper = (patch: Partial<Paper> = {}): Paper => ({
  id: 'canonical-paper-id', title: 'Face Detection with the Faster R-CNN', authors: [], year: 2018,
  citations: 0, abstract: '', ...patch,
});
const status = (patch: Partial<IngestionStatus> = {}): IngestionStatus => ({
  paper_id: 'canonical-paper-id', canonical_paper_id: 'canonical-paper-id', status: 'ready',
  vector_ready: true, graph_ready: true, ...patch,
});

test('ready canonical status persists through global paper metadata and remount resolution', () => {
  const indexed = paper({ ...paperStatusPatch(status()) });
  assert.deepEqual(resolvePaperIndexStatus(indexed), {
    vectorReady: true, graphReady: true, failed: false, processing: false, action: 'none',
  });
});

test('a fresh current status replaces stale readiness and keeps vector and graph distinct', () => {
  const staleReadyPaper = paper({ vectorReady: true, graphReady: true, ingestionStatus: 'ready' });
  assert.deepEqual(resolvePaperIndexStatus(staleReadyPaper, status({
    status: 'indexing', processing_status: 'processing', vector_ready: false, graph_ready: true,
  })), {
    vectorReady: false, graphReady: true, failed: false, processing: true, action: 'none',
  });
  assert.equal(resolvePaperIndexStatus(staleReadyPaper, status({
    status: 'failed', processing_status: 'failed', vector_ready: false, graph_ready: false,
  })).action, 'retry');
});

test('unindexed and failed states do not inherit ready flags from paper metadata', () => {
  assert.equal(resolvePaperIndexStatus(paper({
    vectorReady: true, graphReady: true, ingestionStatus: 'failed', processingStatus: 'failed',
  })).vectorReady, false);
  assert.equal(resolvePaperIndexStatus(paper()).action, 'index');
  assert.equal(resolvePaperIndexStatus(paper(), status({
    status: 'downloading', processing_status: 'processing', vector_ready: false, graph_ready: false,
  })).action, 'none');
});

test('source aliases map to canonical paper IDs and preserve status payload fields', () => {
  const aliasResponse = status({ paper_id: 'https://doi.org/10.1000/example', canonical_paper_id: 'canonical-paper-id' });
  const patched = paper({ ...paperStatusPatch(aliasResponse) });
  assert.equal(aliasResponse.paper_id, 'https://doi.org/10.1000/example');
  assert.equal(aliasResponse.canonical_paper_id, patched.id);
  assert.equal(resolvePaperIndexStatus(patched).vectorReady, true);
  assert.equal(resolvePaperIndexStatus(patched).graphReady, true);
});

test('delayed status responses cannot replace a newer accepted status', () => {
  assert.equal(isCurrentPaperStatusResponse(4, 5, 2, 2, true), false);
  assert.equal(isCurrentPaperStatusResponse(5, 5, 1, 2, true), false);
  assert.equal(isCurrentPaperStatusResponse(5, 5, 2, 2, false), false);
  assert.equal(isCurrentPaperStatusResponse(5, 5, 2, 2, true), true);
});
