export function exactPaperIdentifier(query: string): string | null {
  const trimmedQuery = query.trim();
  const arxiv = trimmedQuery.match(/^(?:arxiv:\s*|https?:\/\/(?:www\.)?arxiv\.org\/(?:abs|pdf)\/)?(\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?$/i);
  const doi = trimmedQuery.match(/^(?:doi:\s*|https?:\/\/(?:dx\.)?doi\.org\/)?(10\.\d{4,9}\/\S+)$/i);
  if (arxiv) return 'arxiv:' + arxiv[1];
  return doi ? 'https://doi.org/' + doi[1] : null;
}
