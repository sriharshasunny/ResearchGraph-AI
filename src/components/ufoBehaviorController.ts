import * as THREE from 'three';
import type { BirdAnchors } from './birdBehaviorController';

export type UfoState = 'hidden' | 'entering' | 'cruising' | 'exiting';

export const UFO_CONFIG = {
  // Compact constant saucer scale (distance-compensated in renderer so it never balloons when close)
  scale: 0.068,
  maxDt: 0.045,
  /** Calm, steady cruising speed matching the bird's graceful pace. */
  cruiseSpeed: 0.68,
  cruiseDuration: [7.5, 10.5] as const,
  foregroundZ: 1.48,
  deepZ: -3.25,
  deepScaleFactor: 0.62,
} as const;

export interface UfoPoseOutput {
  state: UfoState;
  position: THREE.Vector3;
  yaw: number;
  pitch: number;
  bank: number;
  ringAngle: number;
  visibility: number;
  mistBlend: number;
  scaleFactor: number;
  glowStrength: number;
  trailOpacityTarget: number;
  resetTrail: boolean;
}

interface ArcLengthCurve {
  points: THREE.Vector3[];
  cumLen: number[];
  totalLen: number;
}

const randRange = (min: number, max: number) => min + Math.random() * (max - min);
const smoothStep = (t: number) => {
  const c = Math.max(0, Math.min(1, t));
  return c * c * (3 - 2 * c);
};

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

export class UfoBehaviorController {
  private state: UfoState = 'hidden';
  private stateTime = 0;
  private stateDuration = 3.0;

  private pos = new THREE.Vector3(0, 0.5, UFO_CONFIG.deepZ);
  private prevPos = new THREE.Vector3(0, 0.5, UFO_CONFIG.deepZ);
  private vel = new THREE.Vector3();
  private flyDir = new THREE.Vector3(1, 0, 0);
  private roamWaypoint = new THREE.Vector3();
  private roamWaypointTimer = 0;
  private lastZone = -1;
  private lastPortal = -1;

  private yaw = 0;
  private pitch = 0;
  private bank = 0;
  private ringAngle = 0;
  private visibility = 0;
  private mistBlend = 1;
  private scaleFactor: number = UFO_CONFIG.deepScaleFactor;

  private c0 = new THREE.Vector3();
  private c1 = new THREE.Vector3();
  private c2 = new THREE.Vector3();
  private c3 = new THREE.Vector3();
  private activeCurve: ArcLengthCurve | null = null;

  private readonly outPos = new THREE.Vector3();
  private readonly tmpVec = new THREE.Vector3();

  private getHeroBounds(anchors: BirdAnchors) {
    const camZ = 5.2;
    const depthRatio = (camZ - UFO_CONFIG.foregroundZ) / camZ;
    const fgHalfW = anchors.viewW * depthRatio;
    const fgHalfH = anchors.viewH * depthRatio;
    const gX = anchors.globePos.x || 0.95;
    const globeLeftFg = (gX - anchors.globeRadius) * depthRatio;
    // Stay strictly in the open right-center mountain sky corridor so left content stays unobstructed.
    const rawMinLeft = (anchors.contentRightX ?? -fgHalfW * 0.10) + 0.18;
    const rawMaxRight = globeLeftFg - 0.20;
    const hasDesktopCorridor = rawMaxRight - rawMinLeft >= 0.42;
    const minLeftX = hasDesktopCorridor ? rawMinLeft : -fgHalfW * 0.60;
    const maxRightX = hasDesktopCorridor ? rawMaxRight : fgHalfW * 0.60;
    const minY = -fgHalfH * 0.24;
    const maxY = fgHalfH * 0.84;
    return { fgHalfW, fgHalfH, minLeftX, maxRightX, minY, maxY };
  }

