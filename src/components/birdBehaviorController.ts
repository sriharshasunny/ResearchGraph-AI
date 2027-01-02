import * as THREE from 'three';

/**
 * Continuous sky-flight & mountain-dive bird behavioral states.
 * The bird never lands or walks on the search bar; it soars continuously,
 * occasionally delivering a paper to the globe, dives deep into the distant
 * misty mountains to hide, and re-emerges from another alpine peak gap.
 */
export type BirdState =
  | 'flying'
  | 'diving_to_mountains'
  | 'hidden_in_mountains'
  | 'emerging_from_mountains';

export type PaperEvent =
  | { type: 'none' }
  | { type: 'reveal_pickup'; position: THREE.Vector3 }
  | { type: 'grab_paper' }
  | { type: 'release_to_globe' };

/**
 * Centralized timing and kinematics for relaxed, natural continuous flight
 * with deep misty mountain dives and re-emergence.
 */
export const BIRD_CONFIG = {
  // Compact balanced foreground scale (distance-compensated in renderer so it never balloons when close)
  scale: 0.138,
  /** Maximum frame delta (seconds) so tab switches never cause teleporting. */
  maxDt: 0.045,

  /** Single uniform cruising speed (world units/sec) used across ALL flight phases. */
  cruiseSpeed: 0.72,

  // Continuous flight & mountain cycle durations (seconds)
  flyingDuration: [10.0, 14.0] as const,
  /** Free roaming duration across the sky AFTER throwing a collected paper into the globe. */
  postThrowFreeRoamDuration: [5.0, 7.0] as const,
  hiddenDuration: [3.2, 4.8] as const,

  // Unhurried paper collection trigger & brief snatch window (seconds)
  pickupSnagDuration: 0.42,
  firstErrandDelay: [2.0, 3.6] as const,

  // Deep mountain depth & subtle aerial perspective scaling
  foregroundZ: 1.52,
  mountainDeepZ: -3.45,
  mountainScaleFactor: 0.58,

  // Steady natural wingbeat kinematics
  cruiseFlapRate: 7.6,
  wingBobAmplitude: 0.008,

  // High chance to collect a paper during each open-sky flight cycle
  paperErrandChance: 0.85,

  // Natural blinking interval (seconds)
  blinkInterval: [2.4, 5.2] as const,
  blinkSpeed: 7.8,
} as const;

export interface BirdAnchors {
  /** Vertical baseline of the open sky band above the search bar. */
  skyBaselineY: number;
  /** Center of the 3D Earth globe in world space. */
  globePos: THREE.Vector3;
  /** Globe radius in world units. */
  globeRadius: number;
  /** Visible sky bounds in world units (at z = 0). */
  viewW: number;
  viewH: number;
  /** World-space X right edge of the left-side hero content column (foregroundZ plane). */
  contentRightX?: number;
  /** Default glowing paper pickup spot in open misty mountain sky. */
  paperPickup: THREE.Vector3;
  /** Throw vantage point cleanly facing the globe. */
  throwLaunch: THREE.Vector3;
}

export interface BirdPoseOutput {
  state: BirdState;
  position: THREE.Vector3;
  yaw: number;
  pitch: number;
  bank: number;
  headYaw: number;
  headPitch: number;
  headRoll: number;
  tailSpread: number;
  tailPitch: number;
  /** 0 = fully spread flying wings (stays near 0 during continuous flight). */
  wingFold: number;
  leftShoulderZ: number;
  rightShoulderZ: number;
  handZ: number;
  handY: number;
  primarySpread: number;
  /** 0 = legs tucked cleanly in flight. */
  legExtend: number;
  leftLegRotX: number;
  rightLegRotX: number;
  leftLegScaleY: number;
  rightLegScaleY: number;
  /** Blink factor (0 = open eye, 1 = closed eyelid). */
  blink: number;
  /** Aerodynamic wind trail opacity target (0 when hidden or deep in mist). */
  trailOpacityTarget: number;
  /** Overall opacity (0 when hidden deep in the mountains, 1 in foreground sky). */
  visibility: number;
  /** Aerial perspective mist blend (0 = crisp foreground colors, 1 = blended into alpine mist). */
  mistBlend: number;
  /** Depth perspective reinforcement factor (1 in foreground, smaller deep in mountains). */
  scaleFactor: number;
  /** Whether trail history should be reset (true while hidden so emerging never stretches a line). */
  resetTrail: boolean;
  /** Optional paper errand event triggered on this frame. */
  paperEvent: PaperEvent;
  /** Whether the bird is currently carrying a paper. */
  carryingPaper: boolean;
}

const randRange = (min: number, max: number) => min + Math.random() * (max - min);
const smoothStep = (t: number) => {
  const c = Math.max(0, Math.min(1, t));
  return c * c * (3 - 2 * c);
};

