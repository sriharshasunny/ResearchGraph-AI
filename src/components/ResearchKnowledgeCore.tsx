import React, { useEffect, useRef, useState, useCallback } from 'react';
import * as THREE from 'three';
import { useApp } from '../context/AppContext';
import { GLOBE_RAW_BASE64 } from './researchGraphGlobeRaw';
import type { PageType } from '../types';
import {
  Network,
  Sparkles,
  Layers,
  Link2,
  FileText,
  Users,
  Database,
  RotateCcw
} from 'lucide-react';

interface ResearchKnowledgeCoreProps {
  onNavigate?: (target: string) => void;
  searchBarRef?: React.RefObject<HTMLElement | null>;
  searchButtonRef?: React.RefObject<HTMLElement | null>;
}

interface EarthCanvasBundle {
  day: HTMLCanvasElement;
  spec: HTMLCanvasElement;
  night: HTMLCanvasElement;
  cloud: HTMLCanvasElement;
}

const earthCanvasCache: Record<string, EarthCanvasBundle> = {};

interface CorePerfProfile {
  tier: 'lite' | 'balanced' | 'high';
  dprCap: number;
  antialias: boolean;
  precision: 'highp' | 'mediump';
  texW: number;
  texH: number;
  earthWSeg: number;
  earthHSeg: number;
  cloudWSeg: number;
  cloudHSeg: number;
  dustCount: number;
  maxAniso: number;
  useGlowFilter: boolean;
}

function detectCorePerfProfile(): CorePerfProfile {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return {
      tier: 'balanced',
      dprCap: 1.25,
      antialias: true,
      precision: 'mediump',
      texW: 640,
      texH: 320,
      earthWSeg: 64,
      earthHSeg: 48,
      cloudWSeg: 48,
      cloudHSeg: 36,
      dustCount: 54,
      maxAniso: 2,
      useGlowFilter: true,
    };
  }
  let gpu = '';
  try {
    const probe = document.createElement('canvas');
    const gl = probe.getContext('webgl2') || probe.getContext('webgl');
    const dbg = gl?.getExtension('WEBGL_debug_renderer_info');
    if (dbg && gl) {
      gpu = String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || '').toLowerCase();
    }
    gl?.getExtension('WEBGL_lose_context')?.loseContext();
  } catch {
    // Fallback to CPU/memory heuristics when WebGL probe is restricted
  }
  const cores = navigator.hardwareConcurrency || 4;
  const mem = (navigator as Navigator & { deviceMemory?: number }).deviceMemory || 8;
  const rawDpr = window.devicePixelRatio || 1;
  const isSoft = /swiftshader|llvmpipe|software|basic render/i.test(gpu);
  const isIntegrated = /intel|uhd|hd graphics|iris|vega|mali|adreno|powervr/i.test(gpu);
  const isDiscrete = /nvidia|geforce|rtx|gtx|radeon rx|radeon pro|arc a/i.test(gpu);

  if (isSoft || cores <= 4 || mem <= 4 || isIntegrated) {
    return {
      tier: 'lite',
      dprCap: Math.min(rawDpr, 1.25),
      antialias: true,
      precision: 'highp',
      texW: 1024,
      texH: 512,
      earthWSeg: 64,
      earthHSeg: 48,
      cloudWSeg: 48,
      cloudHSeg: 36,
      dustCount: 40,
      maxAniso: 2,
      useGlowFilter: false,
    };
  }
  if (isDiscrete && cores >= 8 && mem >= 8) {
    return {
      tier: 'high',
      dprCap: Math.min(rawDpr, 2.0),
      antialias: true,
      precision: 'highp',
      texW: 2048,
      texH: 1024,
      earthWSeg: 96,
      earthHSeg: 64,
      cloudWSeg: 64,
      cloudHSeg: 48,
      dustCount: 75,
      maxAniso: 8,
      useGlowFilter: true,
    };
  }
  return {
    tier: 'balanced',
    dprCap: Math.min(rawDpr, 1.5),
    antialias: true,
    precision: 'highp',
    texW: 1536,
    texH: 768,
    earthWSeg: 72,
    earthHSeg: 52,
    cloudWSeg: 56,
    cloudHSeg: 40,
    dustCount: 54,
    maxAniso: 4,
    useGlowFilter: true,
  };
}