  private pickSkyPortal(anchors: BirdAnchors): THREE.Vector3 {
    const { minLeftX, maxRightX, fgHalfH } = this.getHeroBounds(anchors);
    const deepScale = (5.2 - UFO_CONFIG.deepZ) / (5.2 - UFO_CONFIG.foregroundZ);
    const portals: Array<[number, number]> = [
      // Upper-left starry horizon
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.10), fgHalfH * 0.72],
      // Center-high starry sky above snowy peak
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.50), fgHalfH * 0.82],
      // Upper-right nebula pocket left of Earth
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.88), fgHalfH * 0.76],
      // Mid-left misty ridge horizon
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.18), fgHalfH * 0.28],
    ];
    let idx = Math.floor(Math.random() * portals.length);
    if (idx === this.lastPortal) {
      idx = (idx + 1 + Math.floor(Math.random() * (portals.length - 1))) % portals.length;
    }
    this.lastPortal = idx;
    const [px, py] = portals[idx];
    return new THREE.Vector3(px * deepScale, py * deepScale, UFO_CONFIG.deepZ);
  }

  private pickCruiseWaypoint(anchors: BirdAnchors): THREE.Vector3 {
    const { minLeftX, maxRightX, minY, maxY } = this.getHeroBounds(anchors);
    const zones: Array<[number, number, number]> = [
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.08), THREE.MathUtils.lerp(minY, maxY, 0.80), 1.48],
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.18), THREE.MathUtils.lerp(minY, maxY, 0.34), 1.54],
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.44), THREE.MathUtils.lerp(minY, maxY, 0.84), 1.42],
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.58), THREE.MathUtils.lerp(minY, maxY, 0.48), 1.50],
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.86), THREE.MathUtils.lerp(minY, maxY, 0.70), 1.46],
      [THREE.MathUtils.lerp(minLeftX, maxRightX, 0.80), THREE.MathUtils.lerp(minY, maxY, 0.28), 1.50],
    ];
    let idx = Math.floor(Math.random() * zones.length);
    if (idx === this.lastZone) {
      idx = (idx + 1 + Math.floor(Math.random() * (zones.length - 1))) % zones.length;
    }
    this.lastZone = idx;
    const [zx, zy, zz] = zones[idx];
    return new THREE.Vector3(
      THREE.MathUtils.clamp(zx + randRange(-0.10, 0.10), minLeftX, maxRightX),
      THREE.MathUtils.clamp(zy + randRange(-0.06, 0.06), minY, maxY),
      zz
    );
  }

  public isHidden(): boolean {
    return this.state === 'hidden';
  }

  public triggerEnter(anchors: BirdAnchors): void {
    const startPortal = this.pickSkyPortal(anchors);
    const entryTarget = this.pickCruiseWaypoint(anchors);
    entryTarget.z = UFO_CONFIG.foregroundZ;
    this.c0.copy(startPortal);
    this.c3.copy(entryTarget);
    this.c1.set(
      THREE.MathUtils.lerp(startPortal.x, entryTarget.x, 0.30),
      startPortal.y + 0.18,
      -1.65
    );
    this.c2.set(
      THREE.MathUtils.lerp(startPortal.x, entryTarget.x, 0.72),
      entryTarget.y + 0.10,
      0.60
    );
    this.activeCurve = buildArcLengthCurve(this.c0, this.c1, this.c2, this.c3);
    this.state = 'entering';
    this.stateTime = 0;
    this.stateDuration = Math.max(1.8, this.activeCurve.totalLen / (UFO_CONFIG.cruiseSpeed * 1.15));
    this.pos.copy(startPortal);
    this.prevPos.copy(startPortal);
    this.visibility = 0;
    this.mistBlend = 1;
    this.scaleFactor = UFO_CONFIG.deepScaleFactor;
  }

  private enterExit(anchors: BirdAnchors): void {
    const exitPortal = this.pickSkyPortal(anchors);
    this.c0.copy(this.pos);
    this.c3.copy(exitPortal);
    this.c1.set(
      THREE.MathUtils.lerp(this.c0.x, exitPortal.x * 0.60, 0.40),
      Math.max(this.c0.y + 0.18, anchors.skyBaselineY + 0.48),
      0.55
    );
    this.c2.set(
      THREE.MathUtils.lerp(this.c0.x, exitPortal.x, 0.76),
      exitPortal.y + 0.14,
      -1.75
    );
    this.activeCurve = buildArcLengthCurve(this.c0, this.c1, this.c2, this.c3);
    this.state = 'exiting';
    this.stateTime = 0;
    this.stateDuration = Math.max(1.8, this.activeCurve.totalLen / (UFO_CONFIG.cruiseSpeed * 1.15));
  }

  public update(rawDt: number, elapsed: number, anchors: BirdAnchors): UfoPoseOutput {
    const dt = Math.min(UFO_CONFIG.maxDt, Math.max(0.001, rawDt));
    this.prevPos.copy(this.pos);
    this.stateTime += dt;
    this.ringAngle += dt * 1.8;

    let trailOpacityTarget = 0;
    let resetTrail = false;
    let glowStrength = 0;

    if (this.state === 'hidden') {
      this.visibility = 0;
      this.mistBlend = 1;
      this.scaleFactor = UFO_CONFIG.deepScaleFactor;
      resetTrail = true;
    } else if (this.state === 'entering' && this.activeCurve) {
      const u = Math.min(1, this.stateTime / this.stateDuration);
      evalArcLengthCurve(this.activeCurve, u, this.pos);
      this.visibility = smoothStep(u / 0.44);
      this.mistBlend = 1 - smoothStep((u - 0.16) / 0.68);
      this.scaleFactor = THREE.MathUtils.lerp(UFO_CONFIG.deepScaleFactor, 1.0, smoothStep(u));
      glowStrength = this.visibility * (0.65 + 0.25 * Math.sin(elapsed * 4.0));
      trailOpacityTarget = smoothStep((u - 0.22) / 0.45) * 0.75;
      if (u < 0.06) resetTrail = true;

      if (u >= 1) {
        this.tmpVec.subVectors(this.pos, this.prevPos);
        if (this.tmpVec.lengthSq() > 1e-8) this.flyDir.copy(this.tmpVec).normalize();
        this.activeCurve = null;
        this.state = 'cruising';
        this.stateTime = 0;
        this.stateDuration = randRange(UFO_CONFIG.cruiseDuration[0], UFO_CONFIG.cruiseDuration[1]);
        this.roamWaypoint.copy(this.pickCruiseWaypoint(anchors));
        this.roamWaypointTimer = randRange(2.4, 3.8);
      }
    } else if (this.state === 'cruising') {
      this.visibility = 1;
      this.mistBlend = 0;
      this.scaleFactor = 1;
      glowStrength = 0.85 + 0.15 * Math.sin(elapsed * 3.6);
      trailOpacityTarget = 0.72;

      this.roamWaypointTimer -= dt;
      if (this.pos.distanceTo(this.roamWaypoint) < 0.34 || this.roamWaypointTimer <= 0) {
        this.roamWaypoint.copy(this.pickCruiseWaypoint(anchors));
        this.roamWaypointTimer = randRange(2.4, 4.0);
      }

      const bounds = this.getHeroBounds(anchors);
      this.tmpVec.subVectors(this.roamWaypoint, this.pos);
      if (this.tmpVec.lengthSq() > 1e-6) {
        this.tmpVec.normalize();
        this.flyDir.lerp(this.tmpVec, Math.min(1, dt * 1.55)).normalize();
      }
      this.pos.addScaledVector(this.flyDir, UFO_CONFIG.cruiseSpeed * dt);
      this.pos.y += Math.sin(elapsed * 2.2) * 0.0009;
      this.pos.x = THREE.MathUtils.clamp(this.pos.x, bounds.minLeftX, bounds.maxRightX);
      this.pos.y = THREE.MathUtils.clamp(this.pos.y, bounds.minY, bounds.maxY);
      this.pos.z = THREE.MathUtils.clamp(this.pos.z, 1.32, 1.66);

      if (this.stateTime >= this.stateDuration) {
        this.enterExit(anchors);
      }
    } else if (this.state === 'exiting' && this.activeCurve) {
      const u = Math.min(1, this.stateTime / this.stateDuration);
      evalArcLengthCurve(this.activeCurve, u, this.pos);
      this.mistBlend = smoothStep((u - 0.14) / 0.66);
      this.visibility = 1 - smoothStep((u - 0.50) / 0.48);
      this.scaleFactor = THREE.MathUtils.lerp(1.0, UFO_CONFIG.deepScaleFactor, smoothStep(u));
      glowStrength = this.visibility * 0.80;
      trailOpacityTarget = this.visibility * 0.72;

      if (u >= 1) {
        this.activeCurve = null;
        this.state = 'hidden';
        this.stateTime = 0;
        this.visibility = 0;
        resetTrail = true;
      }
    }

    // Subtle sci-fi saucer tilt & banking into turns
    this.vel.subVectors(this.pos, this.prevPos);
    const moveLen = this.vel.length();
    if (moveLen > 0.0003 && this.state !== 'hidden') {
      const targetBank = THREE.MathUtils.clamp(-this.vel.x / (dt * 2.8), -0.22, 0.22);
      const targetPitch = THREE.MathUtils.clamp(-this.vel.y / (dt * 3.4), -0.14, 0.14);
      this.bank = THREE.MathUtils.lerp(this.bank, targetBank, Math.min(1, dt * 3.2));
      this.pitch = THREE.MathUtils.lerp(this.pitch, targetPitch, Math.min(1, dt * 3.2));
      this.yaw = Math.sin(elapsed * 0.45) * 0.18;
    } else {
      this.bank = THREE.MathUtils.lerp(this.bank, 0, Math.min(1, dt * 3.0));
      this.pitch = THREE.MathUtils.lerp(this.pitch, 0, Math.min(1, dt * 3.0));
    }

    this.outPos.copy(this.pos);
    return {
      state: this.state,
      position: this.outPos,
      yaw: this.yaw,
      pitch: this.pitch,
      bank: this.bank,
      ringAngle: this.ringAngle,
      visibility: this.visibility,
      mistBlend: this.mistBlend,
      scaleFactor: this.scaleFactor,
      glowStrength,
      trailOpacityTarget,
      resetTrail,
    };
  }
}