interface ArcLengthCurve {
  points: THREE.Vector3[];
  cumLen: number[];
  totalLen: number;
}

const evalCubic = (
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

/** Pre-sample a cubic Bezier by cumulative arc length so travel speed stays strictly uniform. */
const buildArcLengthCurve = (
  p0: THREE.Vector3,
  p1: THREE.Vector3,
  p2: THREE.Vector3,
  p3: THREE.Vector3,
  samples = 36
): ArcLengthCurve => {
  const points: THREE.Vector3[] = [];
  const cumLen: number[] = [0];
  let totalLen = 0;
  for (let i = 0; i <= samples; i++) {
    const pt = new THREE.Vector3();
    evalCubic(p0, p1, p2, p3, i / samples, pt);
    if (i > 0) {
      totalLen += pt.distanceTo(points[i - 1]);
      cumLen.push(totalLen);
    }
    points.push(pt);
  }
  return { points, cumLen, totalLen: Math.max(totalLen, 0.001) };
};

const evalArcLengthCurve = (curve: ArcLengthCurve, u: number, out: THREE.Vector3) => {
  const clamped = Math.max(0, Math.min(1, u));
  const target = clamped * curve.totalLen;
  const { points, cumLen } = curve;
  let lo = 0;
  let hi = cumLen.length - 1;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (cumLen[mid] <= target) lo = mid;
    else hi = mid;
  }
  const segLen = cumLen[hi] - cumLen[lo];
  const alpha = segLen > 1e-6 ? (target - cumLen[lo]) / segLen : 0;
  return out.lerpVectors(points[lo], points[hi], alpha);
};

export class BirdBehaviorController {
  private state: BirdState = 'emerging_from_mountains';
  private stateTime = 0;
  private stateDuration = 3.4;
  private reducedMotion = false;

  // Spatial position & orientation
  private pos = new THREE.Vector3();
  private prevPos = new THREE.Vector3();
  private vel = new THREE.Vector3();
  private yaw = 0.62;
  private pitch = 0;
  private bank = 0;
  private yawRate = 0;

  // Secondary articulated state
  private headYaw = 0;
  private headPitch = 0;
  private headRoll = 0;
  private targetHeadYaw = 0;
  private targetHeadPitch = 0;
  private targetHeadRoll = 0;
  private headLookTimer = randRange(1.2, 2.6);
  private tailSpread = 0.14;
  private tailPitch = 0;
  private flapPhase = 0;
  private blinkTimer = randRange(BIRD_CONFIG.blinkInterval[0], BIRD_CONFIG.blinkInterval[1]);
  private blinkProg = 0;

  // Curve control points & arc-length lookup for strictly uniform-speed paths
  private c0 = new THREE.Vector3();
  private c1 = new THREE.Vector3();
  private c2 = new THREE.Vector3();
  private c3 = new THREE.Vector3();
  private activeCurve: ArcLengthCurve | null = null;

  // Flight sub-behavior (uniform-speed free roaming, smooth wing rhythm, random-spot paper errands)
  private flyBurstTimer = randRange(1.8, 3.0);
  private isFlappingBurst = true;
  private flapAmpBlend = 0.54;
  private wantsPaperErrand = false;
  private errandTriggerTime = 2.6;
  private postThrowRemaining = 0;
  private roamWaypoint = new THREE.Vector3(-0.2, 0.42, 1.50);
  private roamWaypointTimer = 0;
  private flyDir = new THREE.Vector3(1, 0, 0).normalize();
  private lastRoamZone = -1;
  private lastMountainGap = -1;
  private pickupSpotIndex = -1;
  private pickupDuration = 2.2;
  private carryDuration = 2.3;
  private paperSubPhase: 'none' | 'waiting' | 'approaching_pickup' | 'snagging' | 'carrying_to_throw' | 'done' = 'none';
  private paperSubTime = 0;
  private activePickupPos = new THREE.Vector3();
  private activeThrowPos = new THREE.Vector3();
  private carryingPaper = false;

  // Visibility & mountain-mist blending
  private visibility = 0;
  private mistBlend = 1;
  private scaleFactor: number = BIRD_CONFIG.mountainScaleFactor;
  private holdHidden = false;

  private readonly outPos = new THREE.Vector3();
  private readonly tmpVec = new THREE.Vector3();

  constructor(anchors: BirdAnchors, reducedMotion: boolean, startHidden = false) {
    this.reducedMotion = reducedMotion;

    if (reducedMotion) {
      // Gentle visible glide in the clear mountain sky when reduced motion is requested
      this.state = 'flying';
      this.pos.set(
        THREE.MathUtils.clamp(-anchors.viewW * 0.08, -anchors.viewW * 0.25, anchors.globePos.x - anchors.globeRadius * 1.45),
        Math.min(anchors.viewH * 0.30, anchors.skyBaselineY + 0.46),
        BIRD_CONFIG.foregroundZ
      );
      this.yaw = 0.85;
      this.visibility = 1;
      this.mistBlend = 0;
      this.scaleFactor = 1;
      this.stateDuration = 9999;
    } else if (startHidden) {
      this.holdHidden = true;
      this.enterState('hidden_in_mountains', anchors);
    } else {
      // Start smoothly emerging from behind the misty alpine peaks into open flight!
      this.enterState('emerging_from_mountains', anchors);
    }
  }

