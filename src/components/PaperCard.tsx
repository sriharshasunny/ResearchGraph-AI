import React from 'react';
import type { Paper } from '../types';
import { useApp } from '../context/AppContext';
import { Bookmark, FileText, ExternalLink, Calendar, Users } from 'lucide-react';
import { motion } from 'framer-motion';

interface PaperCardProps {
  paper: Paper;
  compact?: boolean;
}

const METADATA_BADGE_MAP: Record<NonNullable<Paper['metadataStatus']>, { label: string; className: string }> = {
  verified: {
    label: 'Verified metadata',
    className: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-300 dark:border-emerald-500/25',
  },
  extracted_from_pdf: {
    label: 'Extracted from PDF',
    className: 'bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-500/10 dark:text-sky-300 dark:border-sky-500/25',
  },
  needs_review: {
    label: 'Needs review',
    className: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-500/10 dark:text-amber-300 dark:border-amber-500/25',
  },
};

const FALLBACK_PAPER_TITLE = 'Title unavailable — metadata needs review';

export const PaperCard: React.FC<PaperCardProps> = ({ paper, compact = false }) => {
  const { savedPaperIds, toggleSavedPaper, setSelectedPaperId, setActivePage } = useApp();
  const isSaved = savedPaperIds.includes(paper.id);
  const displayTitle = paper.title?.trim() || FALLBACK_PAPER_TITLE;
  const metaBadge = paper.metadataStatus ? METADATA_BADGE_MAP[paper.metadataStatus] : null;
  const metaLine = [
    paper.authors[0] ? `${paper.authors[0]}${paper.authors.length > 1 ? ' et al.' : ''}` : null,
    paper.year > 0 ? String(paper.year) : null,
    paper.venue || null,
  ].filter(Boolean);

  return (
    <motion.div 
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className="flex flex-col p-5 rounded-2xl border border-gray-200 dark:border-white/[0.06] bg-white dark:bg-[#111D35] hover:border-blue-300 dark:hover:border-blue-500/30 hover:shadow-md dark:hover:shadow-blue-900/20 cursor-pointer group"
      onClick={() => {
        setSelectedPaperId(paper.id);
        setActivePage('details');
      }}
    >
      <div className="flex justify-between items-start gap-4 mb-3">
        <div className="min-w-0 flex-1">
          <h3 className="text-[16px] font-bold text-gray-900 dark:text-white leading-snug group-hover:text-blue-600 dark:group-hover:text-blue-400 line-clamp-2">
            {displayTitle}
          </h3>
          {metaBadge && (
            <span className={`inline-flex items-center mt-1.5 px-2 py-0.5 rounded-full text-[10px] font-semibold border ${metaBadge.className}`}>
              {metaBadge.label}
            </span>
          )}
        </div>
        <button 
          onClick={(e) => {
            e.stopPropagation();
            toggleSavedPaper(paper.id);
          }}
          className={`shrink-0 p-2 rounded-full ${isSaved ? 'text-blue-600 dark:text-blue-400 bg-blue-50 dark:bg-blue-500/15' : 'text-gray-400 dark:text-gray-400 hover:bg-gray-50 dark:bg-white/[0.04] dark:hover:bg-white dark:bg-[#111D35]/[0.06]'}`}
        >
          <Bookmark className="h-4 w-4" fill={isSaved ? "currentColor" : "none"} />
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-gray-500 dark:text-gray-400 font-medium mb-3">
        {paper.authors[0] && (
          <span className="flex items-center gap-1"><Users className="h-3 w-3" /> {paper.authors[0]} {paper.authors.length > 1 ? 'et al.' : ''}</span>
        )}
        {paper.year > 0 && (
          <span className="flex items-center gap-1"><Calendar className="h-3 w-3" /> {paper.year}</span>
        )}
        {paper.venue && (
          <span className="px-2 py-0.5 rounded-md bg-gray-100 dark:bg-white/[0.06] border border-gray-200 dark:border-white/[0.06] text-gray-600 dark:text-gray-300">{paper.venue}</span>
        )}
        {metaLine.length === 0 && (
          <span className="italic text-gray-400 dark:text-gray-500">Metadata pending</span>
        )}
      </div>
      {paper.doi && (
        <div className="text-[11px] font-mono text-gray-400 dark:text-gray-500 mb-2 truncate">
          DOI: {paper.doi}
        </div>
      )}

      {!compact && (
        <p className="text-[13px] text-gray-600 dark:text-gray-300 leading-relaxed line-clamp-3 mb-4">
          {paper.abstract}
        </p>
      )}

      <div className="mt-auto pt-4 flex items-center justify-between border-t border-gray-200 dark:border-white/[0.04]">
        <span className="text-[11px] font-bold text-gray-500 dark:text-gray-400 uppercase tracking-wider flex items-center gap-1">
          <FileText className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" /> {paper.citations.toLocaleString()} Citations
        </span>
        <a 
          href={paper.url} 
          target="_blank" 
          rel="noreferrer"
          onClick={(e) => e.stopPropagation()}
          className="text-gray-400 dark:text-gray-400 hover:text-blue-600 dark:hover:text-blue-400"
        >
          <ExternalLink className="h-4 w-4" />
        </a>
      </div>
    </motion.div>
  );
};
