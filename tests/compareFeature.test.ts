import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  areSamePaper,
  BACKEND_DUPLICATE_MESSAGE,
  buildComparisonCacheKey,
  citationsForPaper,
  deduplicateComparisonPapers,
  DUPLICATE_SELECTION_MESSAGE,
  escapeMarkdownCell,
  formatCompareApiError,
  getInitialComparisonSelection,
  hasDuplicatePaperIdentities,
  isObviousImageAsset,
  normalizeArxivIdentifier,
  normalizeDoiIdentifier,
  normalizeOpenAlexIdentifier,
  resolveExplicitComparisonSelection,
  SELECT_ONE_MORE_MESSAGE,
} from '../src/features/compare/compareUtils.ts';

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
test('DOI, arXiv, and OpenAlex normalization detects equivalent identifier formats', () => {
  assert.equal(normalizeDoiIdentifier('10.1000/XYZ123'), '10.1000/xyz123');
  assert.equal(normalizeDoiIdentifier('doi:10.1000/XYZ123'), '10.1000/xyz123');
  assert.equal(normalizeDoiIdentifier('DOI: 10.1000/xyz123'), '10.1000/xyz123');
  assert.equal(normalizeDoiIdentifier('https://doi.org/10.1000/XYZ123'), '10.1000/xyz123');
  assert.equal(normalizeDoiIdentifier('http://dx.doi.org/10.1000/XYZ123'), '10.1000/xyz123');
  assert.equal(normalizeDoiIdentifier('not-a-doi'), null);

  assert.equal(normalizeArxivIdentifier('arXiv:2401.12345v2'), '2401.12345');
  assert.equal(normalizeArxivIdentifier('https://arxiv.org/pdf/2401.12345v1.pdf'), '2401.12345');
  assert.equal(normalizeOpenAlexIdentifier('https://openalex.org/w123456789'), 'W123456789');
  assert.equal(normalizeOpenAlexIdentifier('openalex:W123456789'), 'W123456789');
});

test('same DOI under different IDs is detected as duplicate while title alone is not', () => {
  const uuidPaper = {
    id: '11111111-1111-4111-8111-111111111111',
    doi: 'https://doi.org/10.1000/GraphRAG',
    title: 'Graph RAG Systems',
  };
  const doiAliasPaper = {
    id: 'doi:10.1000/graphrag',
    doi: '10.1000/GRAPHRAG',
    title: 'Graph RAG Systems (Uploaded PDF)',
  };
  const sameTitleDifferentPaper = {
    id: '22222222-2222-4222-8222-222222222222',
    doi: '10.1000/other-study',
    title: 'Graph RAG Systems',
  };

  assert.equal(areSamePaper(uuidPaper, doiAliasPaper), true);
  assert.equal(areSamePaper(uuidPaper, sameTitleDifferentPaper), false);
  assert.equal(hasDuplicatePaperIdentities([uuidPaper, doiAliasPaper]), true);
  assert.equal(hasDuplicatePaperIdentities([uuidPaper, sameTitleDifferentPaper]), false);

  const deduped = deduplicateComparisonPapers([uuidPaper, doiAliasPaper, sameTitleDifferentPaper]);
  assert.equal(deduped.unique.length, 2);
  assert.equal(deduped.duplicateCount, 1);
  assert.equal(deduped.unique[0].id, uuidPaper.id);
  assert.equal(deduped.unique[1].id, sameTitleDifferentPaper.id);
});

test('explicit selection removal keeps 1 paper or empty list without restoring defaults', () => {
  const p1 = { id: '11111111-1111-4111-8111-111111111111', title: 'Paper One', doi: '10.1000/one' };
  const p2 = { id: '22222222-2222-4222-8222-222222222222', title: 'Paper Two', doi: '10.1000/two' };
  const p3 = { id: '33333333-3333-4333-8333-333333333333', title: 'Paper Three', doi: '10.1000/three' };
  const all = [p1, p2, p3];

  // Initial default picks unique workspace papers
  assert.deepEqual(getInitialComparisonSelection([p1, p2], all), [p1.id, p2.id]);

  // Removing one paper from a two-paper selection leaves exactly one paper
  const oneLeft = resolveExplicitComparisonSelection([p1.id], all);
  assert.equal(oneLeft.papers.length, 1);
  assert.equal(oneLeft.papers[0].id, p1.id);

  // Removing the last paper leaves an empty selection rather than restoring defaults
  const noneLeft = resolveExplicitComparisonSelection([], all);
  assert.equal(noneLeft.papers.length, 0);
  assert.equal(noneLeft.duplicateCount, 0);
});

test('stale duplicate selections are normalized safely and distinct additions work', () => {
  const p1 = { id: '11111111-1111-4111-8111-111111111111', title: 'Paper One', doi: '10.1000/dup' };
  const p1Alias = { id: 'doi:10.1000/DUP', title: 'Paper One Copy', doi: 'https://doi.org/10.1000/dup' };
  const p2 = { id: '22222222-2222-4222-8222-222222222222', title: 'Paper Two', doi: '10.1000/two' };

  const stale = resolveExplicitComparisonSelection([p1.id, p1Alias.id, p2.id], [p1, p1Alias, p2]);
  assert.deepEqual(stale.papers.map(p => p.id), [p1.id, p2.id]);
  assert.equal(stale.duplicateCount, 1);
});

test('ComparePage keeps explicit selection UI, empty states, duplicate warnings, and 409 formatting', () => {
  assert.doesNotMatch(source, /comparisonPaperIds\.length\s*>=\s*2\s*\?\s*allPapers\.filter/);
  assert.match(source, /SELECT_ONE_MORE_MESSAGE/);
  assert.match(source, /No papers selected for comparison\./);
  assert.match(source, /Selected papers \(\{selectedPapers\.length\}\/10 unique\)/);
  assert.match(source, /DUPLICATE_SELECTION_MESSAGE/);
  assert.match(source, /formatCompareApiError/);
  assert.equal(SELECT_ONE_MORE_MESSAGE, 'Select one more unique paper to compare.');
  assert.equal(DUPLICATE_SELECTION_MESSAGE, 'This paper is already selected. Choose a different research paper.');
  assert.equal(
    formatCompareApiError(new Error('HTTP 409: The same research paper was selected more than once.')),
    BACKEND_DUPLICATE_MESSAGE,
  );
});