export const ResearchKnowledgeCore: React.FC<ResearchKnowledgeCoreProps> = ({ onNavigate, searchBarRef, searchButtonRef }) => {
  const { setActivePage, setSearchQuery } = useApp();
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  const handleAction = useCallback((page: string) => {
    if (onNavigate) onNavigate(page);
    else setActivePage(page as PageType);
  }, [onNavigate, setActivePage]);

  const handleSearch = useCallback((term: string) => {
    if (onNavigate) onNavigate(term);
    else {
      setSearchQuery(term);
      setActivePage('search');
    }
  }, [onNavigate, setSearchQuery, setActivePage]);

  // 7 HUD Navigation Pills — arranged strictly on the RIGHT side of the 3D Earth Globe
  const pillDefs = [
    {
      id: 'papers',
      name: 'Research Papers',
      tag: '204M+',
      color: '#38bdf8',
      icon: FileText,
      action: () => handleAction('search')
    },
    {
      id: 'authors',
      name: 'Authors',
      tag: '12.4M+',
      color: '#14b8a6',
      icon: Users,
      action: () => handleSearch('Research authors')
    },
    {
      id: 'graph',
      name: 'Knowledge Graph',
      tag: 'AI-Core',
      color: '#10b981',
      icon: Network,
      action: () => handleAction('graph')
    },
    {
      id: 'insights',
      name: 'AI Insights',
      tag: 'Consensus',
      color: '#a855f7',
      icon: Sparkles,
      action: () => handleAction('chat')
    },
    {
      id: 'concepts',
      name: 'Concepts',
      tag: '1.8M+',
      color: '#818cf8',
      icon: Layers,
      action: () => handleSearch('Ontological concepts')
    },
    {
      id: 'datasets',
      name: 'Datasets',
      tag: '85K+',
      color: '#f59e0b',
      icon: Database,
      action: () => handleSearch('Empirical datasets')
    },
    {
      id: 'citations',
      name: 'Citations',
      tag: '1.24B+',
      color: '#ec4899',
      icon: Link2,
      action: () => handleAction('graph')
    }
  ];

  const [pillPositions, setPillPositions] = useState<
    Record<string, { x: number; y: number; startX: number; startY: number; ax: number; ay: number }>
  >({});
  const [perf] = useState<CorePerfProfile>(detectCorePerfProfile);
  const [useSvgGlow, setUseSvgGlow] = useState<boolean>(() => perf.useGlowFilter);
  const svgBeaconRefs = useRef<Record<string, {
    lineGlow?: SVGLineElement | null;
    lineMain?: SVGLineElement | null;
    halo?: SVGCircleElement | null;
    midDot?: SVGCircleElement | null;
    coreDot?: SVGCircleElement | null;
  }>>({});

  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    if (!container || !canvas) return;

    let activeDpr = perf.dprCap;
    let W = container.clientWidth || 640;
    let H = container.clientHeight || 450;

    // ── WebGL Renderer: Adaptive GPU Tier + Full Alpha Transparency ──
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas,
        antialias: perf.antialias,
        alpha: true,
        powerPreference: 'high-performance',
        precision: perf.precision,
        stencil: false
      });
    } catch {
      return;
    }

    renderer.setSize(W, H);
    renderer.setPixelRatio(activeDpr);
    renderer.setClearColor(0x000000, 0); // 100% transparent clear
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;

    const scene = new THREE.Scene();
    scene.background = null;

    const camera = new THREE.PerspectiveCamera(38, W / H, 0.1, 100);
    camera.position.set(0, 0.08, 5.2);
    camera.lookAt(0, 0, 0);

    // ── Lighting (Natural Sun & Soft Sky Fill) ──
    const sunDir = new THREE.Vector3(-0.62, 0.38, 0.69).normalize();
    const sunLight = new THREE.DirectionalLight(0xfff5e6, 1.6);
    sunLight.position.copy(sunDir).multiplyScalar(20);
    scene.add(sunLight);

    const ambientLight = new THREE.AmbientLight(0xdde8ff, 0.65);
    scene.add(ambientLight);

    const spaceBackLight = new THREE.DirectionalLight(0x38bdf8, 0.45);
    spaceBackLight.position.set(4, -2, -6);
    scene.add(spaceBackLight);

    // Canvas texture helpers
    const mkc = (w: number, h: number) => {
      const c = document.createElement('canvas');
      c.width = w; c.height = h;
      return c;
    };
    const maxAniso = Math.min(renderer.capabilities.getMaxAnisotropy(), perf.maxAniso);
    const tex = (c: HTMLCanvasElement) => {
      const t = new THREE.CanvasTexture(c);
      t.anisotropy = maxAniso;
      return t;
    };

    const glowT = (() => {
      const c = mkc(128, 128), x = c.getContext('2d')!;
      const g = x.createRadialGradient(64, 64, 0, 64, 64, 64);
      g.addColorStop(0, 'rgba(255,255,255,1)');
      g.addColorStop(0.25, 'rgba(255,255,255,0.5)');
      g.addColorStop(1, 'rgba(255,255,255,0)');
      x.fillStyle = g;
      x.fillRect(0, 0, 128, 128);
      return tex(c);
    })();

    const spr = (map: THREE.Texture, col: number, sc: number, op: number, par?: THREE.Object3D) => {
      const m = new THREE.Sprite(
        new THREE.SpriteMaterial({
          map,
          color: col,
          transparent: true,
          opacity: op,
          depthWrite: false,
          blending: THREE.AdditiveBlending
        })
      );
      m.scale.set(sc, sc, 1);
      (par || scene).add(m);
      return m;
    };

    // ─────────────────────────────────────────────────────────────
    // 1. NATURAL, PHOTOREALISTIC EARTH GLOBE FROM LANDING PAGE
    // ─────────────────────────────────────────────────────────────
    const D2R = Math.PI / 180;
    const rnd = (a: number, b: number) => a + Math.random() * (b - a);
    const cl = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));
    const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
    const sm = (a: number, b: number, x: number) => {
      x = cl((x - a) / (b - a), 0, 1);
      return x * x * (3 - 2 * x);
    };

    // 3D Noise helpers for natural continental biomes and clouds
    const hs = (x: number, y: number, z: number) => {
      let h = Math.imul(x, 374761393) ^ Math.imul(y, 668265263) ^ Math.imul(z, 1274126177);
      h = Math.imul(h ^ (h >>> 13), 1274126177);
      return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
    };

    const vn = (x: number, y: number, z: number) => {
      const ix = Math.floor(x), iy = Math.floor(y), iz = Math.floor(z);
      const fx = x - ix, fy = y - iy, fz = z - iz;
      const ux = fx * fx * (3 - 2 * fx), uy = fy * fy * (3 - 2 * fy), uz = fz * fz * (3 - 2 * fz);
      const a = lerp(lerp(hs(ix, iy, iz), hs(ix + 1, iy, iz), ux), lerp(hs(ix, iy + 1, iz), hs(ix + 1, iy + 1, iz), ux), uy);
      const b = lerp(lerp(hs(ix, iy, iz + 1), hs(ix + 1, iy, iz + 1), ux), lerp(hs(ix, iy + 1, iz + 1), hs(ix + 1, iy + 1, iz + 1), ux), uy);
      return lerp(a, b, uz);
    };

    const fbm = (x: number, y: number, z: number, oct: number) => {
      let s = 0, a = 0.5;
      for (let i = 0; i < oct; i++) {
        s += a * vn(x, y, z);
        x *= 2.02; y *= 2.02; z *= 2.02;
        a *= 0.5;
      }
      return s;
    };

    // Decode raster landmask from the high-resolution dataset
    const MW = 1440, MH = 720;
    const raw = atob(GLOBE_RAW_BASE64);
    const land = new Uint8Array(MW * MH);
    for (let i = 0; i < MW * MH; i++) {
      land[i] = (raw.charCodeAt(i >> 3) >> (7 - (i & 7))) & 1;
    }

    const landAt = (u: number, v: number) => {
      const x = u * MW - 0.5, y = cl(v * MH - 0.5, 0, MH - 1);
      const x0 = Math.floor(x), y0 = Math.floor(y);
      const fx = x - x0, fy = y - y0;
      const X0 = ((x0 % MW) + MW) % MW, X1 = (X0 + 1) % MW, Y1 = Math.min(MH - 1, y0 + 1);
      return lerp(lerp(land[y0 * MW + X0], land[y0 * MW + X1], fx), lerp(land[Y1 * MW + X0], land[Y1 * MW + X1], fx), fy);
    };

    // Coastal bathymetry blur
    const blur = (a: Float32Array, w: number, h: number, r: number) => {
      const t = new Float32Array(a.length);
      for (let y = 0; y < h; y++) {
        let s = 0;
        for (let k = -r; k <= r; k++) s += a[y * w + ((k + w) % w)];
        for (let x = 0; x < w; x++) {
          t[y * w + x] = s / (2 * r + 1);
          s += a[y * w + ((x + r + 1) % w)] - a[y * w + ((x - r + w) % w)];
        }
      }
      const o = new Float32Array(a.length);
      for (let x = 0; x < w; x++) {
        let s = 0;
        for (let k = -r; k <= r; k++) s += t[Math.min(h - 1, Math.max(0, k)) * w + x];
        for (let y = 0; y < h; y++) {
          o[y * w + x] = s / (2 * r + 1);
          s += t[Math.min(h - 1, y + r + 1) * w + x] - t[Math.max(0, y - r) * w + x];
        }
      }
      return o;
    };

    const BW = 360, BH = 180;
    let bl = new Float32Array(BW * BH);
    for (let j = 0; j < BH; j++) {
      for (let i = 0; i < BW; i++) bl[j * BW + i] = landAt((i + 0.5) / BW, (j + 0.5) / BH);
    }
    bl = blur(bl, BW, BH, 3);

    const samp = (a: Float32Array, w: number, h: number, u: number, v: number) => {
      const x = u * w - 0.5, y = cl(v * h - 0.5, 0, h - 1);
      const x0 = Math.floor(x), y0 = Math.floor(y);
      const fx = x - x0, fy = y - y0;
      const X0 = ((x0 % w) + w) % w, X1 = (X0 + 1) % w, Y1 = Math.min(h - 1, y0 + 1);
      return lerp(lerp(a[y0 * w + X0], a[y0 * w + X1], fx), lerp(a[Y1 * w + X0], a[Y1 * w + X1], fx), fy);
    };

    // Major global research hubs and metropolitan centers
    const CITIES = [
      [40, -74], [34, -118], [19, -99], [-23, -46], [-34, -58],
      [51, 0], [48, 2], [52, 13], [30, 31], [19, 73], [28, 77],
      [31, 121], [35, 139], [37, 127], [-34, 151], [6, 3], [-26, 28],
      [55, 37], [41, 29], [23, 113], [1, 104], [-12, -77], [4, -74],
      [45, -73], [41, -87], [29, -95], [25, -80], [60, 10], [35, 51],
      [9, -79], [-33, -70], [49, -123], [38, -122], [43, -79], [-1, 36],
      [39, 116], [13, 100], [22, 114], [-6, 106], [14, 121]
    ];

    // Landing Page Realistic Procedural Earth Generator (cached per resolution tier)
    const mkLandingEarth = () => {
      const cacheKey = `${perf.texW}x${perf.texH}`;
      const cached = earthCanvasCache[cacheKey];
      if (cached) {
        return {
          day: tex(cached.day),
          spec: tex(cached.spec),
          night: tex(cached.night),
          cloud: tex(cached.cloud),
        };
      }

      const TW = perf.texW, TH = perf.texH;
      const SW = Math.max(256, TW >> 1), SH = Math.max(128, TH >> 1);
      const c = mkc(TW, TH), x = c.getContext('2d')!;
      const im = x.createImageData(TW, TH), d = im.data;
      const cs = mkc(SW, SH), xs = cs.getContext('2d')!;
      const is = xs.createImageData(SW, SH), ds = is.data;

      for (let j = 0; j < TH; j++) {
        const v = (j + 0.5) / TH, lat = (0.5 - v) * Math.PI;
        const cla = Math.cos(lat), sla = Math.sin(lat);
        const la = Math.abs(lat) / D2R;

        for (let i = 0; i < TW; i++) {
          const u = (i + 0.5) / TW, lon = (u - 0.5) * 2 * Math.PI;
          const px = Math.cos(lon) * cla, pz = -Math.sin(lon) * cla;
          const a = sm(0.35, 0.65, landAt(u, v));
          const n1 = fbm(px * 5 + 3, sla * 5, pz * 5, 4);
          const n3 = fbm(px * 2.2, sla * 2.2, pz * 2.2 + 9, 3);
          let r: number, g: number, b: number;

          const sh = sm(0, 0.55, samp(bl, BW, BH, u, v));
          const ob = 0.8 + 0.4 * fbm(px * 8, sla * 8, pz * 8, 2);
          const oi = sm(72, 82, la + (n1 - 0.5) * 10) * 0.9;

          let orr = lerp(6, 24, sh) * ob;
          let og = lerp(26, 96, sh) * ob;
          let obb = lerp(62, 130, sh) * ob;
          orr = lerp(orr, 235, oi);
          og = lerp(og, 240, oi);
          obb = lerp(obb, 248, oi);

          if (a > 0.01) {
            const n2 = fbm(px * 12, sla * 12 + 7, pz * 12, 3);
            const ice = sm(58, 70, la + (n1 - 0.5) * 16);
            const des = Math.exp(-Math.pow((la - 24) / 10, 2)) * sm(0.38, 0.58, n3) * (1 - ice);
            const mt = sm(0.58, 0.72, n2) * 0.7;
            const trop = sm(30, 5, la);
            const bor = sm(45, 62, la);
            const k = 0.8 + 0.4 * n1;

            r = lerp(lerp(78, 34, trop), 52, bor) * k;
            g = lerp(lerp(104, 86, trop), 82, bor) * k;
            b = lerp(lerp(58, 40, trop), 64, bor) * k;

            r = lerp(r, 198, des);
            g = lerp(g, 166, des);
            b = lerp(b, 112, des);
            r = lerp(r, 118, mt);
            g = lerp(g, 104, mt);
            b = lerp(b, 92, mt);
            r = lerp(r, 236, ice);
            g = lerp(g, 242, ice);
            b = lerp(b, 250, ice);

            r = lerp(orr, r, a);
            g = lerp(og, g, a);
            b = lerp(obb, b, a);
          } else {
            r = orr; g = og; b = obb;
          }

          const p = (j * TW + i) * 4;
          d[p] = r; d[p + 1] = g; d[p + 2] = b; d[p + 3] = 255;
        }
      }
      x.putImageData(im, 0, 0);

      // Ocean Specular Map
      for (let j = 0; j < SH; j++) {
        for (let i = 0; i < SW; i++) {
          const p = (j * SW + i) * 4;
          const o = landAt((i + 0.5) / SW, (j + 0.5) / SH) > 0.5 ? 0 : 255;
          ds[p] = ds[p + 1] = ds[p + 2] = o;
          ds[p + 3] = 255;
        }
      }
      xs.putImageData(is, 0, 0);

      // Golden Research City Lights on Night Side
      const cn = mkc(TW, TH), xn = cn.getContext('2d')!;
      xn.fillStyle = '#000';
      xn.fillRect(0, 0, TW, TH);
      xn.globalCompositeOperation = 'lighter';
      const cityMul = TW / 1024;
      const cen = CITIES.map(q => [q[0], q[1], Math.round(90 * cityMul)]);
      let tr = 0;
      while (cen.length < 150 && tr++ < 3000) {
        const la = Math.asin(rnd(-1, 1)) / D2R, lo = rnd(-180, 180);
        if (Math.abs(la) < 62 && landAt((lo + 180) / 360, (90 - la) / 180) > 0.5) {
          cen.push([la, lo, Math.round(40 * cityMul)]);
        }
      }
      cen.forEach(q => {
        for (let k = 0; k < q[2]; k++) {
          const la = q[0] + (Math.random() + Math.random() + Math.random() - 1.5) * 3.2;
          const lo = q[1] + (Math.random() + Math.random() + Math.random() - 1.5) * 4.2;
          if (landAt((lo + 180) / 360, (90 - la) / 180) < 0.5) continue;
          xn.fillStyle = `rgba(255, ${190 + (rnd(0, 50) | 0)}, ${110 + (rnd(0, 60) | 0)}, ${rnd(0.35, 0.9)})`;
          const s = rnd(1, 2.2) * Math.max(0.75, cityMul);
          xn.fillRect(((lo + 180) / 360) * TW, ((90 - la) / 180) * TH, s, s);
        }
      });

      // Natural Atmospheric Swirling Clouds
      const cc = mkc(TW, TH), xc = cc.getContext('2d')!;
      const ic = xc.createImageData(TW, TH), dc = ic.data;
      const cloudOctA = perf.tier === 'lite' ? 4 : 5;
      const cloudOctB = perf.tier === 'lite' ? 2 : 3;
      for (let j = 0; j < TH; j++) {
        const lat = (0.5 - (j + 0.5) / TH) * Math.PI;
        const cla = Math.cos(lat), sla = Math.sin(lat);
        for (let i = 0; i < TW; i++) {
          const lon = ((i + 0.5) / TW - 0.5) * 2 * Math.PI;
          const px = Math.cos(lon) * cla, pz = -Math.sin(lon) * cla;
          const n = fbm(px * 3 + 1.7, sla * 3.4, pz * 3, cloudOctA);
          const w = fbm(px * 9, sla * 9, pz * 9, cloudOctB);
          const al = sm(0.5, 0.74, n + (w - 0.5) * 0.25);
          const p = (j * TW + i) * 4;
          dc[p] = dc[p + 1] = dc[p + 2] = 255;
          dc[p + 3] = al * 215;
        }
      }
      xc.putImageData(ic, 0, 0);

      earthCanvasCache[cacheKey] = { day: c, spec: cs, night: cn, cloud: cc };
      return { day: tex(c), spec: tex(cs), night: tex(cn), cloud: tex(cc) };
    };

    const E = mkLandingEarth();

    const masterGlobe = new THREE.Group();
    scene.add(masterGlobe);

    const spinGroup = new THREE.Group();
    masterGlobe.add(spinGroup);

    // Globe radius (0.74 proportion blends with hero banner)
    const GLOBE_R = 0.74;

    // Photorealistic Earth Shader identical to landing page
    const earthMat = new THREE.ShaderMaterial({
      uniforms: {
        dayT: { value: E.day },
        nightT: { value: E.night },
        specT: { value: E.spec },
        sun: { value: sunDir }
      },
      vertexShader: `
        varying vec2 vUv;
        varying vec3 vN, vP;
        void main() {
          vUv = uv;
          vN = normalize(mat3(modelMatrix) * normal);
          vec4 w = modelMatrix * vec4(position, 1.0);
          vP = w.xyz;
          gl_Position = projectionMatrix * viewMatrix * w;
        }
      `,
      fragmentShader: `
        uniform sampler2D dayT, nightT, specT;
        uniform vec3 sun;
        varying vec2 vUv;
        varying vec3 vN, vP;
        void main() {
          vec3 N = normalize(vN);
          vec3 Vv = normalize(cameraPosition - vP);
          float nd = dot(N, sun);

          // Ambient daylight baseline so the shaded side is softly lit by alpine mountain sky:
          float lit = smoothstep(-0.25, 0.4, nd);
          float dif = max(nd, 0.0);
          float ambient = 0.56 + 0.14 * max(0.0, dot(N, vec3(0.0, 1.0, 0.0)));

          vec3 day = texture2D(dayT, vUv).rgb;
          vec3 nl = texture2D(nightT, vUv).rgb;
          float sp = texture2D(specT, vUv).r;

          vec3 lightColor = mix(vec3(0.75, 0.85, 1.0), vec3(1.0, 0.96, 0.9), lit);
          vec3 col = day * (ambient + 0.85 * dif) * lightColor;

          // Soft golden research city lights visible on the shaded hemisphere:
          col += nl * (1.0 - lit) * 1.15;

          // Ocean specular glint
          vec3 H = normalize(sun + Vv);
          col += vec3(0.9, 0.95, 1.0) * pow(max(dot(N, H), 0.0), 160.0) * sp * 0.55 * step(-0.05, nd);

          // Natural atmospheric limb Fresnel directly on Earth's surface (No outer mesh, zero black ring):
          float f = pow(1.0 - max(dot(N, Vv), 0.0), 3.0);
          col += vec3(0.32, 0.62, 1.0) * f * (0.35 + 0.85 * smoothstep(-0.25, 0.5, nd));

          gl_FragColor = vec4(col, 1.0);
        }
      `
    });

    const earthMesh = new THREE.Mesh(new THREE.SphereGeometry(GLOBE_R, perf.earthWSeg, perf.earthHSeg), earthMat);
    spinGroup.add(earthMesh);

    // Natural Clouds Layer from landing page
    const cloudsMesh = new THREE.Mesh(
      new THREE.SphereGeometry(GLOBE_R * 1.012, perf.cloudWSeg, perf.cloudHSeg),
      new THREE.MeshLambertMaterial({
        map: E.cloud,
        transparent: true,
        depthWrite: false,
        opacity: 0.65,
        blending: THREE.AdditiveBlending
      })
    );
    spinGroup.add(cloudsMesh);

    // Subtle Ambient Research Constellation Particles (Twinkling subtle stars/dust across hero mountains)
    const DUST_COUNT = perf.dustCount;
    const dustGeo = new THREE.BufferGeometry();
    const dustPos = new Float32Array(DUST_COUNT * 3);
    const dustColors = new Float32Array(DUST_COUNT * 3);
    const dustPhases = new Float32Array(DUST_COUNT);
    for (let i = 0; i < DUST_COUNT; i++) {
      dustPos[i * 3] = (Math.random() - 0.45) * 11;
      dustPos[i * 3 + 1] = (Math.random() - 0.35) * 4.2;
      dustPos[i * 3 + 2] = rnd(0.2, 3.2);
      const isCyan = Math.random() > 0.45;
      dustColors[i * 3] = isCyan ? 0.38 : 0.98;
      dustColors[i * 3 + 1] = isCyan ? 0.78 : 0.82;
      dustColors[i * 3 + 2] = isCyan ? 1.0 : 0.45;
      dustPhases[i] = Math.random() * Math.PI * 2;
    }
    dustGeo.setAttribute('position', new THREE.BufferAttribute(dustPos, 3));
    dustGeo.setAttribute('color', new THREE.BufferAttribute(dustColors, 3));
    const dustMat = new THREE.PointsMaterial({
      size: 0.038,
      vertexColors: true,
      transparent: true,
      opacity: 0.62,
      blending: THREE.AdditiveBlending,
      depthWrite: false
    });
    const dustParticles = new THREE.Points(dustGeo, dustMat);
    scene.add(dustParticles);

    // ── Global Hub Beacons & Dynamic Citation Arcs ──
    const llToV3 = (lat: number, lon: number, r: number) => {
      const phi = (90 - lat) * D2R;
      const th = (lon + 180) * D2R;
      return new THREE.Vector3(
        -(r * Math.sin(phi) * Math.cos(th)),
        r * Math.cos(phi),
        r * Math.sin(phi) * Math.sin(th)
      );
    };

    const RESEARCH_CITIES = [
      [42.36, -71.09], // Boston (MIT/Harvard)
      [37.42, -122.17], // Stanford/SF
      [51.50, -0.12],  // London
      [52.20, 0.12],   // Cambridge
      [47.37, 8.54],   // ETH Zurich
      [48.85, 2.35],   // Paris
      [35.68, 139.76], // Tokyo
      [1.35, 103.82],  // Singapore
      [39.90, 116.40], // Beijing
      [-33.86, 151.21],// Sydney
      [40.71, -74.00], // New York
      [34.05, -118.24],// Los Angeles
      [19.07, 72.87],  // Mumbai
      [12.97, 77.59],  // Bengaluru
      [22.31, 114.16]  // Hong Kong
    ];

    const researchNodes: THREE.Vector3[] = RESEARCH_CITIES.map(c => llToV3(c[0], c[1], GLOBE_R));

    // Research Hub Beacons on Earth
    researchNodes.forEach((pos, i) => {
      const nodeSprite = spr(glowT, i % 3 === 0 ? 0x67e8f9 : 0xffd36a, 0.045, 0.9, spinGroup);
      nodeSprite.position.copy(pos).multiplyScalar(1.012);
    });

    // Dynamic Citation Arcs
    const arcCurves: THREE.QuadraticBezierCurve3[] = [];
    const photonBeads: THREE.Mesh[] = [];

    const cityPairs = [
      [0, 1], [0, 2], [1, 2], [2, 3], [2, 4], [4, 5],
      [2, 6], [6, 7], [7, 8], [7, 9], [1, 11], [0, 10],
      [2, 12], [7, 13], [8, 14]
    ];

    cityPairs.forEach(([iA, iB]) => {
      const pA = researchNodes[iA];
      const pB = researchNodes[iB];
      const mid = new THREE.Vector3().addVectors(pA, pB).multiplyScalar(0.5);
      const dist = pA.distanceTo(pB);
      mid.normalize().multiplyScalar(GLOBE_R * (1.06 + dist * 0.12));

      const curve = new THREE.QuadraticBezierCurve3(pA, mid, pB);
      arcCurves.push(curve);

      const pts = curve.getPoints(20);
      const arcGeo = new THREE.BufferGeometry().setFromPoints(pts);
      const arcMat = new THREE.LineBasicMaterial({
        color: 0x67e8f9,
        transparent: true,
        opacity: 0.45,
        blending: THREE.AdditiveBlending
      });
      spinGroup.add(new THREE.Line(arcGeo, arcMat));

      const bead = new THREE.Mesh(
        new THREE.SphereGeometry(0.016, 6, 6),
        new THREE.MeshBasicMaterial({ color: 0xffffff })
      );
      spinGroup.add(bead);
      photonBeads.push(bead);
    });

    // ─────────────────────────────────────────────────────────────
    // 2. REPLICATED HIGH-FIDELITY BIRD WITH ENHANCED VISUAL EFFECTS
    // ─────────────────────────────────────────────────────────────
    const featherTex = (base: string, tip: string, frac: number) => {
      const c = mkc(64, 256), x = c.getContext('2d')!;
      x.beginPath();
      x.moveTo(30, 256);
      x.bezierCurveTo(2, 200, 4, 60, 32, 2);
      x.bezierCurveTo(60, 60, 62, 200, 34, 256);
      x.closePath();
      const g = x.createLinearGradient(0, 0, 0, 256);
      g.addColorStop(0, tip);
      g.addColorStop(frac, tip);
      g.addColorStop(Math.min(1, frac + 0.04), base);
      g.addColorStop(1, base);
      x.fillStyle = g;
      x.fill();
      x.save();
      x.clip();
      x.strokeStyle = 'rgba(20,30,50,0.3)';
      x.lineWidth = 1;
      for (let i = 0; i < 72; i++) {
        const y = 4 + i * 3.6;
        x.beginPath(); x.moveTo(32, y); x.lineTo(2, y - 24);
        x.moveTo(32, y); x.lineTo(62, y - 24);
        x.stroke();
      }
      x.restore();
      x.strokeStyle = 'rgba(255,255,255,0.5)';
      x.lineWidth = 2;
      x.beginPath(); x.moveTo(32, 256); x.lineTo(32, 6); x.stroke();
      return tex(c);
    };

    const fmat = (t: THREE.Texture) => new THREE.MeshStandardMaterial({
      map: t, color: 0xd8dce4, alphaTest: 0.4, side: THREE.DoubleSide, roughness: 0.85, metalness: 0
    });
    const mPrim = fmat(featherTex('#262c3d', '#f4f6fa', 0.12));
    const mSec = fmat(featherTex('#a9b4c6', '#f0f3f8', 0.07));
    const mCov = fmat(featherTex('#c4cdda', '#e4e9f0', 0.05));
    const mWht = fmat(featherTex('#f6f8fb', '#ffffff', 0.02));

    const fGeo = (w: number, L: number, cam: number) => {
      const g = new THREE.PlaneGeometry(w, L, 1, 4);
      g.translate(0, L / 2, 0);
      const p = g.attributes.position;
      for (let i = 0; i < p.count; i++) {
        const t = p.getY(i) / L;
        p.setZ(i, -cam * t * t);
      }
      g.rotateZ(-Math.PI / 2);
      g.rotateX(-Math.PI / 2);
      g.computeVertexNormals();
      return g;
    };

    const addF = (par: THREE.Group, mat: THREE.Material, w: number, L: number, cam: number, x: number, y: number, z: number, psi: number, flex: number) => {
      const pv = new THREE.Group();
      pv.position.set(x, y, z);
      pv.rotation.set(0, psi, flex);
      pv.add(new THREE.Mesh(fGeo(w, L, cam), mat));
      par.add(pv);
      return pv;
    };

    const mkWing = (s: number) => {
      const sh = new THREE.Group(), mir = new THREE.Group(), hand = new THREE.Group();
      mir.scale.x = s;
      sh.add(mir);
      hand.position.set(0.5, 0, 0);
      mir.add(hand);

      const arm = new THREE.Mesh(new THREE.SphereGeometry(1, 12, 8), mCov);
      arm.scale.set(0.30, 0.04, 0.11);
      arm.position.set(0.26, 0.012, 0.03);
      mir.add(arm);

      const fan: Array<{ pv: THREE.Group; psi: number; k: number }> = [];
      for (let i = 0; i < 10; i++) {
        const x = 0.46 - i * 0.047;
        addF(mir, mSec, 0.08, 0.5 - 0.012 * i, 0.04, x, 0, -0.02, 1.28 + i * 0.012, 0);
        addF(mir, mCov, 0.075, 0.22, 0.03, x + 0.01, 0.007, 0.05, 1.24 + i * 0.012, 0);
      }
      for (let i = 0; i < 3; i++) addF(mir, mWht, 0.08, 0.34 - 0.02 * i, 0.03, 0.03 + i * 0.03, 0.004, -0.01, 1.4, 0);
      for (let i = 0; i < 8; i++) addF(mir, mCov, 0.06, 0.13, 0.02, 0.06 + i * 0.05, 0.012, 0.085, 1.15 + i * 0.015, 0);
      for (let i = 0; i < 3; i++) addF(mir, mSec, 0.07, 0.28, 0.03, 0.015 + i * 0.025, 0.008, 0.03, 1.45, 0);

      for (let i = 0; i < 10; i++) {
        const psi = THREE.MathUtils.lerp(1.0, 0.12, i / 9);
        fan.push({ pv: addF(hand, i < 3 ? mSec : mPrim, 0.06, 0.44 + 0.025 * i, 0.03, i * 0.01, -0.002, 0, psi, 0), psi, k: i / 9 });
        if (i < 7) {
          fan.push({ pv: addF(hand, mCov, 0.06, 0.2, 0.03, i * 0.012, 0.007, 0.03, THREE.MathUtils.lerp(1.0, 0.12, (i + 2) / 9), 0), psi: THREE.MathUtils.lerp(1.0, 0.12, (i + 2) / 9), k: (i + 2) / 9 });
        }
      }
      addF(hand, mPrim, 0.03, 0.11, 0.01, 0, 0.006, 0.05, 0.02, 0.2);
      return { sh, hand, s, fan };
    };

    const birdRoot = new THREE.Group();
    birdRoot.rotation.order = 'YXZ';
    const birdBodyGroup = new THREE.Group();
    birdRoot.add(birdBodyGroup);

    const prof = [
      [0, -0.62], [0.03, -0.58], [0.08, -0.45], [0.13, -0.25],
      [0.16, -0.02], [0.155, 0.15], [0.125, 0.30], [0.08, 0.38], [0, 0.40]
    ].map(q => new THREE.Vector2(q[0], q[1]));
    const bgm = new THREE.LatheGeometry(prof, 28);
    bgm.scale(1, 1, 0.92);
    bgm.rotateX(Math.PI / 2);

    const nr = bgm.attributes.normal;
    const cols: number[] = [];
    for (let i = 0; i < nr.count; i++) {
      const k = THREE.MathUtils.smoothstep(0.1, 0.7, nr.getY(i));
      cols.push(
        THREE.MathUtils.lerp(0.9, 0.5, k),
        THREE.MathUtils.lerp(0.92, 0.56, k),
        THREE.MathUtils.lerp(0.96, 0.66, k)
      );
    }
    bgm.setAttribute('color', new THREE.Float32BufferAttribute(cols, 3));
    birdBodyGroup.add(new THREE.Mesh(bgm, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.8, metalness: 0 })));

    // Independent articulated Head & Neck pivot (allows realistic curious head turns & tilts while perched)
    const birdHeadGroup = new THREE.Group();
    birdHeadGroup.position.set(0, 0.045, 0.36);
    birdBodyGroup.add(birdHeadGroup);

    const hd = new THREE.Mesh(new THREE.SphereGeometry(0.092, 24, 16), new THREE.MeshStandardMaterial({ color: 0xe6ebf2, roughness: 0.78 }));
    hd.scale.set(1.0, 0.98, 1.24);
    hd.position.set(0, 0.005, 0.11);
    birdHeadGroup.add(hd);

    const mB = new THREE.MeshStandardMaterial({ color: 0xf0b020, roughness: 0.45, emissive: 0x503000, emissiveIntensity: 0.35 });
    const bk = new THREE.Mesh(new THREE.ConeGeometry(0.033, 0.21, 14).rotateX(Math.PI / 2), mB);
    bk.position.set(0, -0.02, 0.30);
    birdHeadGroup.add(bk);

    const birdEyeHighlights: THREE.Mesh[] = [];
    const birdEyelids: THREE.Mesh[] = [];
    const eyelidGeo = new THREE.SphereGeometry(0.021, 10, 8);
    const eyelidMat = new THREE.MeshStandardMaterial({ color: 0xd8dfe8, roughness: 0.85 });
    [-1, 1].forEach(s => {
      const ring = new THREE.Mesh(new THREE.SphereGeometry(0.026, 10, 8), new THREE.MeshStandardMaterial({ color: 0xf08a20 }));
      ring.position.set(s * 0.075, 0.024, 0.155);
      birdHeadGroup.add(ring);
      const ey = new THREE.Mesh(new THREE.SphereGeometry(0.018, 10, 8), new THREE.MeshStandardMaterial({ color: 0x080808, roughness: 0.18 }));
      ey.position.set(s * 0.085, 0.026, 0.16);
      birdHeadGroup.add(ey);
      const hl = new THREE.Mesh(new THREE.SphereGeometry(0.0055, 6, 6), new THREE.MeshBasicMaterial({ color: 0xffffff }));
      hl.position.set(s * 0.098, 0.033, 0.168);
      birdHeadGroup.add(hl);
      birdEyeHighlights.push(hl);
      const lid = new THREE.Mesh(eyelidGeo, eyelidMat);
      lid.position.set(s * 0.084, 0.026, 0.159);
      lid.scale.set(1, 0.01, 1);
      birdHeadGroup.add(lid);
      birdEyelids.push(lid);
    });

    // Articulated Tail Fan Group (spreads & pitches down as an airbrake on branch landing, bobs for balance when perched)
    const birdTailGroup = new THREE.Group();
    birdTailGroup.position.set(0, 0.0, -0.44);
    birdBodyGroup.add(birdTailGroup);
    const tailFeathers: Array<{ pv: THREE.Group; basePsi: number; norm: number }> = [];
    for (let k = -5; k <= 5; k++) {
      const basePsi = Math.PI / 2 + k * 0.07;
      const pv = addF(birdTailGroup, mWht, 0.085, 0.42 - Math.abs(k) * 0.012, 0.02, 0, 0, -0.11, basePsi, k % 2 ? 0.04 : -0.02);
      tailFeathers.push({ pv, basePsi, norm: k / 5 });
    }

    const wl = mkWing(1), wr = mkWing(-1);
    wl.sh.position.set(0.13, 0.075, 0.12);
    wr.sh.position.set(-0.13, 0.075, 0.12);
    birdBodyGroup.add(wl.sh, wr.sh);

    // Articulated golden-amber legs & gripping 4-toe feet (tuck cleanly in flight, walk/grip search bar when perched)
    const mLeg = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.42, metalness: 0.05 });
    const legGeo = new THREE.CylinderGeometry(0.015, 0.012, 0.18, 8);
    const toeGeo = new THREE.BoxGeometry(0.012, 0.011, 0.072);
    const backToeGeo = new THREE.BoxGeometry(0.011, 0.010, 0.048);
    const birdLegs: THREE.Group[] = [];
    [-1, 1].forEach(side => {
      const legPivot = new THREE.Group();
      legPivot.position.set(side * 0.058, -0.105, -0.015);
      const legMesh = new THREE.Mesh(legGeo, mLeg);
      legMesh.position.set(0, -0.085, 0);
      const ankle = new THREE.Group();
      ankle.position.set(0, -0.172, 0.005);
      [-0.36, 0, 0.36].forEach(ang => {
        const toe = new THREE.Mesh(toeGeo, mLeg);
        toe.position.set(Math.sin(ang) * 0.032, -0.004, Math.cos(ang) * 0.032);
        toe.rotation.set(0.10, ang, 0);
        ankle.add(toe);
      });
      const backToe = new THREE.Mesh(backToeGeo, mLeg);
      backToe.position.set(0, -0.006, -0.024);
      backToe.rotation.x = -0.18;
      ankle.add(backToe);
      legPivot.add(legMesh, ankle);
      legPivot.rotation.x = 1.25;
      birdBodyGroup.add(legPivot);
      birdLegs.push(legPivot);
    });

    // Subtle soft contact shadow under perched feet on the search bar / Search button top rim
    const perchShadowTex = (() => {
      const c = mkc(64, 64), ctx = c.getContext('2d')!;
      const g = ctx.createRadialGradient(32, 32, 2, 32, 32, 30);
      g.addColorStop(0, 'rgba(15, 23, 42, 0.45)');
      g.addColorStop(0.55, 'rgba(15, 23, 42, 0.18)');
      g.addColorStop(1, 'rgba(15, 23, 42, 0)');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, 64, 64);
      return tex(c);
    })();
    const perchShadowMat = new THREE.MeshBasicMaterial({
      map: perchShadowTex,
      transparent: true,
      opacity: 0,
      depthWrite: false,
      side: THREE.DoubleSide
    });
    const perchShadow = new THREE.Mesh(new THREE.PlaneGeometry(0.115, 0.042), perchShadowMat);
    perchShadow.rotation.x = -Math.PI / 2;
    scene.add(perchShadow);

    // High-visibility scholar bird scale so folded wings, head turns, and gripping toes read clearly
    const BIRD_SCALE = 0.148;
    birdRoot.scale.setScalar(BIRD_SCALE);
    scene.add(birdRoot);

    // ── Visual Effect Enhancement: Aerodynamic Wind Wisp Particle Trail ──
    const TRAIL_LEN = 20;
    const trailPositions = new Float32Array(TRAIL_LEN * 3);
    const trailAlphas = new Float32Array(TRAIL_LEN);
    for (let i = 0; i < TRAIL_LEN; i++) {
      trailAlphas[i] = (1.0 - i / TRAIL_LEN) * 0.45;
    }
    const trailGeo = new THREE.BufferGeometry();
    trailGeo.setAttribute('position', new THREE.BufferAttribute(trailPositions, 3));
    trailGeo.setAttribute('alpha', new THREE.BufferAttribute(trailAlphas, 1));
    const trailMat = new THREE.ShaderMaterial({
      uniforms: { color: { value: new THREE.Color(0xa5f3fc) } },
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      vertexShader: `
        attribute float alpha;
        varying float vAlpha;
        void main() {
          vAlpha = alpha;
          vec4 mv = modelViewMatrix * vec4(position, 1.0);
          gl_PointSize = (1.2 + alpha * 2.8) * (20.0 / -mv.z);
          gl_Position = projectionMatrix * mv;
        }
      `,
      fragmentShader: `
        uniform vec3 color;
        varying float vAlpha;
        void main() {
          float d = length(gl_PointCoord - vec2(0.5)) * 2.0;
          if (d > 1.0) discard;
          float strength = pow(1.0 - d, 2.0);
          gl_FragColor = vec4(color, strength * vAlpha);
        }
      `
    });
    const birdTrailPoints = new THREE.Points(trailGeo, trailMat);
    scene.add(birdTrailPoints);

    const trailHistory: THREE.Vector3[] = [];

    // ─────────────────────────────────────────────────────────────
    // 3. ELEGANT MICRO RESEARCH PAPER & PARABOLIC THROWING EFFECT
    // ─────────────────────────────────────────────────────────────
    // Micro research folio texture (crisp scholarly miniature layout)
    const miniPaperTex = (() => {
      const c = mkc(128, 170), ctx = c.getContext('2d')!;
      ctx.fillStyle = '#f8fafc';
      ctx.fillRect(0, 0, 128, 170);
      ctx.fillStyle = '#0f172a';
      ctx.font = 'bold 9px serif';
      ctx.fillText('Research Paper', 10, 18);
      ctx.fillStyle = '#64748b';
      ctx.font = '7px sans-serif';
      ctx.fillText('arXiv:2611 · cs.AI', 10, 30);
      ctx.fillStyle = '#2563eb';
      ctx.fillRect(10, 36, 108, 1.5);
      for (let i = 0; i < 9; i++) {
        ctx.fillStyle = '#94a3b8';
        ctx.fillRect(10, 46 + i * 12, i % 2 === 0 ? 108 : 82, 4);
      }
      return tex(c);
    })();

    const paperMat = new THREE.MeshStandardMaterial({
      map: miniPaperTex,
      roughness: 0.8,
      metalness: 0.05,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0
    });
    // Sleek micro folio dimensions (0.072 x 0.096) with subtle glowing pickup halo
    const activePaper = new THREE.Mesh(new THREE.PlaneGeometry(0.072, 0.096), paperMat);
    activePaper.visible = false;
    scene.add(activePaper);

    const paperHaloMat = new THREE.SpriteMaterial({
      map: glowT,
      color: 0x38bdf8,
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending,
      depthWrite: false
    });
    const paperHalo = new THREE.Sprite(paperHaloMat);
    paperHalo.scale.set(0.24, 0.24, 1);
    activePaper.add(paperHalo);

    // Stardust Sparkle Particle Trail for Long-Distance Paper Flight
    const PAPER_TRAIL_LEN = 18;
    const paperTrailPositions = new Float32Array(PAPER_TRAIL_LEN * 3);
    const paperTrailAlphas = new Float32Array(PAPER_TRAIL_LEN);
    for (let i = 0; i < PAPER_TRAIL_LEN; i++) {
      paperTrailAlphas[i] = (1.0 - i / PAPER_TRAIL_LEN) * 0.75;
    }
    const paperTrailGeo = new THREE.BufferGeometry();
    paperTrailGeo.setAttribute('position', new THREE.BufferAttribute(paperTrailPositions, 3));
    paperTrailGeo.setAttribute('alpha', new THREE.BufferAttribute(paperTrailAlphas, 1));
    const paperTrailMat = new THREE.ShaderMaterial({
      uniforms: { color: { value: new THREE.Color(0x38bdf8) } },
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      vertexShader: `
        attribute float alpha;
        varying float vAlpha;
        void main() {
          vAlpha = alpha;
          vec4 mv = modelViewMatrix * vec4(position, 1.0);
          gl_PointSize = (1.2 + alpha * 2.8) * (20.0 / -mv.z);
          gl_Position = projectionMatrix * mv;
        }
      `,
      fragmentShader: `
        uniform vec3 color;
        varying float vAlpha;
        void main() {
          float d = length(gl_PointCoord - vec2(0.5)) * 2.0;
          if (d > 1.0) discard;
          float s = pow(1.0 - d, 2.0);
          gl_FragColor = vec4(mix(color, vec3(1.0, 0.96, 0.82), s), s * vAlpha);
        }
      `
    });
    const paperTrailPoints = new THREE.Points(paperTrailGeo, paperTrailMat);
    paperTrailPoints.visible = false;
    scene.add(paperTrailPoints);
    const paperTrailHistory: THREE.Vector3[] = [];

    // Glowing impact ripple on Earth surface (Dual Concentric Waves)
    const rippleMat = new THREE.MeshBasicMaterial({
      color: 0x67e8f9,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending
    });
    const rippleMesh = new THREE.Mesh(new THREE.RingGeometry(0.02, 0.05, 32), rippleMat);
    scene.add(rippleMesh);

    const rippleMat2 = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending
    });
    const rippleMesh2 = new THREE.Mesh(new THREE.RingGeometry(0.012, 0.035, 32), rippleMat2);
    scene.add(rippleMesh2);

    // ── Dynamic Real-Time Connection Building Arcs ──
    const dynamicConnectionCount = 3;
    const dynamicLines: THREE.Line[] = [];
    const dynamicBeads: THREE.Mesh[] = [];
    const dynamicGeos: THREE.BufferGeometry[] = [];
    const dynamicCurves: THREE.QuadraticBezierCurve3[] = [];

    for (let k = 0; k < dynamicConnectionCount; k++) {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(32 * 3), 3));
      dynamicGeos.push(geo);

      const mat = new THREE.LineBasicMaterial({
        color: k === 0 ? 0x38bdf8 : k === 1 ? 0x10b981 : 0xa855f7,
        transparent: true,
        opacity: 0,
        blending: THREE.AdditiveBlending
      });
      const line = new THREE.Line(geo, mat);
      dynamicLines.push(line);
      spinGroup.add(line);

      const bead = new THREE.Mesh(
        new THREE.SphereGeometry(0.02, 8, 8),
        new THREE.MeshBasicMaterial({ color: 0xffffff })
      );
      bead.visible = false;
      dynamicBeads.push(bead);
      spinGroup.add(bead);
    }

    const impactBeacon = spr(glowT, 0x38bdf8, 0.08, 0, spinGroup);

    // ─────────────────────────────────────────────────────────────
    // 4. BIRD CHOREOGRAPHY STATE & ANCHORS
    // ─────────────────────────────────────────────────────────────

    // Natural, unhurried bird choreography state machine:
    //   roam_sky (5.5–8.0s graceful sweeping glides + gentle wingbeats across mountains)
    //   -> approach_land (2.7s tree-branch swoop-down, dip & flare up onto Search button)
    //   -> perched (7.2s cozy perch on Search button + little hops walking along search bar + head turns/blinks)
    //   -> takeoff (2.1s crouch launch & strong climb to floating paper)
    //   -> collect (0.95s decelerating swoop snagging paper)
    //   -> carry_to_throw (1.85s graceful climb facing globe)
    //   -> release paper (1.75s parabolic toss into globe) & back to roam_sky!
    type BirdPhase = 'roam_sky' | 'approach_land' | 'perched' | 'takeoff' | 'collect' | 'carry_to_throw';
    const APPROACH_DURATION = 2.7;
    const PERCHED_DURATION = 7.2;
    const TAKEOFF_DURATION = 2.1;
    const COLLECT_DURATION = 0.95;
    const CARRY_DURATION = 1.85;

    const prefersReducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    const birdState = {
      pos: new THREE.Vector3(-0.35, 0.48, 1.50),
      yaw: -0.75,
      pitch: 0,
      bank: 0,
      yawRate: 0,
      flapPhase: 0,
      phase: (prefersReducedMotion ? 'perched' : 'approach_land') as BirdPhase,
      phaseTime: 0,
      roamDuration: rnd(5.5, 7.8),
      roamSeed: rnd(0, Math.PI * 2),
      foldBlend: prefersReducedMotion ? 1 : 0,
      legBlend: prefersReducedMotion ? 1 : 0,
      tailSpread: 0,
      tailPitch: 0,
      headYaw: 0,
      headPitch: 0,
      headRoll: 0,
      blinkTimer: rnd(1.8, 3.6),
      blinkProgress: 0,
      walkProgress: 0,
      perchX: -0.95,
      stepCycle: 0,
      shrugBlend: 0,
    };

    const birdC0 = new THREE.Vector3(-0.20, 0.56, 1.48);
    const birdC1 = new THREE.Vector3(-0.42, 0.24, 1.54);
    const birdC2 = new THREE.Vector3(-0.72, -0.18, 1.62); // Realistic tree-branch dip below perch before swooping UP
    const birdC3 = new THREE.Vector3(-0.95, 0.0, 1.55);
    const searchButtonPerchPos = new THREE.Vector3(-0.95, 0.0, 1.55);
    let searchWalkLeftX = -1.45;
    const paperPickupPos = new THREE.Vector3(-0.18, 0.30, 1.48);
    const throwLaunchPos = new THREE.Vector3(-0.10, 0.50, 1.50);
    const tmpRay = new THREE.Vector3();
    const tmpPerchOut = new THREE.Vector3();
    const tmpPrevBirdPos = new THREE.Vector3();
    const tmpBirdVel = new THREE.Vector3();
    const tmpQuad = new THREE.Vector3();

    // Paper delivery state (runs concurrently once thrown so globe arcs build while bird soars gracefully)
    // 0=hidden, 1=floating at pickup, 2=carried by bird, 3=parabolic toss to globe, 4=building connections, 5=fade out
    let courierPhase = 0;
    let courierProgress = 0;
    const throwStartPos = new THREE.Vector3();
    const throwDestPos = new THREE.Vector3();
    let rippleProg = 1.0;
    let lastAnchorUpdate = 0;

    // ─────────────────────────────────────────────────────────────
    // 5. DRAG TO ROTATE (DIRECTLY OVER EARTH GLOBE)
    // ─────────────────────────────────────────────────────────────
    let isDragging = false;
    let prevX = 0;
    let rotVelY = 0;
    let targetRotY = 0;

    const onPointerDown = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      const clickX = e.clientX - rect.left;
      const clickY = e.clientY - rect.top;
      const globeScreen = projectToScreen(masterGlobe.position);
      const screenGlobeR = (GLOBE_R / 5.2) * (H / (2 * Math.tan(THREE.MathUtils.degToRad(19))));
      const dist = Math.hypot(clickX - globeScreen.x, clickY - globeScreen.y);

      // Only initiate globe dragging when clicking near Earth globe
      if (dist < screenGlobeR * 1.6) {
        isDragging = true;
        prevX = e.clientX;
        rotVelY = 0;
        canvas.setPointerCapture(e.pointerId);
      }
    };

    const onPointerMove = (e: PointerEvent) => {
      if (!isDragging) return;
      const dx = e.clientX - prevX;
      prevX = e.clientX;
      rotVelY = dx * 0.005;
      targetRotY += rotVelY;
    };

    const onPointerUp = (e: PointerEvent) => {
      isDragging = false;
      try { canvas.releasePointerCapture(e.pointerId); } catch { }
    };

    canvas.addEventListener('pointerdown', onPointerDown);
    canvas.addEventListener('pointermove', onPointerMove);
    canvas.addEventListener('pointerup', onPointerUp);
    canvas.addEventListener('pointercancel', onPointerUp);

    const pillBaseAnchorY: Record<string, number> = {};
    const tmpProj = new THREE.Vector3();
    const tmpBaseGlobePos = new THREE.Vector3();
    const tmpTailOffset = new THREE.Vector3(0, -0.01, -0.06);
    const tmpTailPos = new THREE.Vector3();
    const tmpCarryOffset = new THREE.Vector3(0, -0.045, 0.02);
    const tmpLocalImpact = new THREE.Vector3();

    const computeAndCommitPillLayout = () => {
      const vh = 5.2 * Math.tan(THREE.MathUtils.degToRad(19));
      const vw = vh * (W / H);
      if (W >= 1150) {
        tmpBaseGlobePos.set(0.35 * vw, 0, 0);
      } else if (W >= 900) {
        tmpBaseGlobePos.set(0.30 * vw, 0, 0);
      } else {
        tmpBaseGlobePos.set(0, -vh * 0.28, 0);
      }
      masterGlobe.position.x = tmpBaseGlobePos.x;

      tmpProj.copy(tmpBaseGlobePos).project(camera);
      const G_X = (tmpProj.x + 1) * 0.5 * W;
      const G_Y = (1 - tmpProj.y) * 0.5 * H;
      const screenGlobeR = (GLOBE_R / 5.2) * (H / (2 * Math.tan(THREE.MathUtils.degToRad(19))));
      const totalPills = pillDefs.length;
      const nextPos: Record<
        string,
        { x: number; y: number; startX: number; startY: number; ax: number; ay: number }
      > = {};

      pillDefs.forEach((p, index) => {
        const tSlot = (index - (totalPills - 1) / 2) / ((totalPills - 1) / 2);
        const stepY = Math.min(50, Math.max(42, (H - 96) / 6));
        let py = G_Y + tSlot * (3 * stepY);
        py = THREE.MathUtils.clamp(py, 22, H - 26);

        const rimAngle = tSlot * (Math.PI * 0.31);
        const ax = G_X + screenGlobeR * Math.cos(rimAngle);
        const ay = G_Y + screenGlobeR * Math.sin(rimAngle);
        pillBaseAnchorY[p.id] = ay;

        const baseLineLen = 46;
        const contourOffset = Math.cos(tSlot * (Math.PI * 0.48)) * 32;
        let startX = ax + baseLineLen + contourOffset;
        const maxStartX = W - 185;
        if (startX > maxStartX) startX = maxStartX;
        if (startX < ax + 28) startX = ax + 28;

        nextPos[p.id] = { x: startX, y: py, startX, startY: py, ax, ay };
      });
      setPillPositions(nextPos);
    };

    const handleResize = () => {
      if (!container) return;
      W = container.clientWidth || 640;
      H = container.clientHeight || 450;
      camera.aspect = W / H;
      camera.updateProjectionMatrix();
      renderer.setSize(W, H);
      computeAndCommitPillLayout();
    };

    computeAndCommitPillLayout();

    const resizeObserver = new ResizeObserver(handleResize);
    resizeObserver.observe(container);

    const projectToScreen = (v: THREE.Vector3) => {
      const p = tmpProj.copy(v).project(camera);
      return {
        x: (p.x + 1) * 0.5 * W,
        y: (1 - p.y) * 0.5 * H
      };
    };

    // Exact ray-plane intersection mapping a CSS pixel inside the hero container to world space at worldZ
    const screenToWorld = (localX: number, localY: number, worldZ: number, out: THREE.Vector3) => {
      const ndcX = (localX / (W || 1)) * 2 - 1;
      const ndcY = 1 - (localY / (H || 1)) * 2;
      tmpRay.set(ndcX, ndcY, 0.5).unproject(camera).sub(camera.position).normalize();
      const t = (worldZ - camera.position.z) / (tmpRay.z || -1);
      return out.copy(camera.position).addScaledVector(tmpRay, t);
    };

    // Update exact Search button perch, search-bar walk span, floating paper pickup, and throw launch anchors
    const updateChoreographyAnchors = () => {
      const cRect = container.getBoundingClientRect();
      const sEl = searchBarRef?.current;
      const bEl = searchButtonRef?.current;
      const PERCH_Z = 1.55;
      // Toe bottom sits at y = -0.28 in birdBodyGroup local space * BIRD_SCALE (0.148) ≈ 0.0414 world units
      const FOOT_OFFSET_WORLD = 0.282 * BIRD_SCALE;

      if (bEl && cRect.width > 0 && cRect.height > 0) {
        const bRect = bEl.getBoundingClientRect();
        if (bRect.width > 0 && bRect.height > 0) {
          // Exact center-top of the blue Search → button!
          const btnCenterX = bRect.left - cRect.left + bRect.width * 0.50;
          const btnTopY = (sEl ? sEl.getBoundingClientRect().top : bRect.top) - cRect.top;
          screenToWorld(btnCenterX, btnTopY - 1, PERCH_Z, tmpPerchOut);
          searchButtonPerchPos.set(tmpPerchOut.x, tmpPerchOut.y + FOOT_OFFSET_WORLD, PERCH_Z);

          // Walking span westward along the clean top rim of the search bar (clear of left rounded edge)
          if (sEl) {
            const sRect = sEl.getBoundingClientRect();
            const walkLeftPx = sRect.left - cRect.left + sRect.width * 0.42;
            screenToWorld(walkLeftPx, btnTopY - 1, PERCH_Z, tmpPerchOut);
            searchWalkLeftX = Math.min(tmpPerchOut.x, searchButtonPerchPos.x - 0.18);
          } else {
            searchWalkLeftX = searchButtonPerchPos.x - 0.42;
          }
        }
      } else if (sEl && cRect.width > 0 && cRect.height > 0) {
        const sRect = sEl.getBoundingClientRect();
        if (sRect.width > 0 && sRect.height > 0) {
          const localX = sRect.left - cRect.left + sRect.width * 0.86;
          const localTopY = sRect.top - cRect.top;
          screenToWorld(localX, localTopY - 1, PERCH_Z, tmpPerchOut);
          searchButtonPerchPos.set(tmpPerchOut.x, tmpPerchOut.y + FOOT_OFFSET_WORLD, PERCH_Z);
          const walkLeftPx = sRect.left - cRect.left + sRect.width * 0.44;
          screenToWorld(walkLeftPx, localTopY - 1, PERCH_Z, tmpPerchOut);
          searchWalkLeftX = Math.min(tmpPerchOut.x, searchButtonPerchPos.x - 0.18);
        }
      } else {
        const vhFallback = 5.2 * Math.tan(THREE.MathUtils.degToRad(19));
        const vwFallback = vhFallback * (W / (H || 1));
        searchButtonPerchPos.set(-vwFallback * 0.16, -vhFallback * 0.03, PERCH_Z);
        searchWalkLeftX = searchButtonPerchPos.x - 0.42;
      }

      const gX = masterGlobe.position.x || 0.85;
      // Paper hovers cleanly in the open misty sky between the hero text column and the 3D globe
      const midX = THREE.MathUtils.lerp(searchButtonPerchPos.x, gX - GLOBE_R * 0.96, 0.56);
      paperPickupPos.set(
        THREE.MathUtils.clamp(midX, searchButtonPerchPos.x + 0.30, gX - GLOBE_R * 1.18),
        Math.max(0.24, searchButtonPerchPos.y + 0.38),
        1.48
      );
      // Throw vantage point: slightly higher and facing the globe cleanly
      throwLaunchPos.set(
        THREE.MathUtils.clamp(paperPickupPos.x - 0.14, searchButtonPerchPos.x + 0.22, gX - GLOBE_R * 1.28),
        Math.min(0.68, paperPickupPos.y + 0.24),
        1.52
      );
    };

    const evalCubicBezier = (
      p0: THREE.Vector3,
      p1: THREE.Vector3,
      p2: THREE.Vector3,
      p3: THREE.Vector3,
      t: number,
      out: THREE.Vector3
    ) => {
      const u = 1 - t;
      const u2 = u * u;
      const t2 = t * t;
      return out.set(
        u2 * u * p0.x + 3 * u2 * t * p1.x + 3 * u * t2 * p2.x + t2 * t * p3.x,
        u2 * u * p0.y + 3 * u2 * t * p1.y + 3 * u * t2 * p2.y + t2 * t * p3.y,
        u2 * u * p0.z + 3 * u2 * t * p1.z + 3 * u * t2 * p2.z + t2 * t * p3.z
      );
    };

    // Build a realistic bird tree-branch landing curve:
    // gentle descent -> slight dip BELOW perch height -> graceful upward swoop onto the Search button!
    const setupBranchLandingCurve = (from: THREE.Vector3) => {
      birdC0.copy(from);
      birdC3.copy(searchButtonPerchPos);
      birdC1.set(
        THREE.MathUtils.lerp(from.x, searchButtonPerchPos.x, 0.34),
        Math.max(searchButtonPerchPos.y + 0.22, THREE.MathUtils.lerp(from.y, searchButtonPerchPos.y, 0.50)),
        1.54
      );
      birdC2.set(
        THREE.MathUtils.lerp(from.x, searchButtonPerchPos.x, 0.78),
        searchButtonPerchPos.y - 0.14,
        1.60
      );
    };

    const smoothEase = (t: number) => t * t * (3 - 2 * t);
    const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3);
    const easeInOutCubic = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

    // Initialize exact perch anchors immediately before first frame
    updateChoreographyAnchors();
    if (prefersReducedMotion) {
      birdState.pos.copy(searchButtonPerchPos);
      birdState.perchX = searchButtonPerchPos.x;
      birdState.yaw = 0.65;
    } else {
      const startSky = new THREE.Vector3(
        paperPickupPos.x + 0.22,
        paperPickupPos.y + 0.32,
        1.50
      );
      setupBranchLandingCurve(startSky);
      birdState.pos.copy(startSky);
      birdState.perchX = searchButtonPerchPos.x;
    }

    let animId = 0;
    let isInView = true;
    let disposed = false;
    let elapsed = 0;
    let lastNow = performance.now();
    let fpsWinStart = lastNow;
    let fpsFrames = 0;
    let lastAnchorDeltaPx = 0;

    const applyDpr = (nextDpr: number) => {
      const clamped = Math.max(1.0, Math.min(perf.dprCap, nextDpr));
      if (Math.abs(clamped - activeDpr) < 0.05) return;
      activeDpr = clamped;
      renderer.setPixelRatio(activeDpr);
      renderer.setSize(W, H, false);
    };

    const shouldRun = () => !disposed && isInView && document.visibilityState === 'visible';
    const startLoop = () => {
      if (!animId && shouldRun()) {
        lastNow = performance.now();
        fpsWinStart = lastNow;
        fpsFrames = 0;
        animId = requestAnimationFrame(animate);
      }
    };
    const stopLoop = () => {
      if (animId) {
        cancelAnimationFrame(animId);
        animId = 0;
      }
    };

    const intersectionObserver = 'IntersectionObserver' in window
      ? new IntersectionObserver(
        (entries) => {
          isInView = Boolean(entries[0]?.isIntersecting);
          if (shouldRun()) startLoop();
          else stopLoop();
        },
        { rootMargin: '120px 0px' }
      )
      : null;
    intersectionObserver?.observe(container);

    const onVisibilityChange = () => {
      if (shouldRun()) startLoop();
      else stopLoop();
    };
    document.addEventListener('visibilitychange', onVisibilityChange);

    const animate = (now: number) => {
      animId = 0;
      if (!shouldRun()) return;
      animId = requestAnimationFrame(animate);

      const dt = Math.min(Math.max((now - lastNow) / 1000, 0.001), 0.05);
      lastNow = now;
      const dt60 = dt * 60;
      elapsed += dt;

      fpsFrames++;
      if (now - fpsWinStart >= 650) {
        const avgMs = (now - fpsWinStart) / fpsFrames;
        if (avgMs > 22.0 && activeDpr > 1.0) {
          applyDpr(activeDpr - 0.15);
          if (avgMs > 24) setUseSvgGlow(false);
        }
        fpsWinStart = now;
        fpsFrames = 0;
      }

      // 1. Globe Panoramic Positioning & Soft Levitation
      const vh = 5.2 * Math.tan(THREE.MathUtils.degToRad(19));
      const vw = vh * (W / H);
      const bobY = Math.sin(elapsed * 0.9) * 0.03;
      if (W >= 1150) {
        masterGlobe.position.x = 0.35 * vw;
        masterGlobe.position.y = bobY;
      } else if (W >= 900) {
        masterGlobe.position.x = 0.30 * vw;
        masterGlobe.position.y = bobY;
      } else {
        masterGlobe.position.x = 0;
        masterGlobe.position.y = -vh * 0.28 + bobY;
      }

      // 2. Drag & Natural Earth Rotation (delta-time normalized for 60/90/120Hz+)
      if (!isDragging) {
        rotVelY *= Math.pow(0.94, dt60);
        targetRotY += rotVelY * dt60;
      }
      spinGroup.rotation.y += (targetRotY - spinGroup.rotation.y) * Math.min(1, 0.08 * dt60);

      // Slow continuous rotation of the natural Earth and clouds
      earthMesh.rotation.y += 0.0022 * dt60;
      cloudsMesh.rotation.y += 0.0030 * dt60;

      // Animate ambient research constellation particles
      const posAttr = dustGeo.attributes.position;
      for (let i = 0; i < DUST_COUNT; i++) {
        const py = posAttr.getY(i) + Math.sin(elapsed * 0.7 + dustPhases[i]) * 0.0006;
        posAttr.setY(i, py);
      }
      posAttr.needsUpdate = true;

      // 3. Citation Arc Photon Pulses
      photonBeads.forEach((bead, i) => {
        const curve = arcCurves[i];
        if (curve) {
          const t = (elapsed * 0.35 + i * 0.18) % 1.0;
          bead.position.copy(curve.getPoint(t));
        }
      });

      // ─────────────────────────────────────────────────────────
      // 4. REALISTIC, UNHURRIED BIRD CHOREOGRAPHY:
      //    Roam & soar (5.5–8s) -> Tree-branch swoop-up landing onto Search button (2.7s)
      //    -> Cozy perch & walking hops along search bar (7.2s) -> Takeoff (2.1s)
      //    -> Collect paper (0.95s) -> Carry (1.85s) -> Throw into globe -> Roam again
      // ─────────────────────────────────────────────────────────
      if (elapsed - lastAnchorUpdate > 0.25 || birdState.phase === 'perched' || birdState.phase === 'approach_land') {
        updateChoreographyAnchors();
        lastAnchorUpdate = elapsed;
      }

      tmpPrevBirdPos.copy(birdState.pos);

      let wantFold = 0;
      let wantLegs = 0;
      let wantTailSpread = 0;
      let wantTailPitch = 0;
      let wantHeadYaw = 0;
      let wantHeadPitch = 0;
      let wantHeadRoll = 0;
      let flapSpeed = 9.0;
      let flapAmp = 0.56;
      let isSoaring = false;
      let showTrail = true;
      let perchShadowOpacity = 0;
      let legStride = 0;
      let bodyPitchOverride: number | null = null;
      let bodyYawOverride: number | null = null;
      let bodyBankOverride: number | null = null;

      if (!prefersReducedMotion) {
        birdState.phaseTime += dt;
      }

      if (birdState.phase === 'roam_sky') {
        // Natural sweeping sky roam across the misty mountains & around the front of the globe
        const u = Math.min(1, birdState.phaseTime / birdState.roamDuration);
        const s = birdState.roamSeed;
        const gX = masterGlobe.position.x || 0.85;
        const centerX = THREE.MathUtils.lerp(searchButtonPerchPos.x + 0.15, gX - GLOBE_R * 0.95, 0.48);
        const roamAmpX = Math.max(0.45, Math.min(0.88, (gX - GLOBE_R * 0.8 - searchButtonPerchPos.x) * 0.72));
        const roamBaseY = Math.max(0.24, searchButtonPerchPos.y + 0.46);
        const tWave = birdState.phaseTime * 0.58 + s;

        birdState.pos.set(
          THREE.MathUtils.clamp(centerX + Math.sin(tWave) * roamAmpX, -vw * 0.48, gX - GLOBE_R * 0.92),
          THREE.MathUtils.clamp(roamBaseY + Math.sin(tWave * 1.45) * 0.24 + Math.cos(tWave * 0.6) * 0.08, 0.02, vh * 0.44),
          THREE.MathUtils.clamp(1.42 + Math.cos(tWave * 0.85) * 0.24, 1.18, 1.78)
        );

        // Alternate effortless glides (~55% of time) and calm unhurried wingbeats (4–5 gentle strokes)
        const cycle = (birdState.phaseTime * 0.34 + 0.18) % 1.0;
        isSoaring = cycle > 0.40 && cycle < 0.92;
        flapSpeed = isSoaring ? 0.9 : 8.8;
        flapAmp = isSoaring ? 0.08 : 0.54;
        wantTailSpread = isSoaring ? 0.32 : 0.08;
        wantHeadYaw = Math.sin(elapsed * 0.9) * 0.12;
        showTrail = true;

        if (u >= 1) {
          birdState.phase = 'approach_land';
          birdState.phaseTime = 0;
          setupBranchLandingCurve(birdState.pos);
        }
      } else if (birdState.phase === 'approach_land') {
        const u = Math.min(1, birdState.phaseTime / APPROACH_DURATION);
        // Gentle deceleration as the bird bleeds airspeed onto the Search button rim
        const e = u < 0.65
          ? easeInOutCubic(u / 0.65) * 0.72
          : 0.72 + easeOutCubic((u - 0.65) / 0.35) * 0.28;
        birdC3.copy(searchButtonPerchPos);
        birdC2.y = searchButtonPerchPos.y - 0.14;
        evalCubicBezier(birdC0, birdC1, birdC2, birdC3, e, birdState.pos);

        // Cushioned knee-bend settle right as the feet grip the button edge
        if (u > 0.84) {
          const sU = (u - 0.84) / 0.16;
          birdState.pos.y -= Math.sin(sU * Math.PI) * 0.015;
        }

        // Branch-landing flare: nose pitches UP, tail fans wide & angles down, feet reach forward, 2 soft braking flaps
        const flareEnv = u > 0.48 ? Math.sin(Math.min(1, (u - 0.48) / 0.52) * Math.PI) : 0;
        wantTailSpread = smoothEase(THREE.MathUtils.clamp((u - 0.42) / 0.30, 0, 1)) * (1 - smoothEase(THREE.MathUtils.clamp((u - 0.84) / 0.16, 0, 1)));
        wantTailPitch = flareEnv * 0.42;
        wantLegs = smoothEase(THREE.MathUtils.clamp((u - 0.46) / 0.32, 0, 1));
        wantFold = smoothEase(THREE.MathUtils.clamp((u - 0.79) / 0.21, 0, 1));
        flapSpeed = u < 0.48 ? 8.6 : THREE.MathUtils.lerp(11.0, 4.0, (u - 0.48) / 0.52);
        flapAmp = u < 0.48 ? 0.50 : THREE.MathUtils.lerp(0.68, 0.14, (u - 0.48) / 0.52);
        perchShadowOpacity = smoothEase(THREE.MathUtils.clamp((u - 0.76) / 0.24, 0, 1)) * 0.82;
        showTrail = u < 0.76;

        if (u > 0.50) {
          bodyPitchOverride = -0.34 * flareEnv;
          bodyYawOverride = 0.62;
          bodyBankOverride = 0;
          wantHeadPitch = 0.22 * flareEnv; // Head stays level looking straight at the Search button rim!
        }

        if (u >= 1) {
          birdState.phase = 'perched';
          birdState.phaseTime = 0;
          birdState.perchX = searchButtonPerchPos.x;
          birdState.pos.copy(searchButtonPerchPos);
        }
      } else if (birdState.phase === 'perched') {
        const t = birdState.phaseTime;
        const rightX = searchButtonPerchPos.x;
        const leftX = searchWalkLeftX;
        let hopHeight = 0;
        let walking = false;

        // Cozy branch/nest stroll timeline (7.2s total):
        //   0.00 - 2.00: Perched squarely on the Search → button (head turns, blinks, gentle wing shrug)
        //   2.00 - 3.20: 3 lively alternating-foot walking hops westward onto the white search bar
        //   3.20 - 4.70: Cozy pause on the search bar (curious head tilts checking search bar & sky)
        //   4.70 - 5.90: 3 little hops back eastward to the center-top of the Search → button
        //   5.90 - 7.20: Rests on Search button, scans toward globe, crouches forward before takeoff
        if (!prefersReducedMotion) {
          if (t < 2.0) {
            birdState.perchX = rightX;
            bodyYawOverride = 0.58;
            if (t < 0.9) {
              wantHeadYaw = -0.35;
              wantHeadRoll = 0.14;
            } else {
              wantHeadYaw = 0.42;
              wantHeadPitch = -0.06;
              wantHeadRoll = -0.10;
            }
            // Tiny realistic feather/wing shrug settle around 1.15s - 1.55s
            if (t > 1.15 && t < 1.58) {
              birdState.shrugBlend = Math.sin(((t - 1.15) / 0.43) * Math.PI);
            } else {
              birdState.shrugBlend = 0;
            }
          } else if (t < 3.2) {
            walking = true;
            const wU = (t - 2.0) / 1.2;
            const hopCount = 3;
            const sub = (wU * hopCount) % 1;
            birdState.perchX = THREE.MathUtils.lerp(rightX, leftX, smoothEase(wU));
            hopHeight = Math.sin(sub * Math.PI) * 0.022;
            birdState.stepCycle += dt * 15;
            legStride = Math.sin(birdState.stepCycle) * 0.34;
            bodyYawOverride = -1.25; // Facing left along the search bar as it walks!
            wantHeadYaw = Math.sin(wU * Math.PI * 2) * 0.14;
            wantHeadPitch = 0.16;
            birdState.shrugBlend = 0;
          } else if (t < 4.7) {
            birdState.perchX = leftX;
            bodyYawOverride = -0.55;
            const pT = t - 3.2;
            wantHeadYaw = pT < 0.65 ? -0.45 : 0.68; // Looks left, then curious glance over at the globe
            wantHeadPitch = pT < 0.65 ? 0.24 : -0.05; // Peeks down at search bar, then up at sky
            wantHeadRoll = pT < 0.65 ? -0.15 : 0.14;
            birdState.shrugBlend = 0;
          } else if (t < 5.9) {
            walking = true;
            const wU = (t - 4.7) / 1.2;
            const hopCount = 3;
            const sub = (wU * hopCount) % 1;
            birdState.perchX = THREE.MathUtils.lerp(leftX, rightX, smoothEase(wU));
            hopHeight = Math.sin(sub * Math.PI) * 0.022;
            birdState.stepCycle += dt * 15;
            legStride = Math.sin(birdState.stepCycle) * 0.34;
            bodyYawOverride = 1.25; // Facing right back toward the Search → button!
            wantHeadYaw = 0.08;
            wantHeadPitch = 0.12;
            birdState.shrugBlend = 0;
          } else {
            birdState.perchX = rightX;
            bodyYawOverride = 0.72;
            wantHeadYaw = 0.28;
            wantHeadPitch = -0.08;
            birdState.shrugBlend = 0;
          }
        } else {
          birdState.perchX = rightX;
          bodyYawOverride = 0.64;
          wantHeadYaw = 0.16;
          birdState.shrugBlend = 0;
        }

        // Gentle chest breathing + subtle tail counterbalance + takeoff crouch anticipation
        const breathe = Math.sin(t * 2.4) * 0.004;
        let crouchY = 0;
        if (!prefersReducedMotion && t > PERCHED_DURATION - 0.42) {
          const cU = (t - (PERCHED_DURATION - 0.42)) / 0.42;
          crouchY = -Math.sin(Math.min(1, cU) * Math.PI * 0.5) * 0.018;
          bodyPitchOverride = 0.24 * cU;
          wantHeadPitch = -0.14 * cU;
          wantTailPitch = -0.18 * cU;
        } else if (walking) {
          bodyPitchOverride = 0.06 + Math.abs(Math.sin(birdState.stepCycle)) * 0.05;
          wantTailPitch = -0.08 + Math.sin(birdState.stepCycle * 2) * 0.06;
        } else {
          bodyPitchOverride = -0.05 + Math.sin(t * 1.9) * 0.025;
          wantTailPitch = Math.sin(t * 2.3) * 0.06;
        }

        birdState.pos.set(birdState.perchX, searchButtonPerchPos.y + breathe + hopHeight + crouchY, searchButtonPerchPos.z);
        bodyBankOverride = walking ? Math.sin(birdState.stepCycle) * 0.045 : Math.sin(t * 1.5) * 0.022;

        // Subtle wing fold (tiny opening during wing-shrug settle)
        wantFold = 1.0 - birdState.shrugBlend * 0.18;
        wantLegs = 1;
        wantTailSpread = 0.06 + birdState.shrugBlend * 0.12;
        showTrail = false;
        perchShadowOpacity = THREE.MathUtils.clamp(0.84 - hopHeight * 14, 0.30, 0.84);

        if (!prefersReducedMotion && t >= PERCHED_DURATION) {
          birdState.phase = 'takeoff';
          birdState.phaseTime = 0;
          birdC0.copy(searchButtonPerchPos);
          birdC3.copy(paperPickupPos);
          birdC1.set(
            searchButtonPerchPos.x + 0.08,
            searchButtonPerchPos.y + 0.22,
            1.58
          );
          birdC2.set(
            THREE.MathUtils.lerp(searchButtonPerchPos.x, paperPickupPos.x, 0.55),
            Math.max(searchButtonPerchPos.y, paperPickupPos.y) + 0.42,
            1.60
          );
          // Reveal glowing miniature research paper gently in the open sky
          courierPhase = 1;
          courierProgress = 0;
          activePaper.visible = true;
          paperMat.opacity = 0;
          paperHaloMat.opacity = 0;
        }
      } else if (birdState.phase === 'takeoff') {
        const u = Math.min(1, birdState.phaseTime / TAKEOFF_DURATION);
        const e = easeInOutCubic(u);
        birdC3.copy(paperPickupPos);
        evalCubicBezier(birdC0, birdC1, birdC2, birdC3, e, birdState.pos);

        wantFold = 0;
        wantLegs = 1 - smoothEase(THREE.MathUtils.clamp(u / 0.34, 0, 1));
        wantTailSpread = u < 0.30 ? 0.35 : 0.10;
        flapSpeed = u < 0.42 ? 12.2 : 9.4;
        flapAmp = u < 0.42 ? 0.72 : 0.56;
        perchShadowOpacity = Math.max(0, (1 - u * 4.0) * 0.75);
        showTrail = u > 0.12;

        if (u >= 1) {
          birdState.phase = 'collect';
          birdState.phaseTime = 0;
        }
      } else if (birdState.phase === 'collect') {
        const u = Math.min(1, birdState.phaseTime / COLLECT_DURATION);
        // Decelerating graceful swoop snagging the glowing research paper cleanly
        birdState.pos.set(
          paperPickupPos.x + Math.sin(u * Math.PI) * 0.05,
          paperPickupPos.y + Math.sin(u * Math.PI) * 0.055 - (1 - Math.abs(u - 0.5) * 2) * 0.025,
          paperPickupPos.z
        );
        bodyYawOverride = THREE.MathUtils.lerp(birdState.yaw, 0.90, Math.min(1, dt * 4.5));
        bodyPitchOverride = Math.sin(u * Math.PI) * -0.18;
        bodyBankOverride = Math.sin(u * Math.PI) * -0.14;
        flapSpeed = 10.2;
        flapAmp = 0.50;
        wantHeadPitch = 0.24 * Math.sin(u * Math.PI);

        if (u >= 0.44 && courierPhase === 1) {
          courierPhase = 2;
          courierProgress = 0;
        }

        if (u >= 1) {
          birdState.phase = 'carry_to_throw';
          birdState.phaseTime = 0;
          birdC0.copy(birdState.pos);
          birdC3.copy(throwLaunchPos);
          birdC1.set(
            THREE.MathUtils.lerp(birdC0.x, throwLaunchPos.x, 0.35),
            birdC0.y + 0.18,
            1.54
          );
          birdC2.set(
            THREE.MathUtils.lerp(birdC0.x, throwLaunchPos.x, 0.72),
            throwLaunchPos.y + 0.16,
            1.52
          );
        }
      } else if (birdState.phase === 'carry_to_throw') {
        const u = Math.min(1, birdState.phaseTime / CARRY_DURATION);
        const e = easeInOutCubic(u);
        birdC3.copy(throwLaunchPos);
        evalCubicBezier(birdC0, birdC1, birdC2, birdC3, e, birdState.pos);

        // Gently bank & wind up toward the 3D Earth globe before releasing the paper
        const toGlobeYaw = Math.atan2(
          (masterGlobe.position.x || 0.85) - birdState.pos.x,
          0.95 - birdState.pos.z + 0.8
        );
        if (u > 0.52) {
          bodyYawOverride = THREE.MathUtils.lerp(birdState.yaw, toGlobeYaw, Math.min(1, dt * 4.5));
          bodyPitchOverride = THREE.MathUtils.lerp(-0.08, -0.22, (u - 0.52) / 0.48);
        }
        flapSpeed = 10.6;
        flapAmp = 0.58;

        if (u >= 1) {
          // RELEASE & THROW THE PAPER INTO THE GLOBE!
          courierPhase = 3;
          courierProgress = 0;
          throwStartPos.copy(activePaper.position);
          const randLon = rnd(-0.42, 0.35);
          const randLat = rnd(-0.28, 0.28);
          throwDestPos.set(
            masterGlobe.position.x + Math.sin(randLon) * GLOBE_R * 0.78,
            masterGlobe.position.y + Math.sin(randLat) * GLOBE_R * 0.78,
            GLOBE_R * 0.98
          );
          paperTrailPoints.visible = true;
          paperTrailHistory.length = 0;

          // Transition immediately into a relaxed, natural multi-second sky roam!
          birdState.phase = 'roam_sky';
          birdState.phaseTime = 0;
          birdState.roamDuration = rnd(5.5, 7.8);
          birdState.roamSeed = rnd(0, Math.PI * 2);
        }
      }

      // Hard safety guard: bird stays visible in front of globe & inside hero frustum
      birdState.pos.z = THREE.MathUtils.clamp(birdState.pos.z, 1.12, 1.95);
      birdState.pos.x = THREE.MathUtils.clamp(birdState.pos.x, -vw * 0.52, vw * 0.82);
      birdState.pos.y = THREE.MathUtils.clamp(birdState.pos.y, -vh * 0.36, vh * 0.48);

      // Smooth natural aerodynamic orientation
      tmpBirdVel.subVectors(birdState.pos, tmpPrevBirdPos);
      const moveLen = tmpBirdVel.length();
      if (moveLen > 0.0004 && bodyYawOverride === null) {
        const desiredYaw = Math.atan2(tmpBirdVel.x, tmpBirdVel.z);
        const dy = Math.atan2(Math.sin(desiredYaw - birdState.yaw), Math.cos(desiredYaw - birdState.yaw));
        birdState.yawRate = THREE.MathUtils.lerp(birdState.yawRate, THREE.MathUtils.clamp(dy * 4.5, -3.0, 3.0), Math.min(1, dt * 4.8));
        birdState.yaw += dy * Math.min(1, dt * 5.8);
        const targetPitch = THREE.MathUtils.clamp(-Math.asin(THREE.MathUtils.clamp(tmpBirdVel.y / moveLen, -0.52, 0.52)), -0.44, 0.44);
        birdState.pitch = THREE.MathUtils.lerp(birdState.pitch, targetPitch, Math.min(1, dt * 5.2));
        const targetBank = THREE.MathUtils.clamp(-birdState.yawRate * 0.28, -0.46, 0.46);
        birdState.bank = THREE.MathUtils.lerp(birdState.bank, targetBank, Math.min(1, dt * 4.8));
      } else {
        if (bodyYawOverride !== null) {
          const dy = Math.atan2(Math.sin(bodyYawOverride - birdState.yaw), Math.cos(bodyYawOverride - birdState.yaw));
          birdState.yaw += dy * Math.min(1, dt * 6.5);
        }
        if (bodyPitchOverride !== null) {
          birdState.pitch = THREE.MathUtils.lerp(birdState.pitch, bodyPitchOverride, Math.min(1, dt * 6.5));
        }
        if (bodyBankOverride !== null) {
          birdState.bank = THREE.MathUtils.lerp(birdState.bank, bodyBankOverride, Math.min(1, dt * 6.5));
        }
      }

      // Smoothly interpolate wings, legs, tail fan, and independent head turns
      birdState.foldBlend = THREE.MathUtils.lerp(birdState.foldBlend, wantFold, Math.min(1, dt * 7.8));
      birdState.legBlend = THREE.MathUtils.lerp(birdState.legBlend, wantLegs, Math.min(1, dt * 8.5));
      birdState.tailSpread = THREE.MathUtils.lerp(birdState.tailSpread, wantTailSpread, Math.min(1, dt * 7.5));
      birdState.tailPitch = THREE.MathUtils.lerp(birdState.tailPitch, wantTailPitch, Math.min(1, dt * 7.5));
      birdState.headYaw = THREE.MathUtils.lerp(birdState.headYaw, wantHeadYaw, Math.min(1, dt * 8.5));
      birdState.headPitch = THREE.MathUtils.lerp(birdState.headPitch, wantHeadPitch, Math.min(1, dt * 8.5));
      birdState.headRoll = THREE.MathUtils.lerp(birdState.headRoll, wantHeadRoll, Math.min(1, dt * 8.5));
      birdState.flapPhase += dt * flapSpeed;

      // Occasional natural eye blink
      birdState.blinkTimer -= dt;
      if (birdState.blinkTimer <= 0 && birdState.blinkProgress <= 0) {
        birdState.blinkProgress = 0.001;
        birdState.blinkTimer = rnd(2.4, 4.8);
      }
      let lidScale = 0.01;
      if (birdState.blinkProgress > 0) {
        birdState.blinkProgress += dt * 7.5;
        if (birdState.blinkProgress >= 1.0) {
          birdState.blinkProgress = 0;
        } else {
          lidScale = 0.01 + Math.sin(birdState.blinkProgress * Math.PI) * 1.15;
        }
      }
      for (let ei = 0; ei < birdEyelids.length; ei++) {
        birdEyelids[ei].scale.y = lidScale;
        birdEyeHighlights[ei].visible = lidScale < 0.72;
      }

      // Independent head & tail articulation
      birdHeadGroup.rotation.set(birdState.headPitch, birdState.headYaw, birdState.headRoll);
      birdTailGroup.rotation.x = birdState.tailPitch;
      for (let ti = 0; ti < tailFeathers.length; ti++) {
        const tf = tailFeathers[ti];
        tf.pv.rotation.y = tf.basePsi + tf.norm * birdState.tailSpread * 0.42;
      }

      // Wing kinematics: smoothly hug the flanks neatly when perched, graceful deep arc in flight
      const f = birdState.foldBlend;
      const flyShZ = isSoaring
        ? 0.14 + 0.025 * Math.sin(elapsed * 1.9)
        : 0.10 + flapAmp * Math.sin(birdState.flapPhase);
      const flyHandZ = isSoaring
        ? -0.04
        : 0.38 * Math.sin(birdState.flapPhase - 1.15);

      const foldShZ = -0.38;
      const foldShY = 1.24;
      const foldHandZ = -0.22;
      const foldHandY = 0.26;

      wl.sh.rotation.z = THREE.MathUtils.lerp(flyShZ, foldShZ, f);
      wr.sh.rotation.z = THREE.MathUtils.lerp(-flyShZ, -foldShZ, f);
      wl.sh.rotation.y = THREE.MathUtils.lerp(0, foldShY, f);
      wr.sh.rotation.y = THREE.MathUtils.lerp(0, -foldShY, f);
      wl.hand.rotation.z = THREE.MathUtils.lerp(flyHandZ, foldHandZ, f);
      wr.hand.rotation.z = THREE.MathUtils.lerp(-flyHandZ, -foldHandZ, f);
      wl.hand.rotation.y = THREE.MathUtils.lerp(0, foldHandY, f);
      wr.hand.rotation.y = THREE.MathUtils.lerp(0, -foldHandY, f);

      // Alternating articulated legs (walking stride when hopping along search bar, tucked in flight)
      const baseLegRotX = THREE.MathUtils.lerp(1.25, 0.03, birdState.legBlend);
      const legScaleY = THREE.MathUtils.lerp(0.45, 1.0, birdState.legBlend);
      birdLegs[0].rotation.x = baseLegRotX + legStride;
      birdLegs[1].rotation.x = baseLegRotX - legStride;
      birdLegs[0].scale.y = legScaleY;
      birdLegs[1].scale.y = legScaleY;

      birdRoot.position.copy(birdState.pos);
      birdRoot.rotation.set(birdState.pitch, birdState.yaw, birdState.bank);

      // Soft contact shadow tracks directly under the bird's feet as it walks along the search bar!
      perchShadow.position.set(birdState.perchX, searchButtonPerchPos.y - 0.28 * BIRD_SCALE, searchButtonPerchPos.z - 0.01);
      perchShadowMat.opacity = perchShadowOpacity;

      // ── Update Aerodynamic Trail History (cleanly fades out while perched!) ──
      const tailPos = tmpTailPos.copy(tmpTailOffset).applyEuler(birdRoot.rotation).add(birdRoot.position).clone();
      trailHistory.unshift(tailPos);
      if (trailHistory.length > TRAIL_LEN) trailHistory.pop();
      for (let i = 0; i < trailHistory.length; i++) {
        trailPositions[i * 3] = trailHistory[i].x;
        trailPositions[i * 3 + 1] = trailHistory[i].y;
        trailPositions[i * 3 + 2] = trailHistory[i].z;
      }
      trailGeo.attributes.position.needsUpdate = true;
      birdTrailPoints.visible = showTrail || trailMat.opacity > 0.01;
      trailMat.opacity = THREE.MathUtils.lerp(trailMat.opacity, showTrail ? 1.0 : 0.0, Math.min(1, dt * 6.0));

      // ─────────────────────────────────────────────────────────
      // 5. PAPER PICKUP, PARABOLIC THROW & GLOBE CONNECTION BUILDING
      // ─────────────────────────────────────────────────────────
      if (courierPhase === 1) {
        // Floating glowing research paper waiting to be collected by the bird
        courierProgress = Math.min(1, courierProgress + dt * 2.4);
        paperMat.opacity = easeOutCubic(courierProgress);
        paperHaloMat.opacity = easeOutCubic(courierProgress) * (0.48 + 0.14 * Math.sin(elapsed * 5.0));
        paperHalo.scale.setScalar(0.23 + 0.04 * Math.sin(elapsed * 5.0));
        activePaper.position.set(
          paperPickupPos.x,
          paperPickupPos.y + Math.sin(elapsed * 3.2) * 0.025,
          paperPickupPos.z
        );
        activePaper.rotation.set(0.08 * Math.sin(elapsed * 2.1), elapsed * 0.7, 0.12 * Math.cos(elapsed * 1.8));
      } else if (courierPhase === 2) {
        // Bird carrying the collected paper securely underneath while flying to throw launch spot
        courierProgress = Math.min(1, courierProgress + dt * 3.2);
        paperMat.opacity = 1.0;
        paperHaloMat.opacity = 0.35 + 0.10 * Math.sin(elapsed * 8.0);
        paperHalo.scale.setScalar(0.20 + 0.03 * Math.sin(elapsed * 8.0));
        activePaper.position.copy(tmpQuad.copy(tmpCarryOffset).applyEuler(birdRoot.rotation).add(birdRoot.position));
        activePaper.rotation.copy(birdRoot.rotation);
        activePaper.rotation.x += 0.25;
      } else if (courierPhase === 3) {
        // Parabolic toss across the mountain sky straight into the 3D globe!
        courierProgress += dt * 0.76; // ~1.3s crisp energetic throw arc
        const t = Math.min(1.0, courierProgress);
        const arcY = Math.sin(t * Math.PI) * 0.36;
        activePaper.position.lerpVectors(throwStartPos, throwDestPos, t);
        activePaper.position.y += arcY;
        paperHaloMat.opacity = 0.42 * (1 - t * 0.4);
        paperHalo.scale.setScalar(0.20);

        // Aerodynamic paper tumble
        activePaper.rotation.x += dt * 5.2;
        activePaper.rotation.y += dt * 3.4;
        activePaper.rotation.z += dt * 1.8;

        paperTrailHistory.unshift(activePaper.position.clone());
        if (paperTrailHistory.length > PAPER_TRAIL_LEN) paperTrailHistory.pop();
        for (let i = 0; i < paperTrailHistory.length; i++) {
          paperTrailPositions[i * 3] = paperTrailHistory[i].x;
          paperTrailPositions[i * 3 + 1] = paperTrailHistory[i].y;
          paperTrailPositions[i * 3 + 2] = paperTrailHistory[i].z;
        }
        paperTrailGeo.attributes.position.needsUpdate = true;

        if (courierProgress >= 1.0) {
          // Paper impacts Earth! Trigger dual shockwave ripples + sprout 3 citation connections
          courierPhase = 4;
          courierProgress = 0;
          activePaper.visible = false;
          paperTrailPoints.visible = false;
          paperMat.opacity = 0;
          paperHaloMat.opacity = 0;

          rippleProg = 0;
          rippleMesh.position.copy(throwDestPos);
          rippleMesh2.position.copy(throwDestPos);
          rippleMesh.quaternion.copy(camera.quaternion);
          rippleMesh2.quaternion.copy(camera.quaternion);

          const localImpact = spinGroup.worldToLocal(tmpLocalImpact.copy(throwDestPos)).normalize().multiplyScalar(GLOBE_R).clone();
          impactBeacon.position.copy(localImpact).multiplyScalar(1.015);
          (impactBeacon.material as THREE.SpriteMaterial).opacity = 1.0;
          impactBeacon.scale.setScalar(0.09);

          const sortedHubs = researchNodes
            .map((nodePos, idx) => ({ pos: nodePos, idx, dist: nodePos.distanceTo(localImpact) }))
            .sort((a, b) => a.dist - b.dist)
            .slice(0, 3);

          dynamicCurves.length = 0;
          sortedHubs.forEach((hub, k) => {
            const mid = new THREE.Vector3().addVectors(localImpact, hub.pos).multiplyScalar(0.5);
            const dist = localImpact.distanceTo(hub.pos);
            mid.normalize().multiplyScalar(GLOBE_R * (1.08 + dist * 0.16));
            const curve = new THREE.QuadraticBezierCurve3(localImpact, mid, hub.pos);
            dynamicCurves.push(curve);

            (dynamicLines[k].material as THREE.LineBasicMaterial).opacity = 0.95;
            dynamicBeads[k].visible = true;
          });
        }
      } else if (courierPhase === 4) {
        // Connection Building Animation (Arcs draw in real-time on the globe)
        courierProgress += dt * 0.72;
        const connT = Math.min(1.0, courierProgress);

        dynamicCurves.forEach((curve, k) => {
          const geo = dynamicGeos[k];
          const pos = geo.attributes.position as THREE.BufferAttribute;
          const numSteps = 30;

          for (let s = 0; s <= numSteps; s++) {
            const tFrac = Math.min(s / numSteps, connT);
            const pt = curve.getPoint(tFrac);
            pos.setXYZ(s, pt.x, pt.y, pt.z);
          }
          pos.needsUpdate = true;

          const bead = dynamicBeads[k];
          const headPt = curve.getPoint(connT);
          bead.position.copy(headPt).multiplyScalar(1.01);
          bead.scale.setScalar(0.85 + 0.35 * Math.sin(elapsed * 12));
        });

        (impactBeacon.material as THREE.SpriteMaterial).opacity = 1.0 - connT * 0.35;
        impactBeacon.scale.setScalar(0.09 + 0.03 * Math.sin(elapsed * 8));

        if (courierProgress >= 1.0) {
          courierPhase = 5;
          courierProgress = 0;
        }
      } else if (courierPhase === 5) {
        courierProgress += dt * 0.48;
        const fade = Math.max(0, 1.0 - courierProgress);
        dynamicLines.forEach(l => {
          (l.material as THREE.LineBasicMaterial).opacity = fade * 0.8;
        });
        dynamicBeads.forEach(b => {
          b.visible = fade > 0.15;
        });
        (impactBeacon.material as THREE.SpriteMaterial).opacity = fade * 0.5;

        if (courierProgress >= 1.0) {
          courierPhase = 0;
          dynamicLines.forEach(l => { (l.material as THREE.LineBasicMaterial).opacity = 0; });
          dynamicBeads.forEach(b => { b.visible = false; });
        }
      }

      // Dual shockwave ripples expanding across Earth surface
      if (rippleProg < 1.0) {
        rippleProg += dt * 1.5;
        rippleMesh.scale.setScalar(0.2 + rippleProg * 1.6);
        rippleMat.opacity = (1.0 - rippleProg) * 0.9;
        rippleMesh2.scale.setScalar(0.12 + rippleProg * 1.3);
        rippleMat2.opacity = (1.0 - rippleProg) * 0.7;
      } else {
        rippleMat.opacity = 0;
        rippleMat2.opacity = 0;
      }

      // ─────────────────────────────────────────────────────────
      // 6. UPDATE SVG GLOBE RIM ANCHORS WITHOUT REACT RE-RENDERS
      // ─────────────────────────────────────────────────────────
      const screenPerWorldY = H / (2 * Math.tan(THREE.MathUtils.degToRad(19)) * 5.2);
      const anchorDeltaPx = -bobY * screenPerWorldY;
      if (Math.abs(anchorDeltaPx - lastAnchorDeltaPx) >= 0.45) {
        lastAnchorDeltaPx = anchorDeltaPx;
        for (let idx = 0; idx < pillDefs.length; idx++) {
          const p = pillDefs[idx];
          const baseY = pillBaseAnchorY[p.id];
          if (baseY === undefined) continue;
          const nextAy = (baseY + anchorDeltaPx).toFixed(1);
          const refs = svgBeaconRefs.current[p.id];
          if (!refs) continue;
          if (refs.lineGlow) refs.lineGlow.setAttribute('y2', nextAy);
          if (refs.lineMain) refs.lineMain.setAttribute('y2', nextAy);
          if (refs.halo) refs.halo.setAttribute('cy', nextAy);
          if (refs.midDot) refs.midDot.setAttribute('cy', nextAy);
          if (refs.coreDot) refs.coreDot.setAttribute('cy', nextAy);
        }
      }

      renderer.render(scene, camera);
    };

    startLoop();

    return () => {
      disposed = true;
      stopLoop();
      intersectionObserver?.disconnect();
      document.removeEventListener('visibilitychange', onVisibilityChange);
      resizeObserver.disconnect();
      canvas.removeEventListener('pointerdown', onPointerDown);
      canvas.removeEventListener('pointermove', onPointerMove);
      canvas.removeEventListener('pointerup', onPointerUp);
      canvas.removeEventListener('pointercancel', onPointerUp);
      legGeo.dispose();
      toeGeo.dispose();
      backToeGeo.dispose();
      mLeg.dispose();
      eyelidGeo.dispose();
      eyelidMat.dispose();
      perchShadowTex.dispose();
      perchShadowMat.dispose();
      perchShadow.geometry.dispose();
      paperHaloMat.dispose();
      renderer.dispose();
    };
  }, [perf, searchBarRef, searchButtonRef]);

  return (
    <div
      ref={containerRef}
      className="relative w-full h-full min-h-[420px] lg:min-h-[446px] select-none flex items-center justify-center overflow-visible"
    >
      {/* 3D WebGL Canvas — Transparent alpha, blends cleanly into mountain background image */}
      <canvas
        ref={canvasRef}
        className="w-full h-full cursor-default active:cursor-grabbing block focus:outline-none pointer-events-auto"
        style={{ background: 'transparent' }}
        aria-label="3D Natural Knowledge Earth with soaring research courier bird"
      />

      {/* SVG Connector Lines from HUD Pills to 3D Earth Rim Anchors (Clean, Contoured & Glowing) */}
      <svg
        ref={svgRef}
        className="absolute inset-0 w-full h-full pointer-events-none z-10 overflow-visible"
      >
        <defs>
          <filter id="coreGlow" x="-30%" y="-30%" width="160%" height="160%">
            <feGaussianBlur stdDeviation="2.5" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>
        {pillDefs.map(p => {
          const pos = pillPositions[p.id];
          if (!pos) return null;
          if (!svgBeaconRefs.current[p.id]) svgBeaconRefs.current[p.id] = {};
          const slot = svgBeaconRefs.current[p.id];
          return (
            <g key={p.id}>
              {/* Soft ambient optical glow line */}
              <line
                ref={(el) => { slot.lineGlow = el; }}
                x1={pos.startX}
                y1={pos.startY}
                x2={pos.ax}
                y2={pos.ay}
                stroke={p.color}
                strokeWidth="2.8"
                opacity="0.30"
                filter={useSvgGlow ? 'url(#coreGlow)' : undefined}
              />
              {/* Crisp colored connector line from pill left edge directly to Earth rim beacon */}
              <line
                ref={(el) => { slot.lineMain = el; }}
                x1={pos.startX}
                y1={pos.startY}
                x2={pos.ax}
                y2={pos.ay}
                stroke={p.color}
                strokeWidth="1.3"
                opacity="0.85"
              />
              {/* Multi-tier glowing beacon on Earth rim */}
              <circle
                ref={(el) => { slot.halo = el; }}
                cx={pos.ax}
                cy={pos.ay}
                r="6.5"
                fill={p.color}
                opacity="0.45"
                filter={useSvgGlow ? 'url(#coreGlow)' : undefined}
              />
              <circle
                ref={(el) => { slot.midDot = el; }}
                cx={pos.ax}
                cy={pos.ay}
                r="3.5"
                fill={p.color}
                opacity="0.95"
              />
              <circle
                ref={(el) => { slot.coreDot = el; }}
                cx={pos.ax}
                cy={pos.ay}
                r="1.5"
                fill="#ffffff"
              />
            </g>
          );
        })}
      </svg>

      {/* 7 Neatly Arranged Contoured Interactive Frosted Glass HUD Pills */}
      {pillDefs.map(p => {
        const pos = pillPositions[p.id];
        if (!pos) return null;
        const Icon = p.icon;
        return (
          <button
            key={p.id}
            type="button"
            onClick={p.action}
            style={{
              left: `${pos.startX}px`,
              top: `${pos.startY}px`,
              transform: 'translateY(-50%)',
              borderColor: 'rgba(255, 255, 255, 0.22)',
              boxShadow: `0 8px 32px rgba(0, 0, 0, 0.36), 0 0 16px ${p.color}18`
            }}
            className="absolute z-20 flex items-center gap-2 sm:gap-2.5 px-3 py-1.5 sm:px-3.5 sm:py-2 rounded-full bg-slate-900/45 dark:bg-[#071328]/55 hover:bg-slate-800/60 dark:hover:bg-[#0c1f44]/75 text-white text-[11px] sm:text-xs font-semibold backdrop-blur-xl transition-all duration-200 hover:scale-105 hover:border-white/40 border cursor-pointer pointer-events-auto whitespace-nowrap group"
          >
            <Icon
              className="w-3.5 h-3.5 sm:w-4 sm:h-4 flex-shrink-0 transition-transform group-hover:scale-110"
              style={{ color: p.color, filter: `drop-shadow(0 0 6px ${p.color})` }}
            />
            <span className="leading-none text-white/95 group-hover:text-white font-medium tracking-tight transition-colors">
              {p.name}
            </span>
            <span className="text-[9.5px] sm:text-[10px] font-mono px-2 py-0.5 rounded-full font-bold leading-none bg-white/15 text-white/90 border border-white/20 group-hover:bg-white/25 transition-colors shadow-sm">
              {p.tag}
            </span>
          </button>
        );
      })}

      {/* Drag hint at bottom right */}
      <div className="absolute bottom-2 right-3 flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-slate-900/60 dark:bg-black/60 border border-white/10 text-[9.5px] text-cyan-200/80 pointer-events-none backdrop-blur-sm z-10">
        <RotateCcw className="w-2.5 h-2.5 text-cyan-400" />
        <span>Drag to rotate Earth</span>
      </div>
    </div>
  );
};
