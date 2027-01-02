import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function readRepoFile(relPath: string): string {
  return fs.readFileSync(path.join(REPO_ROOT, relPath), 'utf8');
}

test('HistoryPage lists saved workflow deliverables with loading, empty, error, and viewer states', () => {
  const src = readRepoFile('src/features/history/HistoryPage.tsx');
  assert.equal(src.includes('<main'), false, 'HistoryPage must not nest <main> inside App shell <main>');
  assert.ok(src.includes('listWorkflowDeliverables'));
  assert.ok(src.includes('getWorkflowDeliverable'));
  assert.ok(src.includes('deleteWorkflowDeliverable'));
  assert.ok(src.includes('No saved workflow deliverables yet'));
  assert.ok(src.includes('Loading saved workflow results'));
  assert.ok(src.includes('Execution ID:'));
  assert.ok(src.includes('Summary only — full result not saved'));
  assert.ok(src.includes('researchgraph.openDeliverableId'));
  assert.ok(src.includes("setActivePage('gaps')"));
  assert.ok(
    src.includes("event.event_type === 'research_gap_analysis_completed'"),
    'Workflow summary events without saved deliverables must not redirect to Workspace',
  );
});

test('ResearchGapsPage persists completed runs, prevents duplicate saves, and reopens deliverables from History', () => {
  const src = readRepoFile('src/features/gaps/ResearchGapsPage.tsx');
  assert.ok(src.includes('save_deliverable: Boolean(backendWsId)'));
  assert.ok(src.includes('workflow_execution_id: workflowResult.workflow_execution_id'));
  assert.ok(src.includes('isSavingDeliverable || Boolean(workflowResult.deliverable_id)'));
  assert.ok(src.includes('getWorkflowDeliverable'));
  assert.ok(src.includes('researchgraph.openDeliverableId'));
  assert.ok(src.includes("setActivePage('history')"));
  assert.ok(src.includes('Saved deliverables unavailable:'));
});

test('api.ts exposes workflow_execution_id on workflow responses and deliverable APIs', () => {
  const src = readRepoFile('src/services/api.ts');
  assert.ok(src.includes('workflow_execution_id?: string | null;'));
  assert.ok(src.includes('evidence_ledger?: Array<Record<string, unknown>>;'));
});