  public isHidden(): boolean {
    return this.state === 'hidden_in_mountains';
  }

  public setHoldHidden(hold: boolean): void {
    this.holdHidden = hold;
  }

  public triggerEmerge(anchors: BirdAnchors): void {
    this.enterState('emerging_from_mountains', anchors);
  }

  /**
   * Compute actual visible half-extents at the foreground bird flight plane (z = foregroundZ),
   * accounting for camera at z = 5.2, plus a generous horizontal buffer away from Earth.
   */
  private getHeroFlightBounds(anchors: BirdAnchors) {
    const camZ = 5.2;
    const depthRatio = (camZ - BIRD_CONFIG.foregroundZ) / camZ;
    const fgHalfW = anchors.viewW * depthRatio;
    const fgHalfH = anchors.viewH * depthRatio;
    const gX = anchors.globePos.x || 0.95;
    const globeLeftFg = (gX - anchors.globeRadius) * depthRatio;
    // Stay strictly in the open right-center mountain sky corridor:
    // clear of the left content column (headline/search/chips) and clear of the Earth globe.
    const rawMinLeft = (anchors.contentRightX ?? -fgHalfW * 0.10) + 0.16;
    const rawMaxRight = globeLeftFg - 0.18;
    const hasDesktopCorridor = rawMaxRight - rawMinLeft >= 0.42;
    const minLeftX = hasDesktopCorridor ? rawMinLeft : -fgHalfW * 0.60;
    const maxRightX = hasDesktopCorridor ? rawMaxRight : fgHalfW * 0.60;
    const minY = -fgHalfH * 0.34;
    const maxY = fgHalfH * 0.84;
    return { fgHalfW, fgHalfH, minLeftX, maxRightX, minY, maxY, depthRatio };
  }

