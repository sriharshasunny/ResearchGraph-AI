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
  assert.ok(src.includes('allow_external_gap_ranking?: boolean;'));
  assert.ok(src.includes("'cross_domain_research_hypothesis'"));
});

test('HistoryPage and ResearchGapsPage enforce gapCitations verification and local-by-default ranking', () => {
  const history = readRepoFile('src/features/history/HistoryPage.tsx');
  assert.ok(history.includes("import { gapCitations } from '../gaps/gapCitations';"));
  assert.ok(history.includes('Array.from(activeCitationsById.values())'));
  assert.equal(history.includes('activeCitations.map('), false, 'HistoryPage must not render unvalidated activeCitations');
  assert.ok(history.includes('unverified citation'));
  assert.ok(history.includes('independent paper'));
  assert.ok(history.includes('Ranking:'));
  assert.ok(history.includes('Passage {cit.chunk_id}'));

  const gaps = readRepoFile('src/features/gaps/ResearchGapsPage.tsx');
  assert.ok(gaps.includes("import { gapCitations } from './gapCitations';"));
  assert.ok(gaps.includes('allow_external_gap_ranking: allowExternal'));
  assert.ok(gaps.includes('Leave unchecked for local ranking.'));
  assert.ok(gaps.includes('Evidence could not be verified. Rerun the analysis.'));
  assert.ok(gaps.includes('Passage {cit.chunk_id}'));
});
