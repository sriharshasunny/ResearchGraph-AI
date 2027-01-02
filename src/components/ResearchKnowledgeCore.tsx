import React, { useCallback, useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { useApp } from '../context/AppContext';
import type { PageType } from '../types';
import { GLOBE_RAW_BASE64 } from './researchGraphGlobeRaw';
import { BIRD_CONFIG, BirdBehaviorController, type BirdAnchors } from './birdBehaviorController';
import { UFO_CONFIG, UfoBehaviorController } from './ufoBehaviorController';
import { Compass, Network, RotateCcw, Search, Sparkles } from 'lucide-react';

interface OrbitLabelDef {
  id: 'discover' | 'connect' | 'analyze' | 'advance';
  label: string;
  page: PageType;
  color: string;
  splitColors: [number, number, number];
  /** Rim angle in radians around the globe (0 = right, -PI/2 = top). */
  angle: number;
  side: 'left' | 'right';
  spinDir: number;
  icon: typeof Search;
}

const ORBIT_LABELS: readonly OrbitLabelDef[] = [
  {
    id: 'discover',
    label: 'Discover',
    page: 'search',
    color: '#38bdf8',
    splitColors: [0x38bdf8, 0x6366f1, 0xa5f3fc],
    angle: -Math.PI * 0.72,
    side: 'left',
    spinDir: 0.19,
    icon: Search,
  },
  {
    id: 'connect',
    label: 'Connect',
    page: 'graph',
    color: '#10b981',
    splitColors: [0x10b981, 0x14b8a6, 0x38bdf8],
    angle: -Math.PI * 0.28,
    side: 'right',
    spinDir: -0.19,
    icon: Network,
  },
  {
    id: 'analyze',
    label: 'Analyze',
    page: 'chat',
    color: '#a855f7',
    splitColors: [0xa855f7, 0xec4899, 0x818cf8],
    angle: Math.PI * 0.28,
    side: 'right',
    spinDir: -0.21,
    icon: Sparkles,
  },
  {
    id: 'advance',
    label: 'Advance',
    page: 'gaps',
    color: '#f59e0b',
    splitColors: [0xf59e0b, 0xfb7185, 0xfde68a],
    angle: Math.PI * 0.72,
    side: 'left',
    spinDir: 0.21,
    icon: Compass,
  },
] as const;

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
  const { setActivePage } = useApp();
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const globeDragRef = useRef<HTMLDivElement>(null);
  const ringPulseRef = useRef<{ colors: [number, number, number]; spinDir: number; seq: number }>({
    colors: [0x38bdf8, 0x6366f1, 0xa5f3fc],
    spinDir: 0.19,
    seq: 0,
  });
  const orbitLineRefs = useRef<Record<string, {
    line?: SVGLineElement | null;
    glow?: SVGLineElement | null;
    halo?: SVGCircleElement | null;
    dot?: SVGCircleElement | null;
  }>>({});

  const [activeLabelId, setActiveLabelId] = useState<OrbitLabelDef['id'] | null>(null);
  const [orbitLayout, setOrbitLayout] = useState<
    Record<string, { px: number; py: number; ax: number; ay: number; lineEndX: number }>
  >({});
  const [perf] = useState<CorePerfProfile>(detectCorePerfProfile);

  const handleOrbitClick = useCallback((def: OrbitLabelDef) => {
    ringPulseRef.current = {
      colors: def.splitColors,
      spinDir: def.spinDir,
      seq: ringPulseRef.current.seq + 1,
    };
    if (activeLabelId === def.id) {
      if (onNavigate) onNavigate(def.page);
      else setActivePage(def.page);
      return;
    }
    setActiveLabelId(def.id);
  }, [activeLabelId, onNavigate, setActivePage]);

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

    // Natural Clouds Layer from landing page (4-steps-old bright procedural Earth)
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
    const mPrim = fmat(featherTex('#152e55', '#c7e4ff', 0.12));
    const mSec = fmat(featherTex('#7294b5', '#e5f2ff', 0.07));
    const mCov = fmat(featherTex('#c4cdda', '#e4e9f0', 0.05));
    const mWht = fmat(featherTex('#f6f8fb', '#ffffff', 0.02));

    const fGeo = (w: number, L: number, cam: number) => {
      const g = new THREE.PlaneGeometry(w, L, 2, 7);
      g.translate(0, L / 2, 0);
      const p = g.attributes.position;
      for (let i = 0; i < p.count; i++) {
        const t = p.getY(i) / L;
        p.setX(i, p.getX(i) * (1 - 0.48 * t ** 3));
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
    const billEdge = new THREE.Mesh(new THREE.ConeGeometry(.005, .16, 8).rotateX(Math.PI / 2),
      new THREE.MeshStandardMaterial({ color: 0x95461a }));
    billEdge.position.set(0, -.029, .312);
    birdHeadGroup.add(billEdge);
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

    // Collect bird materials once so diving into the mountains smoothly fades opacity & blends into alpine mist
    const birdFadeMaterials: Array<{
      mat: THREE.MeshStandardMaterial | THREE.MeshBasicMaterial;
      baseColor: THREE.Color;
      baseEmissive?: THREE.Color;
      baseEmissiveIntensity?: number;
      hasAlphaTest: boolean;
    }> = [];
    const seenBirdMats = new Set<THREE.Material>();
    birdRoot.traverse(obj => {
      if (obj instanceof THREE.Mesh && obj.material instanceof THREE.Material && !seenBirdMats.has(obj.material)) {
        seenBirdMats.add(obj.material);
        if (obj.material instanceof THREE.MeshStandardMaterial || obj.material instanceof THREE.MeshBasicMaterial) {
          birdFadeMaterials.push({
            mat: obj.material,
            baseColor: obj.material.color.clone(),
            baseEmissive: obj.material instanceof THREE.MeshStandardMaterial ? obj.material.emissive.clone() : undefined,
            baseEmissiveIntensity: obj.material instanceof THREE.MeshStandardMaterial ? obj.material.emissiveIntensity : undefined,
            hasAlphaTest: obj.material.alphaTest > 0,
          });
        }
      }
    });
    const MOUNTAIN_MIST_COLOR = new THREE.Color(0xcad9ec);

    // High-visibility scholar bird scale for clear open-sky flight silhouettes
    const BIRD_SCALE = BIRD_CONFIG.scale;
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
    // 3A. PRISMATIC COLOR-SPLITTING ORBIT RINGS (TRIGGERED BY LABEL CLICKS)
    // ─────────────────────────────────────────────────────────────
    const SPLIT_RING_COUNT = 3;
    const splitRings: Array<{
      mesh: THREE.Mesh;
      mat: THREE.MeshBasicMaterial;
      geo: THREE.TorusGeometry;
      tiltX: number;
      tiltZ: number;
      delay: number;
      targetScale: number;
      spinRate: number;
    }> = [];
    const ringTilts: Array<[number, number, number, number, number]> = [
      // [tiltX, tiltZ, delay, targetScale, spinRate]
      [Math.PI * 0.42, -0.18, 0.0, 1.38, 1.6],
      [Math.PI * 0.56, 0.46, 0.07, 1.56, -2.1],
      [Math.PI * 0.34, -0.62, 0.14, 1.72, 2.5],
    ];
    for (let ri = 0; ri < SPLIT_RING_COUNT; ri++) {
      const [tiltX, tiltZ, delay, targetScale, spinRate] = ringTilts[ri];
      const geo = new THREE.TorusGeometry(GLOBE_R * 1.02, 0.011 - ri * 0.002, 12, 96);
      const mat = new THREE.MeshBasicMaterial({
        color: 0x38bdf8,
        transparent: true,
        opacity: 0,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.rotation.set(tiltX, 0, tiltZ);
      mesh.visible = false;
      masterGlobe.add(mesh);
      splitRings.push({ mesh, mat, geo, tiltX, tiltZ, delay, targetScale, spinRate });
    }
    const splitWaveGeo = new THREE.RingGeometry(GLOBE_R * 1.00, GLOBE_R * 1.045, 72);
    const splitWaveMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    const splitWaveMesh = new THREE.Mesh(splitWaveGeo, splitWaveMat);
    splitWaveMesh.visible = false;
    masterGlobe.add(splitWaveMesh);

    let lastSeenPulseSeq = ringPulseRef.current.seq;
    let ringPulseElapsed = 99;
    const RING_PULSE_DURATION = 2.4;

    // ─────────────────────────────────────────────────────────────
    // 3B. CLASSIC HIGH-FIDELITY HERO UFO (RESTORED FROM 9880fdb)
    // ─────────────────────────────────────────────────────────────
    const ufoPT = (() => {
      const c = mkc(512, 64), x = c.getContext('2d')!;
      x.fillStyle = '#808080'; x.fillRect(0, 0, 512, 64);
      x.strokeStyle = '#303030'; x.lineWidth = 2;
      for (let i = 0; i <= 16; i++) {
        x.beginPath(); x.moveTo(i * 32, 0); x.lineTo(i * 32, 64); x.stroke();
      }
      const t = tex(c);
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.repeat.set(3, 2);
      return t;
    })();

    const ufoHT = (() => {
      const c = mkc(512, 128), x = c.getContext('2d')!;
      const g = x.createLinearGradient(0, 0, 0, 128);
      g.addColorStop(0, '#8e9bb4'); g.addColorStop(0.5, '#c3ccdc'); g.addColorStop(1, '#7f8aa2');
      x.fillStyle = g; x.fillRect(0, 0, 512, 128);
      for (let i = 0; i < 16; i++) {
        if (i % 3 === 0) { x.fillStyle = 'rgba(40,60,100,0.18)'; x.fillRect(i * 32, 0, 32, 128); }
        x.fillStyle = 'rgba(20,30,50,0.5)'; x.fillRect(i * 32, 0, 1.5, 128);
      }
      const t = tex(c);
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      return t;
    })();

    const ufoWT = (() => {
      const c = mkc(512, 32), x = c.getContext('2d')!;
      x.fillStyle = '#000'; x.fillRect(0, 0, 512, 32);
      for (let i = 0; i < 32; i++) {
        x.fillStyle = i % 5 === 0 ? '#ffc86a' : '#8fe8ff';
        x.fillRect(i * 16 + 3, 10, 10, 12);
      }
      const t = tex(c);
      t.wrapS = THREE.RepeatWrapping;
      return t;
    })();

    const ufoRoot = new THREE.Group();
    ufoRoot.rotation.order = 'YXZ';
    ufoRoot.visible = false;
    const ufoModel = new THREE.Group();
    ufoRoot.add(ufoModel);

    const ufoGeosToDispose: THREE.BufferGeometry[] = [];
    const ufoMatsToDispose: THREE.Material[] = [];
    const trackUfoGeo = <T extends THREE.BufferGeometry>(g: T): T => { ufoGeosToDispose.push(g); return g; };
    const trackUfoMat = <T extends THREE.Material>(m: T): T => { ufoMatsToDispose.push(m); return m; };

    const ufoHullMat = trackUfoMat(new THREE.MeshStandardMaterial({
      map: ufoHT, color: 0xe6ecf6, metalness: 0.72, roughness: 0.3, bumpMap: ufoPT, bumpScale: 0.5, side: THREE.DoubleSide
    }));
    const ufoDarkMat = trackUfoMat(new THREE.MeshStandardMaterial({ color: 0x2a3042, metalness: 0.9, roughness: 0.4 }));
    const ufoGmMat = (c: number) => trackUfoMat(new THREE.MeshBasicMaterial({ color: c, side: THREE.DoubleSide }));

    const ufoHullGeo = trackUfoGeo(new THREE.LatheGeometry([
      [0, -0.45], [0.34, -0.43], [0.5, -0.37], [0.9, -0.3], [1.3, -0.19],
      [1.55, -0.09], [1.66, 0], [1.55, 0.08], [1.3, 0.15], [0.95, 0.22],
      [0.7, 0.29], [0.52, 0.33], [0, 0.34]
    ].map(q => new THREE.Vector2(q[0], q[1])), 64));
    ufoModel.add(new THREE.Mesh(ufoHullGeo, ufoHullMat));

    const ufoBand = new THREE.Mesh(
      trackUfoGeo(new THREE.CylinderGeometry(1.67, 1.67, 0.13, 48, 1, true)),
      trackUfoMat(new THREE.MeshStandardMaterial({
        color: 0x10151f, emissive: 0xffffff, emissiveMap: ufoWT, emissiveIntensity: 1.6, metalness: 0.6, roughness: 0.4, side: THREE.DoubleSide
      }))
    );
    ufoModel.add(ufoBand);

    const ufoCollar = new THREE.Mesh(trackUfoGeo(new THREE.TorusGeometry(0.68, 0.045, 10, 48)), ufoDarkMat);
    ufoCollar.rotation.x = Math.PI / 2;
    ufoCollar.position.y = 0.3;
    ufoModel.add(ufoCollar);

    const ufoAccMat = ufoGmMat(0x66e8ff);
    const ufoAcc = new THREE.Mesh(trackUfoGeo(new THREE.TorusGeometry(1.64, 0.018, 8, 96)), ufoAccMat);
    ufoAcc.rotation.x = Math.PI / 2;
    ufoAcc.position.y = 0.075;
    ufoModel.add(ufoAcc);

    const ufoVentGeo = trackUfoGeo(new THREE.BoxGeometry(0.2, 0.03, 0.07));
    const ufoSlitGeo = trackUfoGeo(new THREE.BoxGeometry(0.16, 0.012, 0.025));
    for (let i = 0; i < 10; i++) {
      const a = (i / 10) * Math.PI * 2;
      const v = new THREE.Mesh(ufoVentGeo, ufoDarkMat);
      const s = new THREE.Mesh(ufoSlitGeo, ufoAccMat);
      v.position.set(Math.cos(a) * 1.12, 0.2, Math.sin(a) * 1.12);
      v.rotation.y = -a;
      s.position.set(Math.cos(a) * 1.12, 0.218, Math.sin(a) * 1.12);
      s.rotation.y = -a;
      ufoModel.add(v, s);
    }

    const ufoDome = new THREE.Mesh(
      trackUfoGeo(new THREE.SphereGeometry(0.64, 36, 20, 0, Math.PI * 2, 0, Math.PI / 2)),
      trackUfoMat(new THREE.MeshPhysicalMaterial({
        color: 0x9fd8ff, metalness: 0, roughness: 0.03, transparent: true, opacity: 0.45, clearcoat: 1, emissive: 0x0a3a66, emissiveIntensity: 0.5, side: THREE.DoubleSide
      }))
    );
    ufoDome.position.y = 0.3;
    ufoDome.scale.y = 0.85;
    ufoModel.add(ufoDome);

    const alienMat = trackUfoMat(new THREE.MeshStandardMaterial({ color: 0x6f8a78, roughness: 0.6 }));
    const alienHead = new THREE.Mesh(trackUfoGeo(new THREE.SphereGeometry(0.075, 12, 10)), alienMat);
    alienHead.scale.set(1, 1.35, 1);
    alienHead.position.set(0, 0.62, 0);
    ufoModel.add(alienHead);

    const alienBody = new THREE.Mesh(trackUfoGeo(new THREE.ConeGeometry(0.1, 0.26, 10)), alienMat);
    alienBody.position.set(0, 0.42, 0);
    ufoModel.add(alienBody);

    const alienEyeGeo = trackUfoGeo(new THREE.SphereGeometry(0.02, 8, 6));
    const alienEyeMat = ufoGmMat(0x000000);
    [-1, 1].forEach(s => {
      const eye = new THREE.Mesh(alienEyeGeo, alienEyeMat);
      eye.position.set(s * 0.035, 0.64, 0.06);
      ufoModel.add(eye);
    });

    const consoleMesh = new THREE.Mesh(
      trackUfoGeo(new THREE.CylinderGeometry(0.3, 0.34, 0.04, 18)),
      trackUfoMat(new THREE.MeshStandardMaterial({ color: 0x1a3a5a, emissive: 0x2a8acf, emissiveIntensity: 0.5 }))
    );
    consoleMesh.position.y = 0.34;
    ufoModel.add(consoleMesh);

    const ufoAnt = new THREE.Mesh(trackUfoGeo(new THREE.CylinderGeometry(0.012, 0.02, 0.4, 8)), ufoDarkMat);
    ufoAnt.position.y = 1.04;
    ufoModel.add(ufoAnt);
    const ufoTipMat = trackUfoMat(new THREE.MeshBasicMaterial({ color: 0xff5a5a }));
    const ufoTip = new THREE.Mesh(trackUfoGeo(new THREE.SphereGeometry(0.04, 10, 8)), ufoTipMat);
    ufoTip.position.y = 1.24;
    ufoModel.add(ufoTip);

    const ufoEm = new THREE.Mesh(trackUfoGeo(new THREE.CircleGeometry(0.34, 32)), ufoGmMat(0x7ff0ff));
    ufoEm.rotation.x = Math.PI / 2;
    ufoEm.position.y = -0.455;
    ufoModel.add(ufoEm);

    const ufoBottomGlowMat = trackUfoMat(new THREE.SpriteMaterial({
      map: glowT,
      color: 0x44ddff,
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    }));
    const ufoBottomGlow = new THREE.Sprite(ufoBottomGlowMat);
    ufoBottomGlow.scale.set(2.6, 2.6, 1);
    ufoBottomGlow.position.y = -0.55;
    ufoModel.add(ufoBottomGlow);

    const ufoRingGroup = new THREE.Group();
    const ufoLrGeo = trackUfoGeo(new THREE.SphereGeometry(0.045, 8, 8));
    const ufoLrAmberMat = ufoGmMat(0xffc86a);
    const ufoLrCyanMat = ufoGmMat(0x66f0ff);
    for (let i = 0; i < 14; i++) {
      const a = (i / 14) * Math.PI * 2;
      const l = new THREE.Mesh(ufoLrGeo, i % 2 ? ufoLrAmberMat : ufoLrCyanMat);
      l.position.set(Math.cos(a) * 1.1, -0.36, Math.sin(a) * 1.1);
      ufoRingGroup.add(l);
    }
    ufoModel.add(ufoRingGroup);

    const ufoLr2Group = new THREE.Group();
    const ufoLr2Geo = trackUfoGeo(new THREE.SphereGeometry(0.03, 8, 8));
    const ufoLr2CoralMat = ufoGmMat(0xff9a5a);
    const ufoLr2AquaMat = ufoGmMat(0x9fe8ff);
    for (let i = 0; i < 10; i++) {
      const a = (i / 10) * Math.PI * 2;
      const l = new THREE.Mesh(ufoLr2Geo, i % 2 ? ufoLr2CoralMat : ufoLr2AquaMat);
      l.position.set(Math.cos(a) * 1.3, 0.17, Math.sin(a) * 1.3);
      ufoLr2Group.add(l);
    }
    ufoModel.add(ufoLr2Group);

    const ufoFadeMaterials: Array<{
      mat: THREE.MeshStandardMaterial | THREE.MeshBasicMaterial | THREE.MeshPhysicalMaterial;
      baseColor: THREE.Color;
      baseOpacity: number;
      baseEmissiveIntensity?: number;
    }> = [];
    const seenUfoMats = new Set<THREE.Material>();
    ufoRoot.traverse(obj => {
      if (obj instanceof THREE.Mesh && obj.material instanceof THREE.Material && !seenUfoMats.has(obj.material)) {
        seenUfoMats.add(obj.material);
        if (
          obj.material instanceof THREE.MeshStandardMaterial ||
          obj.material instanceof THREE.MeshBasicMaterial ||
          obj.material instanceof THREE.MeshPhysicalMaterial
        ) {
          ufoFadeMaterials.push({
            mat: obj.material,
            baseColor: obj.material.color.clone(),
            baseOpacity: obj.material.opacity,
            baseEmissiveIntensity:
              obj.material instanceof THREE.MeshStandardMaterial || obj.material instanceof THREE.MeshPhysicalMaterial
                ? obj.material.emissiveIntensity
                : undefined,
          });
        }
      }
    });

    ufoRoot.scale.setScalar(UFO_CONFIG.scale);
    scene.add(ufoRoot);

    const UFO_TRAIL_LEN = 18;
    const ufoTrailPositions = new Float32Array(UFO_TRAIL_LEN * 3);
    const ufoTrailAlphas = new Float32Array(UFO_TRAIL_LEN);
    for (let i = 0; i < UFO_TRAIL_LEN; i++) {
      ufoTrailAlphas[i] = (1.0 - i / UFO_TRAIL_LEN) * 0.42;
    }
    const ufoTrailGeo = new THREE.BufferGeometry();
    ufoTrailGeo.setAttribute('position', new THREE.BufferAttribute(ufoTrailPositions, 3));
    ufoTrailGeo.setAttribute('alpha', new THREE.BufferAttribute(ufoTrailAlphas, 1));
    const ufoTrailMat = new THREE.ShaderMaterial({
      uniforms: { color: { value: new THREE.Color(0x67e8f9) } },
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      vertexShader: `
        attribute float alpha;
        varying float vAlpha;
        void main() {
          vAlpha = alpha;
          vec4 mv = modelViewMatrix * vec4(position, 1.0);
          gl_PointSize = (1.5 + alpha * 3.0) * (20.0 / -mv.z);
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
      `,
    });
    const ufoTrailPoints = new THREE.Points(ufoTrailGeo, ufoTrailMat);
    ufoTrailPoints.visible = false;
    scene.add(ufoTrailPoints);
    const ufoTrailHistory: THREE.Vector3[] = [];

    // ─────────────────────────────────────────────────────────────
    // 4. MODULAR BIRD & UFO BEHAVIOR CONTROLLERS (ALTERNATING SKY)
    // ─────────────────────────────────────────────────────────────
    const prefersReducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    const birdAnchors: BirdAnchors = {
      skyBaselineY: 0.0,
      globePos: masterGlobe.position,
      globeRadius: GLOBE_R,
      viewW: 3.6,
      viewH: 1.8,
      paperPickup: new THREE.Vector3(-0.18, 0.30, 1.48),
      throwLaunch: new THREE.Vector3(-0.10, 0.50, 1.50),
    };
    const tmpRay = new THREE.Vector3();
    const tmpPerchOut = new THREE.Vector3();
    const tmpQuad = new THREE.Vector3();
    let birdController: BirdBehaviorController | null = null;
    const ufoController = new UfoBehaviorController();
    let activeVisitor: 'ufo' | 'bird' = prefersReducedMotion ? 'bird' : 'ufo';
    let handoffCooldown = 0;

    // Paper delivery state (0=hidden, 1=floating at pickup, 2=carried, 3=parabolic toss, 4=building arcs, 5=fade)
    let courierPhase = 0;
    let courierProgress = 0;
    const activePaperPickupPos = new THREE.Vector3(-0.18, 0.30, 1.48);
    const throwStartPos = new THREE.Vector3();
    const throwDestPos = new THREE.Vector3();
    let rippleProg = 1.0;

    // ─────────────────────────────────────────────────────────────
    // 5. DRAG TO ROTATE (DIRECTLY OVER EARTH GLOBE)
    // ─────────────────────────────────────────────────────────────
    let isDragging = false;
    let prevX = 0;
    let rotVelY = 0;
    let targetRotY = 0;

    const dragSurface: HTMLElement = globeDragRef.current ?? canvas;
    const onPointerDown = (e: PointerEvent) => {
      const rect = container.getBoundingClientRect();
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
        dragSurface.setPointerCapture(e.pointerId);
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
      try { dragSurface.releasePointerCapture(e.pointerId); } catch { }
    };

    dragSurface.addEventListener('pointerdown', onPointerDown);
    dragSurface.addEventListener('pointermove', onPointerMove);
    dragSurface.addEventListener('pointerup', onPointerUp);
    dragSurface.addEventListener('pointercancel', onPointerUp);

    const orbitBaseAnchorY: Record<string, number> = {};
    const tmpProj = new THREE.Vector3();
    const tmpBaseGlobePos = new THREE.Vector3();
    const tmpTailOffset = new THREE.Vector3(0, -0.01, -0.06);
    const tmpTailPos = new THREE.Vector3();
    const tmpCarryOffset = new THREE.Vector3(0, -0.045, 0.02);
    const tmpLocalImpact = new THREE.Vector3();

    const computeAndCommitGlobeLayout = () => {
      const vh = 5.2 * Math.tan(THREE.MathUtils.degToRad(19));
      const vw = vh * (W / H);
      if (W >= 1150) {
        tmpBaseGlobePos.set(0.56 * vw, 0, 0);
      } else if (W >= 900) {
        tmpBaseGlobePos.set(0.48 * vw, 0, 0);
      } else {
        tmpBaseGlobePos.set(0, -vh * 0.28, 0);
      }
      masterGlobe.position.x = tmpBaseGlobePos.x;

      tmpProj.copy(tmpBaseGlobePos).project(camera);
      const G_X = (tmpProj.x + 1) * 0.5 * W;
      const G_Y = (1 - tmpProj.y) * 0.5 * H;
      const screenGlobeR = (GLOBE_R / 5.2) * (H / (2 * Math.tan(THREE.MathUtils.degToRad(19))));
      if (globeDragRef.current) {
        const hitR = screenGlobeR * 1.25;
        globeDragRef.current.style.left = `${(G_X - hitR).toFixed(1)}px`;
        globeDragRef.current.style.top = `${(G_Y - hitR).toFixed(1)}px`;
        globeDragRef.current.style.width = `${(hitR * 2).toFixed(1)}px`;
        globeDragRef.current.style.height = `${(hitR * 2).toFixed(1)}px`;
      }

      const nextOrbit: Record<string, { px: number; py: number; ax: number; ay: number; lineEndX: number }> = {};
      const radialOffsetX = screenGlobeR + (W >= 1150 ? 64 : 46);
      const radialOffsetY = screenGlobeR * 0.88 + 18;
      ORBIT_LABELS.forEach(def => {
        const ax = G_X + screenGlobeR * Math.cos(def.angle);
        const ay = G_Y + screenGlobeR * Math.sin(def.angle);
        orbitBaseAnchorY[def.id] = ay;
        const isRight = def.side === 'right';
        const pxRaw = isRight ? G_X + radialOffsetX : G_X - radialOffsetX;
        const px = THREE.MathUtils.clamp(pxRaw, 76, Math.max(76, W - 76));
        const py = THREE.MathUtils.clamp(
          G_Y + (Math.sin(def.angle) >= 0 ? radialOffsetY : -radialOffsetY),
          38,
          Math.max(38, H - 46)
        );
        // Connect line cleanly to the inner edge of the pill facing the globe
        const lineEndX = isRight ? px - 42 : px + 42;
        nextOrbit[def.id] = { px, py, ax, ay, lineEndX };
      });
      setOrbitLayout(nextOrbit);
    };

    const handleResize = () => {
      if (!container) return;
      W = container.clientWidth || 640;
      H = container.clientHeight || 450;
      camera.aspect = W / H;
      camera.updateProjectionMatrix();
      renderer.setSize(W, H);
      computeAndCommitGlobeLayout();
    };

    computeAndCommitGlobeLayout();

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

    // Compute open-sky flight bounds relative to the search bar and Earth globe.
    const updateChoreographyAnchors = () => {
      const cRect = container.getBoundingClientRect();
      const sEl = searchBarRef?.current;
      const bEl = searchButtonRef?.current;
      const SKY_Z = BIRD_CONFIG.foregroundZ;
      const vhCurr = 5.2 * Math.tan(THREE.MathUtils.degToRad(19));
      const vwCurr = vhCurr * (W / (H || 1));
      birdAnchors.viewW = vwCurr;
      birdAnchors.viewH = vhCurr;
      birdAnchors.globePos = masterGlobe.position;

      const refEl = bEl || sEl;
      if (refEl && cRect.width > 0 && cRect.height > 0) {
        const r = refEl.getBoundingClientRect();
        if (r.width > 0 && r.height > 0) {
          const barTopY = (sEl ? sEl.getBoundingClientRect().top : r.top) - cRect.top;
          screenToWorld(r.left - cRect.left + r.width * 0.5, barTopY, SKY_Z, tmpPerchOut);
          birdAnchors.skyBaselineY = tmpPerchOut.y + 0.08;
          // Exact right edge of the left-side hero content column so bird & UFO stay clear of headline/search/chips
          const contentRightPx = (sEl ? sEl.getBoundingClientRect().right : r.right) - cRect.left;
          screenToWorld(contentRightPx, barTopY, SKY_Z, tmpPerchOut);
          birdAnchors.contentRightX = tmpPerchOut.x;
        } else {
          birdAnchors.skyBaselineY = -vhCurr * 0.04;
          birdAnchors.contentRightX = undefined;
        }
      } else {
        birdAnchors.skyBaselineY = -vhCurr * 0.04;
        birdAnchors.contentRightX = undefined;
      }

      const gX = masterGlobe.position.x || 0.85;
      const midX = THREE.MathUtils.lerp(-vwCurr * 0.16, gX - GLOBE_R * 0.96, 0.56);
      birdAnchors.paperPickup.set(
        THREE.MathUtils.clamp(midX, -vwCurr * 0.25, gX - GLOBE_R * 1.16),
        Math.max(0.24, birdAnchors.skyBaselineY + 0.36),
        1.48
      );
      birdAnchors.throwLaunch.set(
        THREE.MathUtils.clamp(birdAnchors.paperPickup.x - 0.14, -vwCurr * 0.20, gX - GLOBE_R * 1.26),
        Math.min(0.66, birdAnchors.paperPickup.y + 0.24),
        1.52
      );
    };

    const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3);

    updateChoreographyAnchors();
    birdController = new BirdBehaviorController(birdAnchors, prefersReducedMotion, !prefersReducedMotion);
    if (!prefersReducedMotion) {
      ufoController.triggerEnter(birdAnchors);
    }

    let animId = 0;
    let isInView = true;
    let disposed = false;
    let elapsed = 0;
    let lastNow = performance.now();
    let fpsWinStart = lastNow;
    let fpsFrames = 0;
    let lastOrbitDeltaPx = 0;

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
        }
        fpsWinStart = now;
        fpsFrames = 0;
      }

      // 1. Globe Panoramic Positioning & Soft Levitation
      const vh = 5.2 * Math.tan(THREE.MathUtils.degToRad(19));
      const vw = vh * (W / H);
      const bobY = Math.sin(elapsed * 0.9) * 0.03;
      if (W >= 1150) {
        masterGlobe.position.x = 0.56 * vw;
        masterGlobe.position.y = bobY;
      } else if (W >= 900) {
        masterGlobe.position.x = 0.48 * vw;
        masterGlobe.position.y = bobY;
      } else {
        masterGlobe.position.x = 0;
        masterGlobe.position.y = -vh * 0.28 + bobY;
      }

      // Check for label-click spin + color-splitting ring pulse
      if (ringPulseRef.current.seq !== lastSeenPulseSeq) {
        lastSeenPulseSeq = ringPulseRef.current.seq;
        ringPulseElapsed = 0;
        rotVelY = ringPulseRef.current.spinDir;
        splitRings.forEach((ring, ri) => {
          ring.mat.color.setHex(ringPulseRef.current.colors[ri % 3]);
          ring.mesh.visible = true;
        });
        splitWaveMat.color.setHex(ringPulseRef.current.colors[0]);
        splitWaveMesh.visible = true;
      }

      // Animate prismatic color-splitting rings expanding around the spinning Earth
      if (ringPulseElapsed < RING_PULSE_DURATION) {
        ringPulseElapsed += dt;
        const globalT = Math.min(1, ringPulseElapsed / RING_PULSE_DURATION);
        splitRings.forEach((ring, ri) => {
          const localRaw = (ringPulseElapsed - ring.delay) / (RING_PULSE_DURATION - ring.delay);
          const localT = Math.max(0, Math.min(1, localRaw));
          if (localT <= 0 || localT >= 1) {
            ring.mat.opacity = 0;
            ring.mesh.visible = false;
            return;
          }
          const expand = easeOutCubic(Math.min(1, localT * 1.4));
          const fadeIn = Math.min(1, localT / 0.14);
          const fadeOut = Math.pow(1 - Math.max(0, (localT - 0.30) / 0.70), 1.45);
          ring.mesh.visible = true;
          ring.mesh.scale.setScalar(1.0 + (ring.targetScale - 1.0) * expand);
          ring.mesh.rotation.set(
            ring.tiltX + Math.sin(localT * Math.PI) * 0.28 * (ri === 1 ? -1 : 1),
            ringPulseElapsed * ring.spinRate,
            ring.tiltZ + localT * 0.55 * (ri % 2 === 0 ? 1 : -1)
          );
          ring.mat.opacity = fadeIn * fadeOut * (0.86 - ri * 0.10);
        });
        splitWaveMesh.quaternion.copy(camera.quaternion);
        splitWaveMesh.scale.setScalar(1.0 + easeOutCubic(globalT) * 0.85);
        splitWaveMat.opacity = Math.sin(Math.min(1, globalT) * Math.PI) * 0.52 * (1 - globalT * 0.45);
      } else if (splitWaveMesh.visible) {
        splitWaveMesh.visible = false;
        splitWaveMat.opacity = 0;
        splitRings.forEach(ring => {
          ring.mesh.visible = false;
          ring.mat.opacity = 0;
        });
      }

      // 2. Drag & Natural Earth Rotation (delta-time normalized for 60/90/120Hz+)
      if (!isDragging) {
        rotVelY *= Math.pow(0.94, dt60);
        targetRotY += rotVelY * dt60;
      }
      spinGroup.rotation.y += (targetRotY - spinGroup.rotation.y) * (1 - Math.pow(0.92, dt60));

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
      // 4. ALTERNATING SKY VISITORS: UFO -> BIRD -> UFO -> BIRD
      // ─────────────────────────────────────────────────────────
      updateChoreographyAnchors();
      const pose = birdController!.update(dt, elapsed, birdAnchors);
      const ufoPose = ufoController.update(dt, elapsed, birdAnchors);

      if (!prefersReducedMotion) {
        if (activeVisitor === 'ufo' && ufoController.isHidden()) {
          handoffCooldown += dt;
          if (handoffCooldown >= 1.0) {
            handoffCooldown = 0;
            activeVisitor = 'bird';
            birdController!.setHoldHidden(true);
            birdController!.triggerEmerge(birdAnchors);
          }
        } else if (activeVisitor === 'bird' && birdController!.isHidden()) {
          handoffCooldown += dt;
          if (handoffCooldown >= 1.0) {
            handoffCooldown = 0;
            activeVisitor = 'ufo';
            ufoController.triggerEnter(birdAnchors);
          }
        } else {
          handoffCooldown = 0;
        }
      }

      // Apply UFO transform with camera-distance compensation so it stays a compact constant size (never balloons when close)
      ufoRoot.position.copy(ufoPose.position);
      ufoRoot.rotation.set(ufoPose.pitch, ufoPose.yaw, ufoPose.bank);
      const ufoDistComp = THREE.MathUtils.clamp((5.2 - ufoPose.position.z) / (5.2 - UFO_CONFIG.foregroundZ), 0.55, 2.2);
      ufoRoot.scale.setScalar(UFO_CONFIG.scale * ufoDistComp * ufoPose.scaleFactor);
      ufoRoot.visible = ufoPose.visibility > 0.015;
      ufoRingGroup.rotation.y = ufoPose.ringAngle;
      ufoLr2Group.rotation.y = -ufoPose.ringAngle * 0.72;
      ufoWT.offset.x = (elapsed * 0.14) % 1;
      ufoTipMat.opacity = (0.35 + 0.65 * (Math.sin(elapsed * 5.2) * 0.5 + 0.5)) * ufoPose.visibility;
      ufoBottomGlowMat.opacity = ufoPose.visibility * ufoPose.glowStrength * 0.55;
      for (let ui = 0; ui < ufoFadeMaterials.length; ui++) {
        const entry = ufoFadeMaterials[ui];
        if (entry.mat === ufoTipMat) {
          entry.mat.transparent = true;
          entry.mat.depthWrite = false;
          continue;
        }
        const targetOp = entry.baseOpacity * ufoPose.visibility;
        entry.mat.transparent = targetOp < 0.99;
        entry.mat.opacity = targetOp;
        entry.mat.depthWrite = targetOp >= 0.99;
        entry.mat.color.copy(entry.baseColor).lerp(MOUNTAIN_MIST_COLOR, ufoPose.mistBlend * 0.65);
        if (
          entry.baseEmissiveIntensity !== undefined &&
          (entry.mat instanceof THREE.MeshStandardMaterial || entry.mat instanceof THREE.MeshPhysicalMaterial)
        ) {
          entry.mat.emissiveIntensity = entry.baseEmissiveIntensity * ufoPose.visibility;
        }
      }
      if (ufoPose.resetTrail || !ufoRoot.visible) {
        ufoTrailHistory.length = 0;
        ufoTrailPoints.visible = false;
        ufoTrailMat.opacity = 0;
      } else {
        ufoTrailHistory.unshift(ufoRoot.position.clone());
        if (ufoTrailHistory.length > UFO_TRAIL_LEN) ufoTrailHistory.pop();
        for (let i = 0; i < ufoTrailHistory.length; i++) {
          ufoTrailPositions[i * 3] = ufoTrailHistory[i].x;
          ufoTrailPositions[i * 3 + 1] = ufoTrailHistory[i].y;
          ufoTrailPositions[i * 3 + 2] = ufoTrailHistory[i].z;
        }
        ufoTrailGeo.attributes.position.needsUpdate = true;
        ufoTrailPoints.visible = ufoPose.trailOpacityTarget > 0.02 || ufoTrailMat.opacity > 0.01;
        ufoTrailMat.opacity = THREE.MathUtils.lerp(ufoTrailMat.opacity, ufoPose.trailOpacityTarget, Math.min(1, dt * 5.0));
      }

      // Apply eye blink
      const lidScale = 0.01 + pose.blink * 1.15;
      for (let ei = 0; ei < birdEyelids.length; ei++) {
        birdEyelids[ei].scale.y = lidScale;
        birdEyeHighlights[ei].visible = lidScale < 0.72;
      }

      // Apply independent head & tail fan articulation
      birdHeadGroup.rotation.set(pose.headPitch, pose.headYaw, pose.headRoll);
      birdTailGroup.rotation.x = pose.tailPitch;
      for (let ti = 0; ti < tailFeathers.length; ti++) {
        const tf = tailFeathers[ti];
        tf.pv.rotation.y = tf.basePsi + tf.norm * pose.tailSpread * 0.44;
      }

      // Apply asymmetric left/right shoulder, hand/wrist, and individual primary feather fan articulation!
      const foldSweepY = pose.wingFold * 1.24;
      wl.sh.rotation.z = pose.leftShoulderZ;
      wr.sh.rotation.z = -pose.rightShoulderZ;
      wl.sh.rotation.y = foldSweepY;
      wr.sh.rotation.y = -foldSweepY;
      wl.hand.rotation.z = pose.handZ;
      wr.hand.rotation.z = -pose.handZ;
      wl.hand.rotation.y = pose.handY;
      wr.hand.rotation.y = -pose.handY;
      for (let fi = 0; fi < wl.fan.length; fi++) {
        const lF = wl.fan[fi];
        const rF = wr.fan[fi];
        // Folded primaries tuck sleekly inward toward 1.46 rad; flight spreads them cleanly!
        const fanAngle = THREE.MathUtils.lerp(1.46, lF.psi, pose.primarySpread);
        lF.pv.rotation.y = fanAngle;
        rF.pv.rotation.y = fanAngle;
      }

      // Apply alternating articulated legs (walking stride, crouch, landing extension, flight tuck)
      birdLegs[0].rotation.x = pose.leftLegRotX;
      birdLegs[1].rotation.x = pose.rightLegRotX;
      birdLegs[0].scale.y = pose.leftLegScaleY;
      birdLegs[1].scale.y = pose.rightLegScaleY;

      birdRoot.position.copy(pose.position);
      birdRoot.rotation.set(pose.pitch, pose.yaw, pose.bank);
      // Camera-distance compensation keeps the bird compact when flying close and shrinks naturally only deep in mountains
      const birdDistComp = THREE.MathUtils.clamp((5.2 - pose.position.z) / (5.2 - BIRD_CONFIG.foregroundZ), 0.55, 2.2);
      birdRoot.scale.setScalar(BIRD_SCALE * birdDistComp * pose.scaleFactor);
      birdRoot.visible = pose.visibility > 0.015;

      // Smoothly blend opacity & atmospheric mist tint as the bird dives deep into / emerges from the mountains
      const isFading = pose.visibility < 0.99;
      for (let mi = 0; mi < birdFadeMaterials.length; mi++) {
        const entry = birdFadeMaterials[mi];
        entry.mat.transparent = isFading;
        entry.mat.opacity = pose.visibility;
        entry.mat.depthWrite = !isFading || entry.hasAlphaTest;
        entry.mat.color.copy(entry.baseColor).lerp(MOUNTAIN_MIST_COLOR, pose.mistBlend * 0.72);
        if (entry.baseEmissive && entry.mat instanceof THREE.MeshStandardMaterial) {
          entry.mat.emissiveIntensity = (entry.baseEmissiveIntensity ?? 0) * (1 - pose.mistBlend * 0.75);
        }
      }

      // Reset wind trail while hidden deep in mountains so re-emergence never stretches a stale line
      if (pose.resetTrail || !birdRoot.visible) {
        trailHistory.length = 0;
        birdTrailPoints.visible = false;
        trailMat.opacity = 0;
      } else {
        const tailPos = tmpTailPos.copy(tmpTailOffset).applyEuler(birdRoot.rotation).add(birdRoot.position).clone();
        trailHistory.unshift(tailPos);
        if (trailHistory.length > TRAIL_LEN) trailHistory.pop();
        for (let i = 0; i < trailHistory.length; i++) {
          trailPositions[i * 3] = trailHistory[i].x;
          trailPositions[i * 3 + 1] = trailHistory[i].y;
          trailPositions[i * 3 + 2] = trailHistory[i].z;
        }
        trailGeo.attributes.position.needsUpdate = true;
        birdTrailPoints.visible = pose.trailOpacityTarget > 0.02 || trailMat.opacity > 0.01;
        trailMat.opacity = THREE.MathUtils.lerp(trailMat.opacity, pose.trailOpacityTarget, Math.min(1, dt * 6.0));
      }

      // Trigger paper errand events emitted by the behavior controller
      if (pose.paperEvent.type === 'reveal_pickup') {
        activePaperPickupPos.copy(pose.paperEvent.position);
        courierPhase = 1;
        courierProgress = 0;
        activePaper.visible = true;
        paperMat.opacity = 0;
        paperHaloMat.opacity = 0;
      } else if (pose.paperEvent.type === 'grab_paper') {
        courierPhase = 2;
        courierProgress = 0;
      } else if (pose.paperEvent.type === 'release_to_globe') {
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
      }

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
          activePaperPickupPos.x,
          activePaperPickupPos.y + Math.sin(elapsed * 3.2) * 0.025,
          activePaperPickupPos.z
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
        courierProgress += dt * 0.56; // ~1.78s graceful flight arc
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

      // Keep orbital hairline rim anchors synced to Earth's gentle vertical bob (zero React re-renders)
      const screenPerWorldY = H / (2 * Math.tan(THREE.MathUtils.degToRad(19)) * 5.2);
      const orbitDeltaPx = -bobY * screenPerWorldY;
      if (Math.abs(orbitDeltaPx - lastOrbitDeltaPx) >= 0.45) {
        lastOrbitDeltaPx = orbitDeltaPx;
        for (let oi = 0; oi < ORBIT_LABELS.length; oi++) {
          const def = ORBIT_LABELS[oi];
          const baseAy = orbitBaseAnchorY[def.id];
          if (baseAy === undefined) continue;
          const nextAy = (baseAy + orbitDeltaPx).toFixed(1);
          const refs = orbitLineRefs.current[def.id];
          if (!refs) continue;
          if (refs.glow) refs.glow.setAttribute('y2', nextAy);
          if (refs.line) refs.line.setAttribute('y2', nextAy);
          if (refs.halo) refs.halo.setAttribute('cy', nextAy);
          if (refs.dot) refs.dot.setAttribute('cy', nextAy);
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
      dragSurface.removeEventListener('pointerdown', onPointerDown);
      dragSurface.removeEventListener('pointermove', onPointerMove);
      dragSurface.removeEventListener('pointerup', onPointerUp);
      dragSurface.removeEventListener('pointercancel', onPointerUp);
      billEdge.geometry.dispose();
      billEdge.material.dispose();
      Object.values(E).forEach(texture => texture.dispose());
      legGeo.dispose();
      toeGeo.dispose();
      backToeGeo.dispose();
      mLeg.dispose();
      eyelidGeo.dispose();
      eyelidMat.dispose();
      ufoPT.dispose();
      ufoHT.dispose();
      ufoWT.dispose();
      ufoGeosToDispose.forEach(g => g.dispose());
      ufoMatsToDispose.forEach(m => m.dispose());
      ufoTrailGeo.dispose();
      ufoTrailMat.dispose();
      splitRings.forEach(r => {
        r.geo.dispose();
        r.mat.dispose();
      });
      splitWaveGeo.dispose();
      splitWaveMat.dispose();
      paperHaloMat.dispose();
      renderer.dispose();
    };
  }, [perf, searchBarRef, searchButtonRef]);

  return (
    <div
      ref={containerRef}
      className="relative w-full h-full min-h-[420px] lg:min-h-[446px] select-none flex items-center justify-center overflow-visible"
    >
      {/* 3D WebGL Canvas — Transparent alpha, pointer-events-none so search bar stays 100% interactive while bird sits cleanly ON TOP */}
      <canvas
        ref={canvasRef}
        className="w-full h-full block focus:outline-none pointer-events-none"
        style={{ background: 'transparent' }}
        aria-label="3D Natural Knowledge Earth with soaring research courier bird"
      />
      {/* Invisible drag handle localized strictly over the 3D Earth globe */}
      <div
        ref={globeDragRef}
        className="absolute rounded-full cursor-grab active:cursor-grabbing pointer-events-auto z-[5]"
        aria-hidden="true"
      />

      {/* Minimal Hairline SVG Connections for the 4 Theme Labels */}
      <svg className="absolute inset-0 w-full h-full pointer-events-none z-10 overflow-visible">
        {ORBIT_LABELS.map(def => {
          const pos = orbitLayout[def.id];
          if (!pos) return null;
          if (!orbitLineRefs.current[def.id]) orbitLineRefs.current[def.id] = {};
          const slot = orbitLineRefs.current[def.id];
          const isActive = activeLabelId === def.id;
          return (
            <g key={def.id}>
              <line
                ref={el => { slot.glow = el; }}
                x1={pos.lineEndX}
                y1={pos.py}
                x2={pos.ax}
                y2={pos.ay}
                stroke={def.color}
                strokeWidth={isActive ? '3' : '2'}
                opacity={isActive ? '0.35' : '0.16'}
              />
              <line
                ref={el => { slot.line = el; }}
                x1={pos.lineEndX}
                y1={pos.py}
                x2={pos.ax}
                y2={pos.ay}
                stroke={def.color}
                strokeWidth={isActive ? '1.6' : '1.1'}
                opacity={isActive ? '0.95' : '0.52'}
              />
              <circle
                ref={el => { slot.halo = el; }}
                cx={pos.ax}
                cy={pos.ay}
                r={isActive ? '6' : '4.5'}
                fill={def.color}
                opacity={isActive ? '0.55' : '0.32'}
              />
              <circle
                ref={el => { slot.dot = el; }}
                cx={pos.ax}
                cy={pos.ay}
                r="2"
                fill="#ffffff"
                opacity={isActive ? '1' : '0.88'}
              />
            </g>
          );
        })}
      </svg>

      {/* 4 Clean Interactive Theme Labels Orbiting the Earth */}
      {ORBIT_LABELS.map(def => {
        const pos = orbitLayout[def.id];
        if (!pos) return null;
        const Icon = def.icon;
        const isActive = activeLabelId === def.id;
        return (
          <button
            key={def.id}
            type="button"
            onClick={() => handleOrbitClick(def)}
            title={isActive ? `Open ${def.label}` : `Spin Earth & explore ${def.label}`}
            style={{
              left: `${pos.px}px`,
              top: `${pos.py}px`,
              transform: 'translate(-50%, -50%)',
              borderColor: isActive ? `${def.color}aa` : 'rgba(255, 255, 255, 0.22)',
              boxShadow: isActive
                ? `0 0 22px ${def.color}55, 0 8px 24px rgba(0, 0, 0, 0.36)`
                : '0 6px 20px rgba(0, 0, 0, 0.26)',
            }}
            className="absolute z-20 flex items-center gap-1.5 px-3 py-1.5 rounded-full border bg-slate-900/55 dark:bg-[#071328]/65 hover:bg-slate-900/75 text-white text-[11px] sm:text-xs font-semibold backdrop-blur-xl transition-all duration-200 hover:scale-105 cursor-pointer pointer-events-auto whitespace-nowrap"
          >
            <Icon className="w-3.5 h-3.5 shrink-0" style={{ color: def.color }} />
            <span className="leading-none tracking-tight text-white/95">{def.label}</span>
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