  /**
   * Pick a varied misty mountain valley/peak gap across the panoramic skyline
   * well left of the Earth globe so diving deep and re-emerging spans the hero.
   */
  private pickMountainGap(anchors: BirdAnchors): THREE.Vector3 {
    const { minLeftX, maxRightX, fgHalfH } = this.getHeroFlightBounds(anchors);
    const deepScale = (5.2 - BIRD_CONFIG.mountainDeepZ) / (5.2 - BIRD_CONFIG.foregroundZ);

    const gaps: Array<[number, number]> = [
      // Far left hazy summit valley
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.12), fgHalfH * 0.22],
      // Left-mid foggy pine ridge pocket
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.34), fgHalfH * 0.02],
      // Deep misty valley just left of the tall central snowy spire
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.58), fgHalfH * 0.16],
      // High alpine saddle near the central peak shoulder
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.78), fgHalfH * 0.42],
      // Upper misty ridge gap well clear of Earth
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.92), fgHalfH * 0.28],
    ];

    let idx = Math.floor(Math.random() * gaps.length);
    if (idx === this.lastMountainGap) {
      idx = (idx + 1 + Math.floor(Math.random() * (gaps.length - 1))) % gaps.length;
    }
    this.lastMountainGap = idx;
    const [gx, gy] = gaps[idx];
    return new THREE.Vector3(
      gx * deepScale + randRange(-0.18, 0.18),
      gy * deepScale + randRange(-0.08, 0.08),
      BIRD_CONFIG.mountainDeepZ
    );
  }

  /**
   * Pick a varied research-paper pickup spot across the wide hero sky (away from Earth).
   */
  private pickRandomPaperSpot(anchors: BirdAnchors): THREE.Vector3 {
    const { minLeftX, maxRightX, minY, maxY } = this.getHeroFlightBounds(anchors);

    const candidates: THREE.Vector3[] = [
      new THREE.Vector3(THREE.MathUtils.lerp(minLeftX, maxRightX, 0.12), THREE.MathUtils.lerp(minY, maxY, 0.78), 1.54),
      new THREE.Vector3(THREE.MathUtils.lerp(minLeftX, maxRightX, 0.20), THREE.MathUtils.lerp(minY, maxY, 0.20), 1.54),
      new THREE.Vector3(THREE.MathUtils.lerp(minLeftX, maxRightX, 0.48), THREE.MathUtils.lerp(minY, maxY, 0.80), 1.50),
      new THREE.Vector3(THREE.MathUtils.lerp(minLeftX, maxRightX, 0.62), THREE.MathUtils.lerp(minY, maxY, 0.30), 1.52),
      new THREE.Vector3(THREE.MathUtils.lerp(minLeftX, maxRightX, 0.88), THREE.MathUtils.lerp(minY, maxY, 0.62), 1.50),
    ];

    let idx = Math.floor(Math.random() * candidates.length);
    if (idx === this.pickupSpotIndex) {
      idx = (idx + 1 + Math.floor(Math.random() * (candidates.length - 1))) % candidates.length;
    }
    this.pickupSpotIndex = idx;
    const chosen = candidates[idx].clone();
    chosen.x = THREE.MathUtils.clamp(chosen.x + randRange(-0.10, 0.10), minLeftX, maxRightX);
    chosen.y = THREE.MathUtils.clamp(chosen.y + randRange(-0.06, 0.06), minY, maxY);
    return chosen;
  }

  /**
   * Pick varied waypoints spanning the ENTIRE hero section — far left, center,
   * upper sky, lower misty valley — while keeping a clean distance from the Earth.
   */
  private pickFreeRoamWaypoint(anchors: BirdAnchors): THREE.Vector3 {
    const { minLeftX, maxRightX, minY, maxY } = this.getHeroFlightBounds(anchors);

    const zones: Array<[number, number, number]> = [
      // Far left high sky (over badge/headline)
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.06), THREE.MathUtils.lerp(minY, maxY, 0.86), 1.54],
      // Far left mid sky (wide left sweep)
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.10), THREE.MathUtils.lerp(minY, maxY, 0.42), 1.58],
      // Lower-left misty valley above books/chips
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.24), THREE.MathUtils.lerp(minY, maxY, 0.12), 1.56],
      // Upper center-left clouds
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.42), THREE.MathUtils.lerp(minY, maxY, 0.90), 1.46],
      // Mid center mountain ridge
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.56), THREE.MathUtils.lerp(minY, maxY, 0.54), 1.52],
      // Lower center misty valley
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.70), THREE.MathUtils.lerp(minY, maxY, 0.18), 1.56],
      // Upper center-right open sky (kept well left of Earth)
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.94), THREE.MathUtils.lerp(minY, maxY, 0.74), 1.48],
      // Mid right open sky (kept well left of Earth)
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.88), THREE.MathUtils.lerp(minY, maxY, 0.42), 1.52],
    ];

    let idx = Math.floor(Math.random() * zones.length);
    if (idx === this.lastRoamZone) {
      idx = (idx + 1 + Math.floor(Math.random() * (zones.length - 1))) % zones.length;
    }
    this.lastRoamZone = idx;
    const [zx, zy, zz] = zones[idx];
    return new THREE.Vector3(
      THREE.MathUtils.clamp(zx + randRange(-0.14, 0.14), minLeftX, maxRightX),
      THREE.MathUtils.clamp(zy + randRange(-0.08, 0.08), minY, maxY),
      THREE.MathUtils.clamp(zz + randRange(-0.06, 0.06), 1.24, 1.74)
    );
  }

  private enterState(next: BirdState, anchors: BirdAnchors) {
    this.state = next;
    this.stateTime = 0;

    if (next === 'flying') {
      this.stateDuration = randRange(BIRD_CONFIG.flyingDuration[0], BIRD_CONFIG.flyingDuration[1]);
      this.postThrowRemaining = 0;
      this.wantsPaperErrand = Math.random() < BIRD_CONFIG.paperErrandChance;
      this.errandTriggerTime = randRange(BIRD_CONFIG.firstErrandDelay[0], BIRD_CONFIG.firstErrandDelay[1]);
      this.paperSubPhase = this.wantsPaperErrand ? 'waiting' : 'none';
      this.paperSubTime = 0;
      this.activeCurve = null;
      this.roamWaypoint.copy(this.pickFreeRoamWaypoint(anchors));
      this.roamWaypointTimer = randRange(2.4, 4.0);
      this.flyBurstTimer = randRange(1.8, 3.0);
      this.isFlappingBurst = true;
      // Preserve current travel direction smoothly so entering free roam never jerks
      this.tmpVec.subVectors(this.pos, this.prevPos);
      if (this.tmpVec.lengthSq() > 1e-8) {
        this.flyDir.copy(this.tmpVec).normalize();
      } else {
        this.flyDir.set(Math.sin(this.yaw), -Math.sin(this.pitch) * 0.3, Math.cos(this.yaw)).normalize();
      }
      this.visibility = 1;
      this.mistBlend = 0;
      this.scaleFactor = 1;
    } else if (next === 'diving_to_mountains') {
      this.paperSubPhase = 'none';
      this.carryingPaper = false;
      const targetGap = this.pickMountainGap(anchors);
      this.c0.copy(this.pos);
      this.c3.copy(targetGap);
      // Graceful banked sweep plunging deep into the misty mountain valley at constant speed
      this.c1.set(
        THREE.MathUtils.lerp(this.c0.x, targetGap.x * 0.52, 0.42),
        Math.min(anchors.viewH * 0.44, Math.max(this.c0.y + 0.16, anchors.skyBaselineY + 0.46)),
        0.55
      );
      this.c2.set(
        THREE.MathUtils.lerp(this.c0.x, targetGap.x, 0.78),
        Math.max(targetGap.y + 0.25, anchors.skyBaselineY + 0.12),
        -1.95
      );
      this.activeCurve = buildArcLengthCurve(this.c0, this.c1, this.c2, this.c3);
      this.stateDuration = Math.max(1.2, this.activeCurve.totalLen / BIRD_CONFIG.cruiseSpeed);
    } else if (next === 'hidden_in_mountains') {
      this.stateDuration = randRange(BIRD_CONFIG.hiddenDuration[0], BIRD_CONFIG.hiddenDuration[1]);
      this.activeCurve = null;
      this.visibility = 0;
      this.mistBlend = 1;
      this.scaleFactor = BIRD_CONFIG.mountainScaleFactor;
      this.carryingPaper = false;
      this.paperSubPhase = 'none';
    } else if (next === 'emerging_from_mountains') {
      const startGap = this.pickMountainGap(anchors);
      const exitTarget = this.pickFreeRoamWaypoint(anchors);
      exitTarget.z = BIRD_CONFIG.foregroundZ;
      this.c0.copy(startGap);
      this.c3.copy(exitTarget);
      this.c1.set(
        THREE.MathUtils.lerp(startGap.x, exitTarget.x, 0.28),
        startGap.y + 0.28,
        -1.85
      );
      this.c2.set(
        THREE.MathUtils.lerp(startGap.x, exitTarget.x, 0.68),
        Math.max(exitTarget.y + 0.12, anchors.skyBaselineY + 0.36),
        0.60
      );
      this.activeCurve = buildArcLengthCurve(this.c0, this.c1, this.c2, this.c3);
      this.stateDuration = Math.max(1.2, this.activeCurve.totalLen / BIRD_CONFIG.cruiseSpeed);
      this.pos.copy(startGap);
      this.prevPos.copy(startGap);
      this.visibility = 0;
      this.mistBlend = 1;
      this.scaleFactor = BIRD_CONFIG.mountainScaleFactor;
      // Orient forward along the emerging curve immediately so there's zero first-frame spin
      this.tmpVec.subVectors(this.c1, this.c0);
      this.yaw = Math.atan2(this.tmpVec.x, this.tmpVec.z);
    }
  }

  public update(rawDt: number, elapsed: number, anchors: BirdAnchors): BirdPoseOutput {
    const dt = Math.min(BIRD_CONFIG.maxDt, Math.max(0.001, rawDt));
    this.prevPos.copy(this.pos);

    if (!this.reducedMotion) {
      this.stateTime += dt;
    }

    let wantTailSpread = 0.14;
    let wantTailPitch = 0;
    const flapRate: number = BIRD_CONFIG.cruiseFlapRate;
    let wantFlapAmp = 0.54;
    let isGliding = false;
    let trailOpacityTarget = 1;
    let resetTrail = false;
    let bodyPitchOverride: number | null = null;
    let bodyYawOverride: number | null = null;
    let paperEvent: PaperEvent = { type: 'none' };

    // Occasional subtle in-flight head glances toward horizon or globe
    this.headLookTimer -= dt;
    if (this.headLookTimer <= 0) {
      this.headLookTimer = randRange(1.2, 2.8);
      this.targetHeadYaw = randRange(-0.18, 0.22);
      this.targetHeadPitch = randRange(-0.08, 0.06);
      this.targetHeadRoll = randRange(-0.08, 0.08);
    }

    // ──────────────────────────────────────────────────────────────
    // STATE MACHINE (Uniform-speed Continuous Flight ↔ Mountain Hide ↔ Re-emerge)
    // ──────────────────────────────────────────────────────────────
    if (this.state === 'flying') {
      this.visibility = 1;
      this.mistBlend = 0;
      this.scaleFactor = 1;

      if (this.reducedMotion) {
        // Soft calm hover-glide in open sky for reduced motion preference
        isGliding = true;
        wantFlapAmp = 0.08;
        this.pos.y = Math.min(anchors.viewH * 0.30, anchors.skyBaselineY + 0.46) + Math.sin(elapsed * 0.65) * 0.02;
        bodyYawOverride = 0.88;
        bodyPitchOverride = -0.04;
        trailOpacityTarget = 0.25;
      } else {
        // Smooth gentle flapping/gliding wing rhythm without changing forward airspeed!
        this.flyBurstTimer -= dt;
        if (this.flyBurstTimer <= 0) {
          this.isFlappingBurst = !this.isFlappingBurst;
          this.flyBurstTimer = this.isFlappingBurst ? randRange(2.0, 3.2) : randRange(1.4, 2.4);
        }
        wantFlapAmp = this.isFlappingBurst ? 0.56 : 0.14;
        wantTailSpread = this.isFlappingBurst ? 0.12 : 0.26;

        // Trigger a random-spot paper errand partway through the open-sky flight
        if (this.paperSubPhase === 'waiting' && this.stateTime >= this.errandTriggerTime) {
          this.activePickupPos.copy(this.pickRandomPaperSpot(anchors));
          this.paperSubPhase = 'approaching_pickup';
          this.paperSubTime = 0;
          this.c0.copy(this.pos);
          this.c3.copy(this.activePickupPos);
          this.c1.set(
            THREE.MathUtils.lerp(this.c0.x, this.activePickupPos.x, 0.35),
            Math.max(this.c0.y, this.activePickupPos.y) + 0.16,
            1.52
          );
          this.c2.set(
            THREE.MathUtils.lerp(this.c0.x, this.activePickupPos.x, 0.72),
            this.activePickupPos.y + 0.12,
            1.52
          );
          this.activeCurve = buildArcLengthCurve(this.c0, this.c1, this.c2, this.c3);
          this.pickupDuration = Math.max(0.8, this.activeCurve.totalLen / BIRD_CONFIG.cruiseSpeed);
          paperEvent = { type: 'reveal_pickup', position: this.activePickupPos.clone() };
        }

        if (this.paperSubPhase === 'approaching_pickup' && this.activeCurve) {
          this.paperSubTime += dt;
          const pU = Math.min(1, this.paperSubTime / this.pickupDuration);
          evalArcLengthCurve(this.activeCurve, pU, this.pos);
          wantFlapAmp = 0.54;
          if (pU >= 1) {
            this.tmpVec.subVectors(this.pos, this.prevPos);
            if (this.tmpVec.lengthSq() > 1e-8) this.flyDir.copy(this.tmpVec).normalize();
            this.paperSubPhase = 'snagging';
            this.paperSubTime = 0;
            this.activeCurve = null;
            this.carryingPaper = true;
            paperEvent = { type: 'grab_paper' };
          }
        } else if (this.paperSubPhase === 'snagging') {
          // Keep flying smoothly through the pickup at the exact same cruise speed (zero abrupt stop!)
          this.paperSubTime += dt;
          const sU = Math.min(1, this.paperSubTime / BIRD_CONFIG.pickupSnagDuration);
          this.pos.addScaledVector(this.flyDir, BIRD_CONFIG.cruiseSpeed * dt);
          wantFlapAmp = 0.56;
          if (sU >= 1) {
            this.paperSubPhase = 'carrying_to_throw';
            this.paperSubTime = 0;
            const gX = anchors.globePos.x || 0.85;
            this.activeThrowPos.set(
              THREE.MathUtils.clamp(gX - anchors.globeRadius * randRange(1.55, 2.05), -anchors.viewW * 0.20, gX - anchors.globeRadius * 1.32),
              THREE.MathUtils.clamp(anchors.skyBaselineY + randRange(0.38, 0.64), 0.20, anchors.viewH * 0.36),
              1.52
            );
            this.c0.copy(this.pos);
            this.c3.copy(this.activeThrowPos);
            this.c1.set(
              THREE.MathUtils.lerp(this.c0.x, this.activeThrowPos.x, 0.36),
              Math.max(this.c0.y, this.activeThrowPos.y) + 0.16,
              1.54
            );
            this.c2.set(
              THREE.MathUtils.lerp(this.c0.x, this.activeThrowPos.x, 0.72),
              this.activeThrowPos.y + 0.12,
              1.52
            );
            this.activeCurve = buildArcLengthCurve(this.c0, this.c1, this.c2, this.c3);
            this.carryDuration = Math.max(0.8, this.activeCurve.totalLen / BIRD_CONFIG.cruiseSpeed);
          }
        } else if (this.paperSubPhase === 'carrying_to_throw' && this.activeCurve) {
          this.paperSubTime += dt;
          const cU = Math.min(1, this.paperSubTime / this.carryDuration);
          evalArcLengthCurve(this.activeCurve, cU, this.pos);
          wantFlapAmp = 0.56;
          if (cU >= 1) {
            this.tmpVec.subVectors(this.pos, this.prevPos);
            if (this.tmpVec.lengthSq() > 1e-8) this.flyDir.copy(this.tmpVec).normalize();
            this.activeCurve = null;
            this.paperSubPhase = 'done';
            this.carryingPaper = false;
            paperEvent = { type: 'release_to_globe' };
            this.postThrowRemaining = randRange(
              BIRD_CONFIG.postThrowFreeRoamDuration[0],
              BIRD_CONFIG.postThrowFreeRoamDuration[1]
            );
            this.stateDuration = this.stateTime + this.postThrowRemaining;
            this.roamWaypoint.copy(this.pickFreeRoamWaypoint(anchors));
            this.roamWaypointTimer = randRange(2.4, 3.8);
          }
        } else {
          // Strictly constant-speed free-roaming flight: steer direction only, keep speed exact!
          if (this.paperSubPhase === 'done') {
            this.postThrowRemaining = Math.max(0, this.postThrowRemaining - dt);
          }

          this.roamWaypointTimer -= dt;
          const distToWp = this.pos.distanceTo(this.roamWaypoint);
          if (distToWp < 0.34 || this.roamWaypointTimer <= 0) {
            this.roamWaypoint.copy(this.pickFreeRoamWaypoint(anchors));
            this.roamWaypointTimer = randRange(2.6, 4.4);
          }

          const bounds = this.getHeroFlightBounds(anchors);
          this.tmpVec.subVectors(this.roamWaypoint, this.pos);
          if (this.tmpVec.lengthSq() > 1e-6) {
            this.tmpVec.normalize();
            this.flyDir.lerp(this.tmpVec, Math.min(1, dt * 1.65)).normalize();
          }
          this.pos.addScaledVector(this.flyDir, BIRD_CONFIG.cruiseSpeed * dt);

          this.pos.x = THREE.MathUtils.clamp(this.pos.x, bounds.minLeftX, bounds.maxRightX);
          this.pos.y = THREE.MathUtils.clamp(this.pos.y, bounds.minY, bounds.maxY);
          this.pos.z = THREE.MathUtils.clamp(this.pos.z, 1.24, 1.74);

          const readyToDive =
            this.paperSubPhase === 'done'
              ? this.postThrowRemaining <= 0
              : this.stateTime >= this.stateDuration;
          if (readyToDive) {
            this.enterState('diving_to_mountains', anchors);
          }
        }
      }
    } else if (this.state === 'diving_to_mountains' && this.activeCurve) {
      // Uniform-speed glide away deep into the distant misty mountain peaks
      const u = Math.min(1, this.stateTime / this.stateDuration);
      evalArcLengthCurve(this.activeCurve, u, this.pos);

      wantFlapAmp = THREE.MathUtils.lerp(0.54, 0.28, smoothStep(u));
      wantTailSpread = THREE.MathUtils.lerp(0.12, 0.24, smoothStep(u));

      // Gradually blend into cool mountain haze and fade cleanly out behind the ridges
      this.mistBlend = smoothStep((u - 0.12) / 0.66);
      this.visibility = 1 - smoothStep((u - 0.52) / 0.46);
      this.scaleFactor = THREE.MathUtils.lerp(1.0, BIRD_CONFIG.mountainScaleFactor, smoothStep(u));
      trailOpacityTarget = this.visibility * 0.85;

      if (u >= 1) {
        this.enterState('hidden_in_mountains', anchors);
      }
    } else if (this.state === 'hidden_in_mountains') {
      // Quiet pause hidden deep behind the misty mountains before emerging again
      this.visibility = 0;
      this.mistBlend = 1;
      this.scaleFactor = BIRD_CONFIG.mountainScaleFactor;
      trailOpacityTarget = 0;
      resetTrail = true;

      if (!this.holdHidden && this.stateTime >= this.stateDuration) {
        this.enterState('emerging_from_mountains', anchors);
      }
    } else if (this.state === 'emerging_from_mountains' && this.activeCurve) {
      // Uniform-speed climb back out of a different misty mountain valley gap
      const u = Math.min(1, this.stateTime / this.stateDuration);
      evalArcLengthCurve(this.activeCurve, u, this.pos);

      wantFlapAmp = 0.56;
      wantTailSpread = 0.14;

      this.visibility = smoothStep(u / 0.46);
      this.mistBlend = 1 - smoothStep((u - 0.18) / 0.68);
      this.scaleFactor = THREE.MathUtils.lerp(BIRD_CONFIG.mountainScaleFactor, 1.0, smoothStep(u));
      trailOpacityTarget = smoothStep((u - 0.25) / 0.45);
      if (u < 0.06) resetTrail = true;

      if (u >= 1) {
        this.enterState('flying', anchors);
      }
    }

    // Smoothly blend wingbeat amplitude so flap <-> glide transitions look completely fluid
    this.flapAmpBlend = THREE.MathUtils.lerp(this.flapAmpBlend, wantFlapAmp, Math.min(1, dt * 3.8));
    const flapAmp = this.flapAmpBlend;

    // ──────────────────────────────────────────────────────────────
    // STEADY, NATURAL ASYMMETRIC WINGBEAT
    // ──────────────────────────────────────────────────────────────
    this.flapPhase += dt * flapRate;
    const rawS = Math.sin(this.flapPhase);
    const asym = rawS < 0 ? -Math.pow(-rawS, 0.78) : Math.pow(rawS, 1.18);

    if (this.visibility > 0.02 && !isGliding) {
      this.pos.y += -asym * BIRD_CONFIG.wingBobAmplitude * this.scaleFactor;
    }

    const flyShZ = isGliding
      ? 0.13 + 0.02 * Math.sin(elapsed * 1.7)
      : 0.08 + flapAmp * asym;
    const upstrokeFlex = isGliding ? 0 : Math.max(0, Math.cos(this.flapPhase)) * 0.22;
    const flyHandZ = isGliding
      ? -0.05
      : 0.40 * Math.sin(this.flapPhase - 1.05);
    const flyHandY = isGliding ? 0.04 : upstrokeFlex;
    const flyPrimSpread = isGliding ? 0.72 : (rawS < 0 ? 1.0 : 0.62);

    // Smooth secondary articulation blending
    this.tailSpread = THREE.MathUtils.lerp(this.tailSpread, wantTailSpread, Math.min(1, dt * 6.5));
    this.tailPitch = THREE.MathUtils.lerp(this.tailPitch, wantTailPitch, Math.min(1, dt * 6.5));
    this.headYaw = THREE.MathUtils.lerp(this.headYaw, this.targetHeadYaw, Math.min(1, dt * 6.5));
    this.headPitch = THREE.MathUtils.lerp(this.headPitch, this.targetHeadPitch, Math.min(1, dt * 6.5));
    this.headRoll = THREE.MathUtils.lerp(this.headRoll, this.targetHeadRoll, Math.min(1, dt * 6.5));

    // Smooth velocity-derived banking & orientation in 3D space
    this.vel.subVectors(this.pos, this.prevPos);
    const moveLen = this.vel.length();
    if (bodyYawOverride === null && moveLen > 0.0004 && this.state !== 'hidden_in_mountains') {
      const desiredYaw = Math.atan2(this.vel.x, this.vel.z);
      const dy = Math.atan2(Math.sin(desiredYaw - this.yaw), Math.cos(desiredYaw - this.yaw));
      this.yawRate = THREE.MathUtils.lerp(this.yawRate, THREE.MathUtils.clamp(dy * 4.2, -2.8, 2.8), Math.min(1, dt * 4.6));
      this.yaw += dy * Math.min(1, dt * 5.2);
      const desiredPitch = THREE.MathUtils.clamp(-Math.asin(THREE.MathUtils.clamp(this.vel.y / moveLen, -0.52, 0.52)), -0.40, 0.40);
      this.pitch = THREE.MathUtils.lerp(this.pitch, desiredPitch, Math.min(1, dt * 4.8));
      this.bank = THREE.MathUtils.lerp(this.bank, THREE.MathUtils.clamp(-this.yawRate * 0.28, -0.46, 0.46), Math.min(1, dt * 4.4));
    } else {
      if (bodyYawOverride !== null) {
        const dy = Math.atan2(Math.sin(bodyYawOverride - this.yaw), Math.cos(bodyYawOverride - this.yaw));
        this.yaw += dy * Math.min(1, dt * 5.8);
      }
      if (bodyPitchOverride !== null) {
        this.pitch = THREE.MathUtils.lerp(this.pitch, bodyPitchOverride, Math.min(1, dt * 5.8));
      }
      this.bank = THREE.MathUtils.lerp(this.bank, 0, Math.min(1, dt * 4.5));
    }

    // Natural blinking
    this.blinkTimer -= dt;
    if (this.blinkTimer <= 0 && this.blinkProg <= 0) {
      this.blinkProg = 0.001;
      this.blinkTimer = randRange(BIRD_CONFIG.blinkInterval[0], BIRD_CONFIG.blinkInterval[1]);
    }
    let blink = 0;
    if (this.blinkProg > 0) {
      this.blinkProg += dt * BIRD_CONFIG.blinkSpeed;
      if (this.blinkProg >= 1) this.blinkProg = 0;
      else blink = Math.sin(this.blinkProg * Math.PI);
    }

    this.outPos.copy(this.pos);
    return {
      state: this.state,
      position: this.outPos,
      yaw: this.yaw,
      pitch: this.pitch,
      bank: this.bank,
      headYaw: this.headYaw,
      headPitch: this.headPitch,
      headRoll: this.headRoll,
      tailSpread: this.tailSpread,
      tailPitch: this.tailPitch,
      wingFold: 0,
      leftShoulderZ: flyShZ,
      rightShoulderZ: flyShZ,
      handZ: flyHandZ,
      handY: flyHandY,
      primarySpread: flyPrimSpread,
      legExtend: 0,
      leftLegRotX: 1.25,
      rightLegRotX: 1.25,
      leftLegScaleY: 0.42,
      rightLegScaleY: 0.42,
      blink,
      trailOpacityTarget,
      visibility: this.visibility,
      mistBlend: this.mistBlend,
      scaleFactor: this.scaleFactor,
      resetTrail,
      paperEvent,
      carryingPaper: this.carryingPaper,
    };
  }
}
