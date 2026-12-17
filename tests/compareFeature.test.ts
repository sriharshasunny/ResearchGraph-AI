import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { buildComparisonCacheKey, citationsForPaper, escapeMarkdownCell, isObviousImageAsset } from '../src/features/compare/compareUtils.ts';

const source = readFileSync(new URL('../src/features/compare/ComparePage.tsx', import.meta.url), 'utf8');

test('comparison cache is scoped by user, workspace, paper selection, and focus', () => {
  const ids = ['paper-a', 'paper-b'];
  const key = buildComparisonCacheKey('user-a', 'workspace-a', ids, 'methods');
  assert.notEqual(key, buildComparisonCacheKey('user-b', 'workspace-a', ids, 'methods'));
  assert.notEqual(key, buildComparisonCacheKey('user-a', 'workspace-b', ids, 'methods'));
  assert.notEqual(key, buildComparisonCacheKey('user-a', 'workspace-a', ['paper-b', 'paper-c'], 'methods'));
  assert.notEqual(key, buildComparisonCacheKey('user-a', 'workspace-a', ids, 'datasets'));
  assert.equal(key, buildComparisonCacheKey('user-a', 'workspace-a', ids, '  methods  '));
});

test('cell citations are restricted to the originating paper', () => {
  const citations = [
    { index: 1, paper_id: 'paper-a', title: 'A', chunk_id: 'a1', supporting_passage: 'Evidence A' },
    { index: 2, paper_id: 'paper-b', title: 'B', chunk_id: 'b1', supporting_passage: 'Evidence B' },
  ];
  assert.deepEqual(citationsForPaper(citations, 'paper-a', [1, 2]).map(c => c.index), [1]);
  assert.deepEqual(citationsForPaper(citations, 'paper-b', [1, 2]).map(c => c.index), [2]);
});

test('markdown escaping preserves long cell content and newlines', () => {
  const content = `${'Complete result passage. '.repeat(100)}\nPage 4 | Table 2`;
  const escaped = escapeMarkdownCell(content);
  assert.ok(escaped.startsWith('Complete result passage.'));
  assert.ok(escaped.includes('\nPage 4 \\| Table 2'));
  assert.ok(escaped.length > content.length);
});

test('comparison ignores obvious standalone image assets', () => {
  assert.equal(isObviousImageAsset({ title: 'diagram.eps' }), true);
  assert.equal(isObviousImageAsset({ pdfUrl: 'https://example.test/figure.png?download=1' }), true);
  assert.equal(isObviousImageAsset({ title: 'An Image Classification Paper', pdfUrl: 'https://example.test/paper.pdf' }), false);
});

test('comparison page separates retrieval from explicit synthesis and keeps expandable layouts', () => {
  assert.match(source, /includeSynthesis:\s*false/);
  assert.match(source, /Generate AI synthesis/);
  assert.match(source, /AbortController/);
  assert.match(source, /controller\.signal/);
  assert.match(source, /comparisonCache\.delete/);
  assert.match(source, /whitespace-pre-wrap break-words/);
  assert.match(source, /sticky top-0/);
  assert.match(source, /w-\[400px\] min-w-\[380px\] max-w-\[440px\]/);
});


test('PaperDetailsPage loads backend passages for local papers and only summarizes on user trigger', () => {
  const detailsSource = readFileSync(new URL('../src/features/details/PaperDetailsPage.tsx', import.meta.url), 'utf8');
  assert.doesNotMatch(detailsSource, /localPaper && !localPaper\.localUpload/);
  assert.match(detailsSource, /getPaperChunks\(selectedPaperId/);
  assert.match(detailsSource, /generatePaperSummary/);
  assert.match(detailsSource, /rebuildPaperGraph/);
  assert.match(detailsSource, /Generate Grounded Summary/);
});
