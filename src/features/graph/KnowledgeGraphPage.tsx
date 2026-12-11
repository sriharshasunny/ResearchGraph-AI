import React, { useState, useEffect, useMemo } from 'react';
import { useApp } from '../../context/AppContext';
import {
  Network, Search,
  ExternalLink, MessageSquare, ArrowLeft, X, Filter, Download, GitBranch, FileText
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ReactFlow,
  MiniMap,
  Controls,
  Background,
  useNodesState,
  useEdgesState,
  Handle,
  Position,
  useReactFlow,
  ReactFlowProvider,
  Panel,
  BaseEdge,
  getBezierPath,
  EdgeLabelRenderer
} from '@xyflow/react';
import type { EdgeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { forceSimulation, forceManyBody, forceLink, forceCenter, forceCollide } from 'd3-force';
import {
  discoverGraphInsights,
  getPaperGraph,
  getResearchGraph,
  searchGraph,
  type GraphDiscoveryResponse,
  type ResearchGraph,
} from '../../services/api';

// --- DATA TYPES ---
interface EntityData {
  id: string;
  label: string;
  type: string;
  usedBy?: string;
  related?: string[];
  datasets?: string[];
  paperId?: string;
  sourceUrl?: string;
  aliases?: string[];
}

type GraphEdgeItem = ResearchGraph['edges'][number];

const ENTITY_FILTER_TYPES = [
  'All',
  'Paper',
  'Model',
  'Method',
  'Dataset',
  'Algorithm',
  'ResearchTask',
  'Metric',
  'Finding',
  'Concept',
  'Author',
] as const;

const nodeColorMap = {
  Model: { bg: '#2563EB', text: '#BFDBFE', border: '#60A5FA', glow: 'rgba(37,99,235,0.4)' },
  Concept: { bg: '#7C3AED', text: '#DDD6FE', border: '#A78BFA', glow: 'rgba(124,58,237,0.4)' },
  Dataset: { bg: '#059669', text: '#A7F3D0', border: '#34D399', glow: 'rgba(5,150,105,0.4)' },
  Author: { bg: '#D97706', text: '#FDE68A', border: '#FBBF24', glow: 'rgba(217,119,6,0.4)' },
  Paper: { bg: '#0891B2', text: '#CFFAFE', border: '#22D3EE', glow: 'rgba(8,145,178,0.4)' },
  Method: { bg: '#4F46E5', text: '#C7D2FE', border: '#818CF8', glow: 'rgba(79,70,229,0.4)' },
  Algorithm: { bg: '#0EA5E9', text: '#BAE6FD', border: '#38BDF8', glow: 'rgba(14,165,233,0.4)' },
  ResearchTask: { bg: '#DB2777', text: '#FBCFE8', border: '#F472B6', glow: 'rgba(219,39,119,0.4)' },
  Metric: { bg: '#16A34A', text: '#BBF7D0', border: '#4ADE80', glow: 'rgba(22,163,74,0.4)' },
  Finding: { bg: '#EA580C', text: '#FED7AA', border: '#FB923C', glow: 'rgba(234,88,12,0.4)' },
};

// --- CUSTOM NODE ---
const EntityNode = ({ data, selected }: any) => {
  const colors = nodeColorMap[data.type as keyof typeof nodeColorMap] || nodeColorMap.Concept;
  const { uiMode } = useApp();
  const isExpert = uiMode === 'expert';

  return (
    <div className={`relative flex flex-col items-center justify-center transition-all ${selected ? 'scale-110' : 'scale-100'}`}>
      <Handle type="target" position={Position.Top} className="opacity-0" />
      <div
        className="w-10 h-10 rounded-full flex items-center justify-center shadow-lg transition-all"
        style={{
          backgroundColor: colors.bg,
          border: `2px solid ${selected ? '#fff' : colors.border}`,
          boxShadow: selected ? `0 0 20px ${colors.glow}` : 'none'
        }}
      >
        <span className="text-[10px] font-bold text-white uppercase tracking-wider">{String(data.label || '?').substring(0, 1)}</span>
      </div>
      <div className="absolute top-12 flex flex-col items-center min-w-max max-w-[160px] pointer-events-none">
        <span className={`font-sans font-bold text-center truncate max-w-[160px] drop-shadow-md ${selected ? 'text-white text-[13px]' : 'text-gray-700 dark:text-gray-300 text-[11px]'}`}>
          {data.label}
        </span>
        <span className="text-[9px] font-mono tracking-widest uppercase mt-0.5" style={{ color: colors.text }}>
          {data.type}
        </span>
        {isExpert && selected && data.paperId && (
          <span className="text-[8px] font-mono text-gray-500 dark:text-gray-400 mt-1">ID: {String(data.paperId).slice(0, 14)}</span>
        )}
      </div>
      <Handle type="source" position={Position.Bottom} className="opacity-0" />
    </div>
  );
};

// --- CUSTOM EDGE ---
const RelationEdge = ({
  sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, style = {}, markerEnd, data
}: EdgeProps) => {
  const [edgePath, labelX, labelY] = getBezierPath({
    sourceX, sourceY, sourcePosition, targetPosition, targetX, targetY,
  });

  const labelText = String(data?.relation || 'RELATED_TO');

  return (
    <>
      <BaseEdge path={edgePath} markerEnd={markerEnd} style={style} />
      {data?.isSelected && (
        <EdgeLabelRenderer>
          <div
            style={{
              position: 'absolute',
              transform: `translate(-50%, -50%) translate(${labelX}px,${labelY}px)`,
              pointerEvents: 'all',
            }}
            className="nodrag nopan bg-[#09152E]/90 border border-blue-500/40 text-blue-300 px-2 py-0.5 rounded text-[9px] font-mono font-bold tracking-wider backdrop-blur-md shadow-lg"
          >
            {labelText}
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
};

const nodeTypes = { entity: EntityNode };
const edgeTypes = { relation: RelationEdge };

// --- GRAPH COMPONENT ---
const GraphCanvas = () => {
  const { setActivePage, setSelectedPaperId, setSearchQuery, uiMode, activeWorkspace, activeWorkspacePapers } = useApp();
  const { fitView } = useReactFlow();

  const [nodes, setNodes, onNodesChange] = useNodesState<any>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<any>([]);

  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [filterType, setFilterType] = useState<string>('All');
  const [scopeMode, setScopeMode] = useState<'workspace' | 'paper' | 'all'>('workspace');
  const [selectedPaperScopeId, setSelectedPaperScopeId] = useState<string>('');
  const [graphLimit, setGraphLimit] = useState<number>(250);
  const [searchQueryLocal, setSearchQueryLocal] = useState('');
  const [isLegendOpen, setIsLegendOpen] = useState(true);
  const [showDiscoveryPanel, setShowDiscoveryPanel] = useState(false);

  const [graphItems, setGraphItems] = useState<EntityData[]>([]);
  const [graphEdges, setGraphEdges] = useState<GraphEdgeItem[]>([]);
  const [graphLoading, setGraphLoading] = useState(true);
  const [graphError, setGraphError] = useState<string | null>(null);
  const [discovery, setDiscovery] = useState<GraphDiscoveryResponse | null>(null);

  const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(activeWorkspace.id);
  const backendWsId = activeWorkspace.isBackendSynced && isUuid ? activeWorkspace.id : undefined;
  const workspacePapers = activeWorkspacePapers;

  useEffect(() => {
    let cancelled = false;
    setGraphLoading(true);
    setGraphError(null);
    setSelectedEdgeId(null);
    setSelectedNodeId(null);

    const fetchPromise =
      scopeMode === 'paper' && selectedPaperScopeId
        ? getPaperGraph(selectedPaperScopeId)
        : getResearchGraph(scopeMode === 'workspace' ? backendWsId : undefined, graphLimit);

    fetchPromise
      .then(data => {
        if (cancelled) return;
        setGraphItems(
          (data.nodes || []).map(node => ({
            id: node.id,
            label: node.label,
            type: node.type,
            paperId: node.paperId ?? undefined,
            sourceUrl: node.sourceUrl ?? undefined,
            aliases: node.aliases,
          })),
        );
        setGraphEdges(data.edges || []);
      })
      .catch(error => {
        if (!cancelled) setGraphError(error instanceof Error ? error.message : 'Knowledge graph service is unavailable.');
      })
      .finally(() => {
        if (!cancelled) setGraphLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [backendWsId, scopeMode, selectedPaperScopeId, graphLimit]);

  useEffect(() => {
    if (!showDiscoveryPanel) return;
    let cancelled = false;
    discoverGraphInsights({
      workspaceId: scopeMode === 'workspace' ? backendWsId : undefined,
      paperIds: scopeMode === 'paper' && selectedPaperScopeId ? [selectedPaperScopeId] : undefined,
      entityType: filterType,
      query: searchQueryLocal.trim() || undefined,
      maxHops: 2,
    })
      .then(res => {
        if (!cancelled) setDiscovery(res);
      })
      .catch(() => {
        if (!cancelled) setDiscovery(null);
      });
    return () => {
      cancelled = true;
    };
  }, [showDiscoveryPanel, backendWsId, scopeMode, selectedPaperScopeId, filterType, searchQueryLocal]);

  // Initialize nodes and edges with d3-force
  useEffect(() => {
    if (!graphItems.length) {
      setNodes([]);
      setEdges([]);
      return;
    }
    const simulationNodes = graphItems.map((node, index) => {
      const angle = (index / graphItems.length) * Math.PI * 2;
      return { ...node, x: 420 + Math.cos(angle) * 220, y: 300 + Math.sin(angle) * 180 };
    });
    const simulationLinks = graphEdges.map(edge => ({
      ...edge,
      source: edge.source,
      target: edge.target,
    }));

    const simulation = forceSimulation(simulationNodes as any)
      .force('link', forceLink(simulationLinks).id((d: any) => d.id).distance(160))
      .force('charge', forceManyBody().strength(-750))
      .force('center', forceCenter(400, 300))
      .force('collide', forceCollide().radius(60))
      .stop();

    for (let i = 0; i < 140; ++i) simulation.tick();

    const initialNodes = simulationNodes.map((n: any) => ({
      id: n.id,
      type: 'entity',
      position: { x: n.x, y: n.y },
      data: { ...n }
    }));

    const initialEdges = simulationLinks.map((e: any, i) => ({
      id: e.id || `e${i}`,
      source: typeof e.source === 'object' ? e.source.id : e.source,
      target: typeof e.target === 'object' ? e.target.id : e.target,
      type: 'relation',
      data: {
        relation: e.relation,
        evidence: e.evidence,
        chunkId: e.chunkId,
        paperId: e.paperId,
        page: e.page,
        section: e.section,
        confidence: e.confidence,
        extractionMethod: e.extractionMethod,
        isSelected: false,
      },
      animated: false,
      style: { stroke: '#334155', strokeWidth: 1.5, opacity: 0.6 },
    }));

    setNodes(initialNodes);
    setEdges(initialEdges);

    setTimeout(() => {
      fitView({ padding: 0.2, duration: 700 });
    }, 50);
  }, [graphItems, graphEdges, setNodes, setEdges, fitView]);

  // Handle Selection, Edge Selection & Type Filtering styles
  useEffect(() => {
    const activeEdgeObj = graphEdges.find(e => e.id === selectedEdgeId);
    const matchesSearch = (n: any) => {
      const q = searchQueryLocal.trim().toLowerCase();
      if (!q) return true;
      return (
        String(n.data.label || '').toLowerCase().includes(q) ||
        (Array.isArray(n.data.aliases) && n.data.aliases.some((a: string) => a.toLowerCase().includes(q)))
      );
    };

    setNodes(nds => nds.map(n => {
      const isSelected = n.id === selectedNodeId || Boolean(activeEdgeObj && (n.id === activeEdgeObj.source || n.id === activeEdgeObj.target));
      const connectedToSelectedNode = selectedNodeId
        ? graphEdges.some(e => (e.source === selectedNodeId && e.target === n.id) || (e.target === selectedNodeId && e.source === n.id))
        : true;
      const passesType = filterType === 'All' || n.data.type === filterType;
      const isDimmed = !passesType || !matchesSearch(n) || (Boolean(selectedNodeId) && !isSelected && !connectedToSelectedNode) || (Boolean(activeEdgeObj) && !isSelected);

      return {
        ...n,
        selected: isSelected,
        style: { ...n.style, opacity: isDimmed ? 0.18 : 1, transition: 'opacity 0.25s ease' }
      };
    }));

    setEdges(eds => eds.map(e => {
      const isSelected =
        e.id === selectedEdgeId ||
        Boolean(selectedNodeId && (e.source === selectedNodeId || e.target === selectedNodeId));
      return {
        ...e,
        data: { ...e.data, isSelected },
        style: {
          stroke: e.id === selectedEdgeId ? '#22D3EE' : isSelected ? '#38BDF8' : '#334155',
          strokeWidth: e.id === selectedEdgeId ? 3 : isSelected ? 2 : 1.5,
          opacity: isSelected ? 1 : (selectedNodeId || selectedEdgeId ? 0.15 : 0.45),
          strokeDasharray: e.data?.relation === 'RELATED_TO' ? '5,5' : 'none',
          transition: 'all 0.25s ease'
        }
      };
    }));
  }, [selectedNodeId, selectedEdgeId, filterType, searchQueryLocal, graphEdges, setNodes, setEdges]);

  const onNodeClick = (_e: React.MouseEvent, node: any) => {
    setSelectedEdgeId(null);
    setSelectedNodeId(node.id === selectedNodeId ? null : node.id);
  };

  const onEdgeClick = (_e: React.MouseEvent, edge: any) => {
    setSelectedNodeId(null);
    setSelectedEdgeId(edge.id === selectedEdgeId ? null : edge.id);
  };

  const onPaneClick = () => {
    setSelectedNodeId(null);
    setSelectedEdgeId(null);
  };

  const handleBackendSearch = async (value: string) => {
    setSearchQueryLocal(value);
    const trimmed = value.trim();
    const localMatch = graphItems.find(
      n => n.label.toLowerCase().includes(trimmed.toLowerCase()) || (n.aliases || []).some(a => a.toLowerCase().includes(trimmed.toLowerCase())),
    );
    if (localMatch && trimmed.length >= 2) {
      setSelectedEdgeId(null);
      setSelectedNodeId(localMatch.id);
      return;
    }
    if (trimmed.length >= 2) {
      try {
        const res = await searchGraph(trimmed, scopeMode === 'workspace' ? backendWsId : undefined, filterType);
        if (res.results.length > 0) {
          const hit = graphItems.find(n => n.id === res.results[0].id);
          if (hit) setSelectedNodeId(hit.id);
        }
      } catch {
        // Fallback silently to local match when backend search cannot run
      }
    }
  };

  const handleExport = () => {
    const data = JSON.stringify({ nodes: graphItems, edges: graphEdges }, null, 2);
    const blob = new Blob([data], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'knowledge_graph_export.json';
    a.click();
  };

  const nodeById = useMemo(() => new Map(graphItems.map(item => [item.id, item])), [graphItems]);
  const selectedNodeData = graphItems.find(n => n.id === selectedNodeId) || null;
  const selectedEdgeData = graphEdges.find(e => e.id === selectedEdgeId) || null;
  const connectedNodeEdges = useMemo(
    () =>
      selectedNodeId
        ? graphEdges.filter(e => e.source === selectedNodeId || e.target === selectedNodeId)
        : [],
    [selectedNodeId, graphEdges],
  );
  const paperTitleById = useMemo(
    () => new Map(activeWorkspacePapers.map(p => [p.id, p.title])),
    [activeWorkspacePapers],
  );

  return (
    <div className="w-full h-[calc(100vh-64px)] min-h-[580px] relative flex bg-transparent">
      {/* ── TOP CONTROL HUD ── */}
      <Panel position="top-left" className="m-4 z-20 flex flex-col gap-2.5 max-w-[calc(100vw-2rem)]">
        <div className="rg-glass-elevated flex flex-wrap items-center gap-2 px-3.5 py-2 rounded-2xl pointer-events-auto">
          <button
            onClick={() => setActivePage('dashboard')}
            className="p-1 rounded-lg text-gray-500 dark:text-slate-400 hover:text-gray-900 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-slate-800 transition-colors"
            title="Return to Home"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div className="flex items-center gap-2 pr-2">
            <Network className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            <h1 className="text-[13.5px] font-bold text-gray-900 dark:text-white tracking-tight">
              Knowledge Graph {uiMode === 'expert' ? '(Evidence Explorer)' : ''}
            </h1>
          </div>

          <div className="flex items-center gap-1 rounded-xl bg-slate-100 dark:bg-slate-900 p-0.5 text-[11px] font-semibold">
            <button
              type="button"
              onClick={() => setScopeMode('workspace')}
              className={`px-2 py-1 rounded-lg transition ${scopeMode === 'workspace' ? 'bg-white dark:bg-slate-800 text-blue-600 dark:text-blue-400 shadow-xs' : 'text-slate-500 dark:text-slate-400'}`}
            >
              Workspace ({activeWorkspace.name})
            </button>
            <button
              type="button"
              onClick={() => setScopeMode('all')}
              className={`px-2 py-1 rounded-lg transition ${scopeMode === 'all' ? 'bg-white dark:bg-slate-800 text-blue-600 dark:text-blue-400 shadow-xs' : 'text-slate-500 dark:text-slate-400'}`}
            >
              All My Papers
            </button>
            {workspacePapers.length > 0 && (
              <select
                value={scopeMode === 'paper' ? selectedPaperScopeId : ''}
                onChange={e => {
                  const val = e.target.value;
                  if (val) {
                    setSelectedPaperScopeId(val);
                    setScopeMode('paper');
                  } else {
                    setScopeMode('workspace');
                  }
                }}
                aria-label="Filter graph by single paper"
                className="rounded-lg bg-transparent px-2 py-1 text-[11px] text-slate-600 dark:text-slate-300 outline-none max-w-[160px]"
              >
                <option value="">Single paper...</option>
                {workspacePapers.map(p => (
                  <option key={p.id} value={p.id}>
                    {p.title.slice(0, 40)}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {/* Search, Filter, Limit & Cross-Paper Discovery Controls */}
        <div className="flex items-center gap-2 flex-wrap pointer-events-auto">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-gray-400 dark:text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search entities or aliases..."
              value={searchQueryLocal}
              onChange={(e) => {
                void handleBackendSearch(e.target.value);
              }}
              className="pl-8 pr-3 py-1.5 rounded-xl bg-white dark:bg-[#0E172A]/90 border border-gray-200 dark:border-slate-800 text-[12px] text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-slate-500 focus:outline-none focus:border-blue-500 backdrop-blur-md w-52 sm:w-64 shadow-lg"
            />
          </div>

          <button
            type="button"
            onClick={() => setIsLegendOpen(!isLegendOpen)}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-white dark:bg-[#0E172A]/90 border border-gray-200 dark:border-slate-800 text-[11px] font-semibold text-gray-600 dark:text-slate-300 hover:text-gray-900 dark:hover:text-white shadow-lg"
            title="Filter Entity Types"
          >
            <Filter className="w-3.5 h-3.5" />
            <span>{filterType}</span>
          </button>

          <button
            type="button"
            onClick={() => setShowDiscoveryPanel(!showDiscoveryPanel)}
            className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl border text-[11px] font-semibold shadow-lg transition ${
              showDiscoveryPanel
                ? 'bg-blue-600 text-white border-blue-500'
                : 'bg-white dark:bg-[#0E172A]/90 border-gray-200 dark:border-slate-800 text-gray-600 dark:text-slate-300'
            }`}
          >
            <GitBranch className="w-3.5 h-3.5" />
            <span>Cross-Paper Discovery</span>
          </button>

          <select
            value={graphLimit}
            onChange={e => setGraphLimit(Number(e.target.value))}
            aria-label="Maximum graph edges"
            className="px-2.5 py-1.5 rounded-xl bg-white dark:bg-[#0E172A]/90 border border-gray-200 dark:border-slate-800 text-[11px] font-semibold text-gray-600 dark:text-slate-300 shadow-lg outline-none"
          >
            <option value={100}>100 edges</option>
            <option value={250}>250 edges</option>
            <option value={500}>500 edges</option>
          </select>

          <button
            type="button"
            onClick={handleExport}
            className="p-1.5 rounded-xl bg-white dark:bg-[#0E172A]/90 border border-gray-200 dark:border-slate-800 text-gray-500 dark:text-slate-400 hover:text-gray-900 dark:hover:text-white shadow-lg"
            title="Export Graph JSON"
          >
            <Download className="w-4 h-4" />
          </button>
        </div>

        {/* Entity Type Filter Legend */}
        <AnimatePresence>
          {isLegendOpen && (
            <motion.div
              initial={{ opacity: 0, y: -8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="bg-white dark:bg-[#0E172A]/95 border border-gray-200 dark:border-slate-800 p-3 rounded-2xl shadow-xl backdrop-blur-md flex flex-col gap-2 max-w-md pointer-events-auto"
            >
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-bold text-gray-500 dark:text-slate-400 uppercase tracking-wider">Entity Categories</span>
                <span className="text-[10px] text-slate-400">{graphItems.length} nodes · {graphEdges.length} edges</span>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {ENTITY_FILTER_TYPES.map(t => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => setFilterType(t)}
                    className={`px-2 py-0.5 rounded-lg font-medium text-[10px] transition-all ${
                      filterType === t
                        ? 'bg-blue-600 text-white shadow-md'
                        : 'text-gray-600 dark:text-slate-300 hover:bg-gray-100 dark:hover:bg-slate-800'
                    }`}
                  >
                    {t}
                  </button>
                ))}
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Cross-Paper Discovery & Capabilities Panel */}
        <AnimatePresence>
          {showDiscoveryPanel && (
            <motion.div
              initial={{ opacity: 0, y: -8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="bg-white dark:bg-[#0E172A]/95 border border-gray-200 dark:border-slate-800 p-3.5 rounded-2xl shadow-2xl backdrop-blur-md w-80 sm:w-[420px] max-h-[55vh] overflow-y-auto space-y-3 pointer-events-auto"
            >
              <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-2">
                <span className="text-xs font-bold text-slate-900 dark:text-white">Cross-Paper &amp; Capability Discovery</span>
                <button type="button" onClick={() => setShowDiscoveryPanel(false)} className="text-slate-400 hover:text-slate-700 dark:hover:text-white">
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
              {!discovery || (discovery.shared_entities.length === 0 && discovery.graph_connections.length === 0) ? (
                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                  No shared entities or verified cross-paper evidence connections matched the current scope yet.
                </p>
              ) : (
                <>
                  {discovery.shared_entities.length > 0 && (
                    <div className="space-y-1.5">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Shared Entities Across Papers</span>
                      {discovery.shared_entities.slice(0, 6).map(shared => (
                        <div key={`${shared.entity_type}-${shared.entity}`} className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/70 p-2 text-[11px]">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-bold text-slate-800 dark:text-slate-100">{shared.entity}</span>
                            <span className="rounded bg-blue-100 dark:bg-blue-950/60 px-1.5 py-0.5 text-[9.5px] font-semibold text-blue-700 dark:text-blue-300">
                              {shared.entity_type} · {shared.paper_ids.length} papers
                            </span>
                          </div>
                          {shared.evidences[0] && (
                            <p className="mt-1 text-slate-500 dark:text-slate-400 line-clamp-2">&ldquo;{shared.evidences[0]}&rdquo;</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                  {discovery.research_capabilities.preliminary_gap_candidates.length > 0 && (
                    <div className="space-y-1.5 pt-1 border-t border-slate-100 dark:border-slate-800">
                      <span className="text-[10px] font-bold uppercase tracking-wider text-amber-600 dark:text-amber-400">
                        Preliminary Corpus Observations (Unverified)
                      </span>
                      {discovery.research_capabilities.preliminary_gap_candidates.slice(0, 3).map((gap, i) => (
                        <div key={i} className="rounded-xl border border-amber-200 dark:border-amber-900/60 bg-amber-50/70 dark:bg-amber-950/30 p-2 text-[10.5px] text-amber-900 dark:text-amber-200">
                          <p className="font-semibold">{gap.observation}</p>
                          <p className="mt-0.5 opacity-80">{gap.verification_note}</p>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </Panel>

      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onNodeClick={onNodeClick}
        onEdgeClick={onEdgeClick}
        onPaneClick={onPaneClick}
        fitView
        fitViewOptions={{ padding: 0.36 }}
        className="bg-gray-50 dark:bg-[#080E1A]"
        minZoom={0.2}
        maxZoom={3}
        proOptions={{ hideAttribution: true }}
      >
        <Background color={'#94A3B8'} gap={16} className="opacity-25" />
        <Controls className="bg-white dark:bg-[#0E172A] border-gray-200 dark:border-slate-800 rounded-xl shadow-lg fill-gray-600 dark:fill-slate-300" />
        <MiniMap
          nodeColor={(n: any) => (nodeColorMap[n.data.type as keyof typeof nodeColorMap] || nodeColorMap.Concept).bg}
          maskColor={'rgba(15, 23, 42, 0.6)'}
          className="bg-white dark:bg-[#0E172A] border-gray-200 dark:border-slate-800 rounded-xl shadow-lg"
        />
      </ReactFlow>

      {(graphLoading || graphError || graphItems.length === 0) && (
        <div className="absolute inset-0 z-10 flex items-center justify-center bg-slate-50/70 dark:bg-[#080E1A]/70 p-6 backdrop-blur-xs">
          <div className="rg-glass-elevated max-w-md rounded-2xl p-6 text-center">
            <Network className="mx-auto h-8 w-8 text-blue-600 dark:text-blue-400" />
            <h2 className="mt-3 text-base font-bold text-slate-900 dark:text-white">
              {graphLoading ? 'Loading indexed research graph…' : graphError ? 'Knowledge graph is unavailable' : 'Your graph is ready to grow'}
            </h2>
            <p className="mt-2 text-sm leading-6 text-slate-600 dark:text-slate-300">
              {graphLoading
                ? 'Loading verified entities and evidence-backed relationships from Neo4j.'
                : graphError || 'No consistent Knowledge Graph relationships are available yet in this scope. Upload or index papers in your workspace to build an evidence-backed graph.'}
            </p>
            {!graphLoading && (
              <div className="mt-4 flex justify-center gap-2">
                <button type="button" onClick={() => setActivePage('workspace')} className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700">
                  Go to Workspace
                </button>
                <button type="button" onClick={() => setActivePage('search')} className="rounded-lg border border-slate-200 dark:border-slate-700 px-4 py-2 text-sm font-semibold text-slate-700 dark:text-slate-200">
                  Search Papers
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── RIGHT SIDE PANEL: EDGE EVIDENCE INSPECTOR OR NODE INSPECTOR ── */}
      <AnimatePresence>
        {(selectedEdgeData || selectedNodeData) && (
          <motion.div
            initial={{ opacity: 0, x: 20 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: 20 }}
            className="rg-glass-elevated absolute bottom-6 right-6 top-20 sm:top-auto z-30 w-80 sm:w-96 max-h-[78vh] rounded-2xl p-5 space-y-4 flex flex-col transition-colors duration-200"
          >
            {selectedEdgeData ? (
              <>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <span className="text-[10px] font-mono font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-cyan-100 text-cyan-800 dark:bg-cyan-950/60 dark:text-cyan-300 border border-cyan-200 dark:border-cyan-800/60">
                      {selectedEdgeData.relation}
                    </span>
                    <h3 className="text-sm font-bold text-gray-900 dark:text-white mt-2 leading-snug">
                      {nodeById.get(selectedEdgeData.source)?.label || selectedEdgeData.source} →{' '}
                      {nodeById.get(selectedEdgeData.target)?.label || selectedEdgeData.target}
                    </h3>
                  </div>
                  <button
                    onClick={() => setSelectedEdgeId(null)}
                    className="p-1 rounded-lg text-gray-400 hover:bg-gray-100 dark:hover:text-white dark:hover:bg-slate-800"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                <div className="space-y-3 text-[12px] pt-2 border-t border-gray-100 dark:border-slate-800 text-gray-600 dark:text-slate-300 flex-1 overflow-y-auto">
                  <div>
                    <span className="text-[10px] uppercase font-bold text-slate-400 block mb-1">Supporting Source Passage</span>
                    <p className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 p-3 leading-relaxed text-slate-800 dark:text-slate-200">
                      {selectedEdgeData.evidence || 'Evidence text unavailable.'}
                    </p>
                  </div>
                  <div className="grid grid-cols-2 gap-2 text-[11px]">
                    <div className="rounded-lg bg-slate-50 dark:bg-slate-900/70 p-2">
                      <span className="block text-[9.5px] font-bold uppercase text-slate-400">Source Paper</span>
                      <span className="font-semibold text-slate-800 dark:text-slate-200 line-clamp-2">
                        {(selectedEdgeData.paperId && paperTitleById.get(selectedEdgeData.paperId)) || selectedEdgeData.paperId || 'Verified Paper'}
                      </span>
                    </div>
                    <div className="rounded-lg bg-slate-50 dark:bg-slate-900/70 p-2">
                      <span className="block text-[9.5px] font-bold uppercase text-slate-400">Provenance</span>
                      <span className="font-semibold text-slate-800 dark:text-slate-200">
                        {selectedEdgeData.page != null ? `Page ${selectedEdgeData.page}` : 'Metadata/Abstract'}
                        {selectedEdgeData.section ? ` · ${selectedEdgeData.section}` : ''}
                      </span>
                      {selectedEdgeData.confidence != null && (
                        <span className="block text-[10px] text-slate-400">
                          Conf: {Math.round(Number(selectedEdgeData.confidence) * 100)}%
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                <div className="pt-3 border-t border-gray-100 dark:border-slate-800 flex items-center gap-2">
                  {selectedEdgeData.paperId && (
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedPaperId(selectedEdgeData.paperId!);
                        setActivePage('details');
                      }}
                      className="flex-1 py-2 px-3 bg-gray-50 dark:bg-slate-800 hover:bg-gray-100 dark:hover:bg-slate-700 text-gray-900 dark:text-white text-[12px] font-semibold rounded-xl border border-gray-200 dark:border-slate-700 flex items-center justify-center gap-1.5"
                    >
                      <FileText className="w-3.5 h-3.5" />
                      <span>Open Paper</span>
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      setSearchQuery(
                        `Explain the relationship ${nodeById.get(selectedEdgeData.source)?.label || ''} ${selectedEdgeData.relation} ${nodeById.get(selectedEdgeData.target)?.label || ''} based on indexed passages.`,
                      );
                      setActivePage('chat');
                    }}
                    className="flex-1 py-2 px-3 bg-blue-600 hover:bg-blue-500 text-white text-[12px] font-bold rounded-xl shadow-md flex items-center justify-center gap-1.5"
                  >
                    <MessageSquare className="w-3.5 h-3.5" />
                    <span>Ask AI</span>
                  </button>
                </div>
              </>
            ) : selectedNodeData && (
              <>
                <div className="flex items-start justify-between">
                  <div>
                    <span className="text-[10px] font-mono font-bold uppercase tracking-wider px-2 py-0.5 rounded bg-blue-100 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300 border border-blue-200 dark:border-blue-800/60">
                      {selectedNodeData.type}
                    </span>
                    <h3 className="text-lg font-bold text-gray-900 dark:text-white mt-1.5 leading-snug">
                      {selectedNodeData.label}
                    </h3>
                  </div>
                  <button
                    onClick={() => setSelectedNodeId(null)}
                    className="p-1 rounded-lg text-gray-400 hover:bg-gray-100 dark:hover:text-white dark:hover:bg-slate-800 transition-colors"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                <div className="space-y-3 text-[12px] pt-2 border-t border-gray-100 dark:border-slate-800 text-gray-600 dark:text-slate-300 flex-1 overflow-y-auto">
                  {selectedNodeData.aliases && selectedNodeData.aliases.length > 1 && (
                    <div>
                      <span className="text-gray-500 dark:text-slate-400 block text-[10px] uppercase font-bold">Known Aliases:</span>
                      <div className="flex flex-wrap gap-1 mt-1">
                        {selectedNodeData.aliases.slice(0, 6).map(al => (
                          <span key={al} className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[10.5px] font-medium">
                            {al}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {connectedNodeEdges.length > 0 && (
                    <div>
                      <span className="text-gray-500 dark:text-slate-400 block text-[10px] uppercase font-bold mb-1">
                        Verified Relationships ({connectedNodeEdges.length}) — click for evidence:
                      </span>
                      <div className="space-y-1.5">
                        {connectedNodeEdges.slice(0, 10).map(edge => {
                          const otherId = edge.source === selectedNodeData.id ? edge.target : edge.source;
                          const otherLabel = nodeById.get(otherId)?.label || otherId;
                          return (
                            <button
                              key={edge.id}
                              type="button"
                              onClick={() => {
                                setSelectedNodeId(null);
                                setSelectedEdgeId(edge.id);
                              }}
                              className="w-full text-left rounded-xl border border-slate-200 dark:border-slate-700/80 bg-slate-50 dark:bg-slate-900/70 hover:border-blue-400 p-2 text-[11px] transition"
                            >
                              <div className="font-semibold text-slate-800 dark:text-slate-100">
                                <span className="text-blue-600 dark:text-blue-400">{edge.relation}</span> → {otherLabel}
                              </div>
                              {edge.evidence && (
                                <p className="mt-0.5 text-[10.5px] text-slate-500 dark:text-slate-400 line-clamp-2">&ldquo;{edge.evidence}&rdquo;</p>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>

                {/* Action buttons */}
                <div className="pt-3 border-t border-gray-100 dark:border-slate-800 flex flex-wrap items-center gap-2">
                  <button
                    onClick={() => {
                      if (selectedNodeData.paperId) {
                        setSelectedPaperId(selectedNodeData.paperId);
                        setActivePage('details');
                      } else {
                        setSearchQuery(selectedNodeData.label);
                        setActivePage('search');
                      }
                    }}
                    className="flex-1 py-2 px-3 bg-gray-50 dark:bg-slate-800 hover:bg-gray-100 dark:hover:bg-slate-700 text-gray-900 dark:text-white text-[12px] font-semibold rounded-xl border border-gray-200 dark:border-slate-700 flex items-center justify-center gap-1.5 transition-colors"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                    <span>{selectedNodeData.paperId ? 'Open Paper' : 'Search'}</span>
                  </button>

                  <button
                    onClick={() => {
                      setSearchQuery(`Explain the role of "${selectedNodeData.label}" in our workspace research papers, citing supporting passages and graph relationships.`);
                      setActivePage('chat');
                    }}
                    className="flex-1 py-2 px-3 bg-blue-600 hover:bg-blue-500 text-white text-[12px] font-bold rounded-xl shadow-md flex items-center justify-center gap-1.5 transition-colors"
                  >
                    <MessageSquare className="w-3.5 h-3.5" />
                    <span>Ask AI</span>
                  </button>
                </div>
              </>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
};

export const KnowledgeGraphPage: React.FC = () => (
  <div className="w-full h-[calc(100vh-56px)]">
    <ReactFlowProvider>
      <GraphCanvas />
    </ReactFlowProvider>
  </div>
);
