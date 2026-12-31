import * as THREE from 'three';

/**
 * Explicit bird behavioral states.
 * Every state owns its own organic duration range, kinematics, and weighted transitions.
 */
export type BirdState =
  | 'idle'
  | 'takeoff'
  | 'flying'
  | 'approaching'
  | 'landing'
  | 'perched'
  | 'walking'
  | 'hopping'
  | 'resting';

export type PaperEvent =
  | { type: 'none' }
  | { type: 'reveal_pickup' }
  | { type: 'grab_paper' }
  | { type: 'release_to_globe' };

/**
 * Centralized timing, kinematics, and behavioral probabilities.
 * Tuned for relaxed, believable, non-robotic songbird/gull motion.
 */
export const BIRD_CONFIG = {
  scale: 0.148,
  /** Distance from birdBodyGroup origin to the bottom of the gripping toes in local space. */
  localFootBottomY: 0.282,
  /** Maximum frame delta (seconds) so tab switches never cause teleporting. */
  maxDt: 0.045,

  // Sky flight durations (seconds)
  takeoffDuration: [1.9, 2.35] as const,
  flyingDuration: [4.8, 7.6] as const,
  approachingDuration: [2.2, 3.0] as const,
  landingDuration: [1.45, 1.85] as const,

  // Perch / search-bar behavior durations (seconds)
  idleDuration: [2.0, 4.0] as const,
  restingDuration: [2.8, 5.2] as const,
  perchedLookDuration: [2.2, 4.2] as const,
  /** Total time spent on the search bar / button before the bird feels like taking off. */
  perchDwellBudget: [10.0, 17.5] as const,
  /** Minimum stay on the button after landing before considering walking/takeoff. */
  minPostLandingStay: 1.6,

  // Walking & hopping parameters
  walkStepDuration: 0.34,
  walkStepLength: 0.115,
  hopDuration: 0.44,
  hopHeight: 0.036,

  // Wingbeat kinematics
  cruiseFlapRate: 8.2,
  climbFlapRate: 10.6,
  takeoffFlapRate: 11.8,
  brakeFlapRate: 7.4,
  wingBobAmplitude: 0.011,

  // Probability of picking up a glowing research paper during a flight cycle
  paperErrandChance: 0.58,

  // Weights when choosing the next on-perch behavior (normalized dynamically)
  perchWeights: {
    idle: 0.24,
    resting: 0.18,
    perched: 0.24,
    walking: 0.22,
    hopping: 0.12,
  },

  // Natural blinking interval (seconds)
  blinkInterval: [2.2, 5.2] as const,
  blinkSpeed: 7.8,
} as const;

export interface BirdAnchors {
  /** World-space position where the bird's toes meet the top surface of the Search button. */
  buttonPerch: THREE.Vector3;
  /** Minimum safe X coordinate when walking/hopping westward along the search bar top rim. */
  walkMinX: number;
  /** Maximum safe X coordinate on top of the Search button. */
  walkMaxX: number;
  /** Center of the 3D Earth globe in world space. */
  globePos: THREE.Vector3;
  /** Globe radius in world units. */
  globeRadius: number;
  /** Visible sky bounds in world units. */
  viewW: number;
  viewH: number;
  /** Floating glowing paper pickup spot in open misty mountain sky. */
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
  /** 0 = fully spread flying wings, 1 = neatly folded perched wings. */
  wingFold: number;
  /** Left/right shoulder Z angle (rad). */
  shoulderZ: number;
  /** Left/right hand/wrist Z angle (rad). */
  handZ: number;
  /** Left/right hand sweep-back Y offset (rad) for asymmetric upstroke & sleek feather tuck. */
  handY: number;
  /** Primary feather fan spread (0 = sleek folded, 1 = wide fanned flight/brake). */
  primarySpread: number;
  /** 0 = legs tucked in flight, 1 = legs extended on/for perch. */
  legExtend: number;
  /** Left & right leg forward/back swing (rad) for alternating walk steps. */
  leftLegRotX: number;
  rightLegRotX: number;
  /** Left & right subtle knee lift scale (1 = standing, <1 = lifted step/crouch). */
  leftLegScaleY: number;
  rightLegScaleY: number;
  /** Blink factor (0 = open eye, 1 = closed eyelid). */
  blink: number;
  /** Trail visibility & opacity target (0 when perched, 1 when flying). */
  trailOpacityTarget: number;
  /** Contact shadow world X and opacity on the search bar/button rim. */
  shadowX: number;
  shadowOpacity: number;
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
const easeOutCubic = (t: number) => 1 - Math.pow(1 - Math.max(0, Math.min(1, t)), 3);
const easeInOutCubic = (t: number) => {
  const c = Math.max(0, Math.min(1, t));
  return c < 0.5 ? 4 * c * c * c : 1 - Math.pow(-2 * c + 2, 3) / 2;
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

export class BirdBehaviorController {
  private state: BirdState = 'approaching';
  private stateTime = 0;
  private stateDuration = 2.4;
  private perchTotalTime = 0;
  private perchDwellTarget = randRange(BIRD_CONFIG.perchDwellBudget[0], BIRD_CONFIG.perchDwellBudget[1]);
  private lastPerchAction: BirdState | null = null;
  private onButton = true;
  private reducedMotion = false;

  // Spatial position & orientation
  private pos = new THREE.Vector3();
  private prevPos = new THREE.Vector3();
  private vel = new THREE.Vector3();
  private perchX = 0;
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
  private headLookTimer = 0;
  private tailSpread = 0;
  private tailPitch = 0;
  private tailFlickTimer = randRange(2.4, 5.0);
  private tailFlickProg = 0;
  private wingFold = 0;
  private legExtend = 0;
  private flapPhase = 0;
  private shrugProg = 0;
  private shrugTimer = randRange(4.0, 8.5);
  private blinkTimer = randRange(BIRD_CONFIG.blinkInterval[0], BIRD_CONFIG.blinkInterval[1]);
  private blinkProg = 0;

  // Curve control points for smooth takeoff / approach / landing
  private c0 = new THREE.Vector3();
  private c1 = new THREE.Vector3();
  private c2 = new THREE.Vector3();
  private c3 = new THREE.Vector3();

  // Flight sub-behavior (varied sweeping loops, soaring vs flapping bursts, optional paper errand)
  private flySeed = randRange(0, Math.PI * 2);
  private flyStyle: 'figure8' | 'glide_arc' | 'globe_circle' = 'figure8';
  private flyBurstTimer = randRange(1.4, 2.6);
  private isFlappingBurst = true;
  private wantsPaperErrand = false;
  private paperSubPhase: 'none' | 'approaching_pickup' | 'carrying_to_throw' | 'done' = 'none';
  private paperSubTime = 0;
  private carryingPaper = false;
  private nextFlightFromRight = false;

  // Walking & hopping state on the search bar
  private walkStartX = 0;
  private walkTargetX = 0;
  private walkTotalSteps = 3;
  private walkDir: -1 | 1 = -1;
  private hopStartX = 0;
  private hopTargetX = 0;

  private readonly outPos = new THREE.Vector3();
  private readonly tmpVec = new THREE.Vector3();

  constructor(anchors: BirdAnchors, reducedMotion: boolean) {
    this.reducedMotion = reducedMotion;
    this.perchX = anchors.buttonPerch.x;

    if (reducedMotion) {
      this.state = 'resting';
      this.pos.copy(anchors.buttonPerch);
      this.wingFold = 1;
      this.legExtend = 1;
      this.yaw = 0.60;
      this.stateDuration = 9999;
    } else {
      // Begin smoothly gliding in from the upper misty sky toward the Search button!
      const startPos = new THREE.Vector3(
        anchors.paperPickup.x + 0.35,
        Math.min(anchors.viewH * 0.38, anchors.buttonPerch.y + 0.72),
        1.50
      );
      this.pos.copy(startPos);
      this.enterState('approaching', anchors);
    }
  }

  private pickNextPerchState(anchors: BirdAnchors): BirdState {
    // Ready to take off after a natural dwell period — return to the button first if walked away!
    if (this.perchTotalTime >= this.perchDwellTarget) {
      if (Math.abs(this.perchX - anchors.buttonPerch.x) > 0.08) {
        this.walkTargetX = anchors.buttonPerch.x;
        return 'walking';
      }
      return 'takeoff';
    }

    const canWalk = anchors.walkMaxX - anchors.walkMinX > 0.16;
    const w: Record<'idle' | 'resting' | 'perched' | 'walking' | 'hopping', number> = {
      ...BIRD_CONFIG.perchWeights,
    };
    if (!canWalk) {
      w.walking = 0;
      w.hopping = 0;
    }
    // Avoid repeating the exact same state back-to-back for organic variety
    if (this.lastPerchAction && w[this.lastPerchAction as keyof typeof w] !== undefined) {
      w[this.lastPerchAction as keyof typeof w] *= 0.25;
    }
    // Encourage returning to rest calmly when far out on the search bar
    const total = w.idle + w.resting + w.perched + w.walking + w.hopping;
    let r = Math.random() * total;
    for (const key of ['idle', 'resting', 'perched', 'walking', 'hopping'] as const) {
      r -= w[key];
      if (r <= 0) return key;
    }
    return 'idle';
  }

  private enterState(next: BirdState, anchors: BirdAnchors) {
    this.lastPerchAction = this.state;
    this.state = next;
    this.stateTime = 0;

    if (next === 'idle') {
      this.stateDuration = randRange(BIRD_CONFIG.idleDuration[0], BIRD_CONFIG.idleDuration[1]);
      this.targetHeadYaw = randRange(-0.18, 0.28);
      this.targetHeadPitch = randRange(-0.04, 0.06);
      this.targetHeadRoll = randRange(-0.06, 0.06);
    } else if (next === 'resting') {
      this.stateDuration = randRange(BIRD_CONFIG.restingDuration[0], BIRD_CONFIG.restingDuration[1]);
      this.targetHeadYaw = this.onButton ? 0.22 : -0.18;
      this.targetHeadPitch = -0.05;
      this.targetHeadRoll = 0.03;
    } else if (next === 'perched') {
      this.stateDuration = randRange(BIRD_CONFIG.perchedLookDuration[0], BIRD_CONFIG.perchedLookDuration[1]);
      this.headLookTimer = 0.05;
    } else if (next === 'walking') {
      this.walkStartX = this.perchX;
      // Pick either return to Search button or a natural spot along the search bar
      if (this.perchTotalTime >= this.perchDwellTarget || (!this.onButton && Math.random() < 0.62)) {
        this.walkTargetX = anchors.buttonPerch.x;
      } else {
        const span = anchors.walkMaxX - anchors.walkMinX;
        const candidate = anchors.walkMinX + randRange(0.05, 0.85) * span;
        this.walkTargetX =
          Math.abs(candidate - this.perchX) < 0.14
            ? (this.perchX > anchors.walkMinX + span * 0.5 ? anchors.walkMinX + span * 0.18 : anchors.buttonPerch.x)
            : candidate;
      }
      const dist = Math.abs(this.walkTargetX - this.walkStartX);
      this.walkDir = this.walkTargetX < this.walkStartX ? -1 : 1;
      this.walkTotalSteps = Math.max(2, Math.round(dist / BIRD_CONFIG.walkStepLength));
      this.stateDuration = this.walkTotalSteps * BIRD_CONFIG.walkStepDuration;
    } else if (next === 'hopping') {
      this.hopStartX = this.perchX;
      const distToButton = Math.abs(this.perchX - anchors.buttonPerch.x);
      if (distToButton > 0.15 && Math.random() < 0.58) {
        this.hopTargetX = THREE.MathUtils.clamp(
          this.perchX + randRange(0.14, Math.min(0.28, distToButton)),
          anchors.walkMinX,
          anchors.walkMaxX
        );
      } else {
        const maxWest = Math.max(0.12, this.perchX - anchors.walkMinX);
        this.hopTargetX = THREE.MathUtils.clamp(
          this.perchX - randRange(0.12, Math.min(0.26, maxWest)),
          anchors.walkMinX,
          anchors.walkMaxX
        );
      }
      this.walkDir = this.hopTargetX < this.hopStartX ? -1 : 1;
      this.stateDuration = BIRD_CONFIG.hopDuration + 0.14; // includes crouch anticipation
    } else if (next === 'takeoff') {
      this.stateDuration = randRange(BIRD_CONFIG.takeoffDuration[0], BIRD_CONFIG.takeoffDuration[1]);
      this.perchTotalTime = 0;
      this.perchDwellTarget = randRange(BIRD_CONFIG.perchDwellBudget[0], BIRD_CONFIG.perchDwellBudget[1]);
      this.wantsPaperErrand = Math.random() < BIRD_CONFIG.paperErrandChance;
      this.paperSubPhase = 'none';
      this.paperSubTime = 0;
      this.c0.copy(this.pos);
      const liftDir = Math.random() < 0.72 ? 1 : -0.65;
      const destX = THREE.MathUtils.clamp(
        this.pos.x + liftDir * randRange(0.45, 0.78),
        -anchors.viewW * 0.44,
        anchors.globePos.x - anchors.globeRadius * 1.15
      );
      const destY = Math.min(anchors.viewH * 0.36, anchors.buttonPerch.y + randRange(0.44, 0.68));
      this.c1.set(this.pos.x + liftDir * 0.12, this.pos.y + 0.24, 1.56);
      this.c2.set(THREE.MathUtils.lerp(this.pos.x, destX, 0.65), destY + 0.16, 1.52);
      this.c3.set(destX, destY, 1.48);
    } else if (next === 'flying') {
      this.stateDuration = randRange(BIRD_CONFIG.flyingDuration[0], BIRD_CONFIG.flyingDuration[1]);
      this.flySeed = randRange(0, Math.PI * 2);
      const r = Math.random();
      this.flyStyle = r < 0.38 ? 'figure8' : r < 0.72 ? 'glide_arc' : 'globe_circle';
      this.flyBurstTimer = randRange(1.2, 2.4);
      this.isFlappingBurst = Math.random() < 0.5;
    } else if (next === 'approaching') {
      // Smooth wide descending approach — ALWAYS stays strictly above the z-10 search bar!
      this.stateDuration = randRange(BIRD_CONFIG.approachingDuration[0], BIRD_CONFIG.approachingDuration[1]);
      this.nextFlightFromRight = this.pos.x >= anchors.buttonPerch.x;
      const flarePoint = new THREE.Vector3(
        anchors.buttonPerch.x + (this.nextFlightFromRight ? 0.30 : -0.26),
        anchors.buttonPerch.y + 0.24,
        1.56
      );
      this.c0.copy(this.pos);
      this.c1.set(
        THREE.MathUtils.lerp(this.pos.x, flarePoint.x, 0.35),
        Math.max(anchors.buttonPerch.y + 0.36, THREE.MathUtils.lerp(this.pos.y, flarePoint.y, 0.35)),
        1.50
      );
      this.c2.set(
        THREE.MathUtils.lerp(this.pos.x, flarePoint.x, 0.75),
        Math.max(anchors.buttonPerch.y + 0.26, flarePoint.y + 0.10),
        1.55
      );
      this.c3.copy(flarePoint);
    } else if (next === 'landing') {
      // Final crisp tree-branch touchdown strictly ABOVE the button top edge (never clips behind z-10!)
      this.stateDuration = randRange(BIRD_CONFIG.landingDuration[0], BIRD_CONFIG.landingDuration[1]);
      this.c0.copy(this.pos);
      const sideSign = this.pos.x >= anchors.buttonPerch.x ? 1 : -1;
      this.c1.set(
        anchors.buttonPerch.x + sideSign * 0.16,
        anchors.buttonPerch.y + 0.11,
        1.57
      );
      this.c2.set(
        anchors.buttonPerch.x + sideSign * 0.04,
        anchors.buttonPerch.y + 0.025,
        1.56
      );
      this.c3.copy(anchors.buttonPerch);
    }
  }

  public update(rawDt: number, elapsed: number, anchors: BirdAnchors): BirdPoseOutput {
    const dt = Math.min(BIRD_CONFIG.maxDt, Math.max(0.001, rawDt));
    this.prevPos.copy(this.pos);

    if (!this.reducedMotion) {
      this.stateTime += dt;
    }

    const onPerchState =
      this.state === 'idle' ||
      this.state === 'resting' ||
      this.state === 'perched' ||
      this.state === 'walking' ||
      this.state === 'hopping';

    if (onPerchState && !this.reducedMotion) {
      this.perchTotalTime += dt;
    }

    // Track whether the bird is currently perched directly on the Search → button
    this.onButton = Math.abs(this.perchX - anchors.buttonPerch.x) < 0.08;

    let wantFold = 0;
    let wantLegs = 0;
    let wantTailSpread = 0;
    let wantTailPitch = 0;
    let flapRate: number = BIRD_CONFIG.cruiseFlapRate;
    let flapAmp = 0.56;
    let isGliding = false;
    let trailOpacityTarget = 1;
    let shadowOpacity = 0;
    let leftLegStride = 0;
    let rightLegStride = 0;
    let leftLegScale = 1;
    let rightLegScale = 1;
    let wingBobY = 0;
    let bodyPitchOverride: number | null = null;
    let bodyYawOverride: number | null = null;
    let bodyBankOverride: number | null = null;
    let paperEvent: PaperEvent = { type: 'none' };

    // Keep perchX safely clamped inside current search-bar bounds on resize
    if (onPerchState) {
      this.perchX = THREE.MathUtils.clamp(this.perchX, anchors.walkMinX, anchors.walkMaxX);
    }

    // ──────────────────────────────────────────────────────────────
    // STATE MACHINE
    // ──────────────────────────────────────────────────────────────
    if (this.state === 'idle' || this.state === 'resting') {
      const isRest = this.state === 'resting';
      const breatheFreq = isRest ? 1.85 : 2.35;
      const breatheAmp = isRest ? 0.0042 : 0.0030;
      const breathe = Math.sin(elapsed * breatheFreq) * breatheAmp;

      // Very gentle occasional tail poise correction while still
      this.tailFlickTimer -= dt;
      if (this.tailFlickTimer <= 0 && this.tailFlickProg <= 0) {
        this.tailFlickProg = 0.001;
        this.tailFlickTimer = randRange(3.2, 6.5);
      }
      let flick = 0;
      if (this.tailFlickProg > 0) {
        this.tailFlickProg += dt * 4.2;
        if (this.tailFlickProg >= 1) this.tailFlickProg = 0;
        else flick = Math.sin(this.tailFlickProg * Math.PI) * 0.14;
      }

      // Tiny occasional feather/wing shrug settle while perched
      this.shrugTimer -= dt;
      if (this.shrugTimer <= 0 && this.shrugProg <= 0) {
        this.shrugProg = 0.001;
        this.shrugTimer = randRange(5.0, 9.5);
      }
      if (this.shrugProg > 0) {
        this.shrugProg += dt * 2.5;
        if (this.shrugProg >= 1) this.shrugProg = 0;
      }
      const shrug = this.shrugProg > 0 ? Math.sin(this.shrugProg * Math.PI) : 0;

      // Natural stillness — almost zero drift!
      this.pos.set(this.perchX, anchors.buttonPerch.y + breathe, anchors.buttonPerch.z);
      bodyYawOverride = this.onButton ? 0.56 : 0.42;
      bodyPitchOverride = isRest ? -0.04 + Math.sin(elapsed * breatheFreq) * 0.015 : -0.02;
      bodyBankOverride = 0;

      wantFold = 1 - shrug * 0.16;
      wantLegs = 1;
      wantTailPitch = flick;
      wantTailSpread = shrug * 0.14;
      trailOpacityTarget = 0;
      shadowOpacity = 0.85;

      if (!this.reducedMotion && this.stateTime >= this.stateDuration) {
        if (this.perchTotalTime < BIRD_CONFIG.minPostLandingStay) {
          this.enterState('perched', anchors);
        } else {
          this.enterState(this.pickNextPerchState(anchors), anchors);
        }
      }
    } else if (this.state === 'perched') {
      // Alert perched observation: crisp bird-like head turns toward sky, globe, and search field!
      const breathe = Math.sin(elapsed * 2.4) * 0.0032;
      this.headLookTimer -= dt;
      if (this.headLookTimer <= 0) {
        this.headLookTimer = randRange(0.75, 1.55);
        const choice = Math.random();
        if (choice < 0.28) {
          // Curious peek down at the search bar / input field!
          this.targetHeadYaw = randRange(-0.55, 0.18);
          this.targetHeadPitch = randRange(0.18, 0.30);
          this.targetHeadRoll = randRange(-0.18, 0.18);
        } else if (choice < 0.65) {
          // Glance over toward the rotating Earth globe
          this.targetHeadYaw = randRange(0.32, 0.72);
          this.targetHeadPitch = randRange(-0.14, 0.04);
          this.targetHeadRoll = randRange(-0.14, 0.14);
        } else {
          // Look out toward viewer/left mountains
          this.targetHeadYaw = randRange(-0.72, -0.22);
          this.targetHeadPitch = randRange(-0.10, 0.08);
          this.targetHeadRoll = randRange(-0.16, 0.16);
        }
      }

      this.pos.set(this.perchX, anchors.buttonPerch.y + breathe, anchors.buttonPerch.z);
      bodyYawOverride = this.onButton ? 0.58 : (this.targetHeadYaw < 0 ? -0.35 : 0.48);
      bodyPitchOverride = -0.04 + Math.sin(elapsed * 2.0) * 0.02;
      bodyBankOverride = Math.sin(elapsed * 1.4) * 0.018;
      wantFold = 1;
      wantLegs = 1;
      wantTailPitch = Math.sin(elapsed * 2.4) * 0.045;
      trailOpacityTarget = 0;
      shadowOpacity = 0.85;

      if (!this.reducedMotion && this.stateTime >= this.stateDuration) {
        this.enterState(this.pickNextPerchState(anchors), anchors);
      }
    } else if (this.state === 'walking') {
      // Real discrete alternating-foot stepping along the search bar top rim (NO sideways sliding!)
      const u = Math.min(1, this.stateTime / this.stateDuration);
      const stepFloat = u * this.walkTotalSteps;
      const stepIndex = Math.min(this.walkTotalSteps - 1, Math.floor(stepFloat));
      const sub = u >= 1 ? 1 : stepFloat - stepIndex;

      // Ease each individual step so the bird pauses microscopically as each foot plants!
      const plantedEase = smoothStep(Math.min(1, sub * 1.18));
      const progress = (stepIndex + plantedEase) / this.walkTotalSteps;
      this.perchX = THREE.MathUtils.lerp(this.walkStartX, this.walkTargetX, progress);

      const isLeftStep = stepIndex % 2 === 0;
      const swing = Math.sin(sub * Math.PI);
      const stride = (isLeftStep ? 1 : -1) * swing * 0.46;
      leftLegStride = stride;
      rightLegStride = -stride;
      leftLegScale = isLeftStep ? 1 - swing * 0.16 : 1;
      rightLegScale = isLeftStep ? 1 : 1 - swing * 0.16;

      // Subtle authentic vertical weight shift & pigeon-like head bob synced to steps
      const stepBounce = swing * 0.0095;
      this.pos.set(this.perchX, anchors.buttonPerch.y + stepBounce, anchors.buttonPerch.z);
      bodyYawOverride = this.walkDir < 0 ? -1.32 : 1.32;
      bodyPitchOverride = 0.05 + swing * 0.045;
      bodyBankOverride = (isLeftStep ? 1 : -1) * swing * 0.05;
      this.targetHeadYaw = 0;
      this.targetHeadPitch = 0.12 - swing * 0.14;
      this.targetHeadRoll = 0;
      wantFold = 1;
      wantLegs = 1;
      wantTailPitch = -0.06 + swing * 0.08;
      trailOpacityTarget = 0;
      shadowOpacity = Math.max(0.55, 0.85 - stepBounce * 18);

      if (u >= 1) {
        this.perchX = this.walkTargetX;
        if (this.perchTotalTime >= this.perchDwellTarget && Math.abs(this.perchX - anchors.buttonPerch.x) < 0.08) {
          this.enterState('takeoff', anchors);
        } else {
          this.enterState(Math.random() < 0.5 ? 'perched' : 'idle', anchors);
        }
      }
    } else if (this.state === 'hopping') {
      // Crouch anticipation (0.14s) -> crisp short parabolic hop -> cushioned landing
      const antic = 0.14;
      if (this.stateTime < antic) {
        const aU = this.stateTime / antic;
        this.pos.set(this.hopStartX, anchors.buttonPerch.y - Math.sin(aU * Math.PI * 0.5) * 0.015, anchors.buttonPerch.z);
        bodyPitchOverride = 0.22 * aU;
        bodyYawOverride = this.walkDir < 0 ? -1.25 : 1.25;
        leftLegScale = 1 - aU * 0.18;
        rightLegScale = 1 - aU * 0.18;
        wantFold = 0.94;
        shadowOpacity = 0.88;
      } else {
        const hU = Math.min(1, (this.stateTime - antic) / BIRD_CONFIG.hopDuration);
        const arc = Math.sin(hU * Math.PI);
        this.perchX = THREE.MathUtils.lerp(this.hopStartX, this.hopTargetX, easeOutCubic(hU));
        this.pos.set(this.perchX, anchors.buttonPerch.y + arc * BIRD_CONFIG.hopHeight, anchors.buttonPerch.z);
        bodyYawOverride = this.walkDir < 0 ? -1.25 : 1.25;
        bodyPitchOverride = THREE.MathUtils.lerp(-0.18, 0.08, hU);
        leftLegStride = (1 - hU) * -0.25;
        rightLegStride = (1 - hU) * -0.25;
        wantFold = 1 - arc * 0.32; // Tiny balance flutter during hop!
        wantTailSpread = arc * 0.22;
        shadowOpacity = Math.max(0.28, 0.84 - arc * 0.5);
      }
      wantLegs = 1;
      trailOpacityTarget = 0;

      if (this.stateTime >= this.stateDuration) {
        this.perchX = this.hopTargetX;
        this.enterState('perched', anchors);
      }
    } else if (this.state === 'takeoff') {
      // Crouch push-off (first 0.28s) -> vigorous deep downstrokes accelerating cleanly into the sky!
      const crouchT = 0.28;
      if (this.stateTime < crouchT) {
        const cU = this.stateTime / crouchT;
        this.pos.set(this.c0.x, this.c0.y - Math.sin(cU * Math.PI * 0.5) * 0.020, this.c0.z);
        bodyPitchOverride = 0.28 * cU;
        bodyYawOverride = this.c3.x >= this.c0.x ? 0.82 : -0.82;
        this.targetHeadPitch = -0.22 * cU;
        wantFold = 1 - cU * 0.35;
        wantLegs = 1;
        leftLegScale = 1 - cU * 0.22;
        rightLegScale = 1 - cU * 0.22;
        shadowOpacity = 0.84;
        trailOpacityTarget = 0;
      } else {
        const u = Math.min(1, (this.stateTime - crouchT) / (this.stateDuration - crouchT));
        const e = easeInOutCubic(u);
        evalCubic(this.c0, this.c1, this.c2, this.c3, e, this.pos);
        wantFold = 0;
        wantLegs = 1 - smoothStep(u / 0.32);
        wantTailSpread = u < 0.38 ? 0.34 : 0.12;
        flapRate = u < 0.45 ? BIRD_CONFIG.takeoffFlapRate : BIRD_CONFIG.climbFlapRate;
        flapAmp = u < 0.45 ? 0.72 : 0.60;
        shadowOpacity = Math.max(0, (1 - u * 4.5) * 0.72);
        trailOpacityTarget = smoothStep((u - 0.15) / 0.25);

        if (u >= 1) {
          this.enterState('flying', anchors);
          if (this.wantsPaperErrand) {
            this.paperSubPhase = 'approaching_pickup';
            this.paperSubTime = 0;
            this.c0.copy(this.pos);
            this.c3.copy(anchors.paperPickup);
            this.c1.set(THREE.MathUtils.lerp(this.c0.x, anchors.paperPickup.x, 0.35), this.c0.y + 0.12, 1.50);
            this.c2.set(THREE.MathUtils.lerp(this.c0.x, anchors.paperPickup.x, 0.72), anchors.paperPickup.y + 0.14, 1.49);
            paperEvent = { type: 'reveal_pickup' };
          }
        }
      }
    } else if (this.state === 'flying') {
      // Optional serene paper collection & globe toss errand mid-flight
      if (this.paperSubPhase === 'approaching_pickup') {
        this.paperSubTime += dt;
        const pU = Math.min(1, this.paperSubTime / 1.45);
        this.c3.copy(anchors.paperPickup);
        evalCubic(this.c0, this.c1, this.c2, this.c3, easeInOutCubic(pU), this.pos);
        flapRate = pU > 0.65 ? BIRD_CONFIG.cruiseFlapRate * 0.9 : BIRD_CONFIG.cruiseFlapRate;
        flapAmp = 0.52;
        wantTailSpread = pU > 0.7 ? 0.28 : 0.08;
        if (pU >= 1) {
          this.paperSubPhase = 'carrying_to_throw';
          this.paperSubTime = 0;
          this.carryingPaper = true;
          paperEvent = { type: 'grab_paper' };
          this.c0.copy(this.pos);
          this.c3.copy(anchors.throwLaunch);
          this.c1.set(this.pos.x - 0.06, this.pos.y + 0.16, 1.52);
          this.c2.set(THREE.MathUtils.lerp(this.pos.x, anchors.throwLaunch.x, 0.7), anchors.throwLaunch.y + 0.12, 1.52);
        }
      } else if (this.paperSubPhase === 'carrying_to_throw') {
        this.paperSubTime += dt;
        const cU = Math.min(1, this.paperSubTime / 1.65);
        this.c3.copy(anchors.throwLaunch);
        evalCubic(this.c0, this.c1, this.c2, this.c3, easeInOutCubic(cU), this.pos);
        flapRate = BIRD_CONFIG.climbFlapRate;
        flapAmp = 0.58;
        if (cU > 0.62) {
          const toGlobe = Math.atan2(anchors.globePos.x - this.pos.x, 0.95 - this.pos.z + 0.8);
          bodyYawOverride = THREE.MathUtils.lerp(this.yaw, toGlobe, Math.min(1, dt * 4.5));
          bodyPitchOverride = -0.18;
        }
        if (cU >= 1) {
          this.paperSubPhase = 'done';
          this.carryingPaper = false;
          paperEvent = { type: 'release_to_globe' };
          // Enjoy a graceful post-throw glide before eventually returning to the Search button
          this.stateTime = Math.min(this.stateTime, Math.max(0, this.stateDuration - randRange(2.4, 3.8)));
          this.flyBurstTimer = 1.6;
          this.isFlappingBurst = false;
        }
      } else {
        // Varied, relaxed soaring loops across the misty mountain sky
        this.flyBurstTimer -= dt;
        if (this.flyBurstTimer <= 0) {
          this.isFlappingBurst = !this.isFlappingBurst;
          this.flyBurstTimer = this.isFlappingBurst ? randRange(1.15, 2.0) : randRange(1.6, 2.9);
        }
        isGliding = !this.isFlappingBurst;
        flapRate = isGliding ? 0.6 : BIRD_CONFIG.cruiseFlapRate;
        flapAmp = isGliding ? 0.04 : 0.52;
        wantTailSpread = isGliding ? 0.30 : 0.08;

        const gX = anchors.globePos.x || 0.85;
        const centerX = THREE.MathUtils.lerp(anchors.buttonPerch.x + 0.10, gX - anchors.globeRadius * 0.95, 0.48);
        const ampX = Math.max(0.45, Math.min(0.86, (gX - anchors.globeRadius * 0.85 - anchors.buttonPerch.x) * 0.72));
        const baseY = Math.max(0.26, anchors.buttonPerch.y + 0.48);
        const w = this.stateTime * 0.46 + this.flySeed;

        let tx = centerX;
        let ty = baseY;
        let tz = 1.48;
        if (this.flyStyle === 'figure8') {
          tx = centerX + Math.sin(w) * ampX;
          ty = baseY + Math.sin(w * 2) * 0.19;
          tz = 1.44 + Math.cos(w) * 0.20;
        } else if (this.flyStyle === 'glide_arc') {
          tx = centerX + Math.sin(w * 0.85) * ampX * 1.05;
          ty = baseY + Math.cos(w * 1.15) * 0.22;
          tz = 1.48 + Math.sin(w * 0.7) * 0.18;
        } else {
          tx = centerX + ampX * 0.35 + Math.cos(w * 1.05) * ampX * 0.65;
          ty = baseY + Math.sin(w * 1.05) * 0.22;
          tz = 1.50 + Math.sin(w * 1.05) * 0.22;
        }

        // Smooth steering toward the sky trajectory (never snaps!)
        const steerAlpha = Math.min(1, dt * 1.85);
        this.pos.x = THREE.MathUtils.lerp(
          this.pos.x,
          THREE.MathUtils.clamp(tx, -anchors.viewW * 0.46, gX - anchors.globeRadius * 0.95),
          steerAlpha
        );
        this.pos.y = THREE.MathUtils.lerp(
          this.pos.y,
          THREE.MathUtils.clamp(ty, Math.max(0.14, anchors.buttonPerch.y + 0.22), anchors.viewH * 0.44),
          steerAlpha
        );
        this.pos.z = THREE.MathUtils.lerp(this.pos.z, THREE.MathUtils.clamp(tz, 1.24, 1.78), steerAlpha);

        if (this.stateTime >= this.stateDuration) {
          this.enterState('approaching', anchors);
        }
      }
    } else if (this.state === 'approaching') {
      // Smooth curved approach from open sky bleeding speed naturally into the flare point above the Search button
      const u = Math.min(1, this.stateTime / this.stateDuration);
      const flarePoint = this.tmpVec.set(
        anchors.buttonPerch.x + (this.nextFlightFromRight ? 0.30 : -0.26),
        anchors.buttonPerch.y + 0.24,
        1.56
      );
      this.c3.copy(flarePoint);
      evalCubic(this.c0, this.c1, this.c2, this.c3, easeInOutCubic(u), this.pos);
      // Never slip below the button's top edge behind the z-10 search bar!
      this.pos.y = Math.max(this.pos.y, anchors.buttonPerch.y + 0.14);

      isGliding = u < 0.62;
      flapRate = isGliding ? 1.0 : BIRD_CONFIG.brakeFlapRate;
      flapAmp = isGliding ? 0.06 : 0.44;
      wantTailSpread = smoothStep(u) * 0.34;
      wantLegs = smoothStep((u - 0.58) / 0.42) * 0.45;
      trailOpacityTarget = 1 - smoothStep((u - 0.45) / 0.55);

      if (u >= 1) {
        this.enterState('landing', anchors);
      }
    } else if (this.state === 'landing') {
      // Final precision braking descent onto the EXACT top surface of the Search → button!
      const u = Math.min(1, this.stateTime / this.stateDuration);
      const decel = easeOutCubic(u);
      this.c3.copy(anchors.buttonPerch);
      this.c2.set(
        THREE.MathUtils.lerp(this.c0.x, anchors.buttonPerch.x, 0.72),
        anchors.buttonPerch.y + 0.025,
        1.56
      );
      evalCubic(this.c0, this.c1, this.c2, this.c3, decel, this.pos);
      this.pos.y = Math.max(this.pos.y, anchors.buttonPerch.y);

      // Subtle cushioned knee-bend impact settle right on touchdown
      const touchU = THREE.MathUtils.clamp((u - 0.80) / 0.20, 0, 1);
      const settleBend = u > 0.80 ? Math.sin(touchU * Math.PI) * 0.015 : 0;
      this.pos.y -= settleBend;
      leftLegScale = 1 - settleBend * 9;
      rightLegScale = 1 - settleBend * 9;

      const flareEnv = Math.sin(Math.min(1, u / 0.86) * Math.PI);
      bodyPitchOverride = -0.34 * flareEnv;
      bodyYawOverride = THREE.MathUtils.lerp(this.yaw, 0.58, Math.min(1, dt * 4.5));
      bodyBankOverride = 0;

      // Head stays level looking right down at the Search button edge!
      this.targetHeadPitch = 0.24 * flareEnv;
      this.targetHeadYaw = 0;

      wantTailSpread = flareEnv * 0.88; // Wide fanned tail airbrake!
      wantTailPitch = flareEnv * 0.44;
      wantLegs = smoothStep(Math.min(1, u / 0.52));
      wantFold = smoothStep((u - 0.66) / 0.34);
      flapRate = THREE.MathUtils.lerp(9.2, 4.0, u);
      flapAmp = THREE.MathUtils.lerp(0.62, 0.12, smoothStep((u - 0.48) / 0.52));
      shadowOpacity = smoothStep((u - 0.64) / 0.36) * 0.84;
      trailOpacityTarget = 0;

      if (u >= 1) {
        this.perchX = anchors.buttonPerch.x;
        this.onButton = true;
        this.pos.copy(anchors.buttonPerch);
        this.perchTotalTime = 0;
        this.enterState('idle', anchors);
      }
    }

    // ──────────────────────────────────────────────────────────────
    // ASYMMETRIC REAL-BIRD WINGBEAT (faster power downstroke + softer recovery upstroke)
    // ──────────────────────────────────────────────────────────────
    this.flapPhase += dt * flapRate;
    const rawS = Math.sin(this.flapPhase);
    // Asymmetric waveform: sharper downstroke (-1..0), gentler recovery upstroke (0..1)
    const asym = rawS < 0 ? -Math.pow(-rawS, 0.78) : Math.pow(rawS, 1.18);

    // Real body lift bob during flapping! (Body rises slightly as wings push air DOWN)
    if (!onPerchState && !isGliding) {
      wingBobY = -asym * BIRD_CONFIG.wingBobAmplitude * (1 - this.wingFold);
      this.pos.y += wingBobY;
    }

    const flyShZ = isGliding
      ? 0.13 + 0.02 * Math.sin(elapsed * 1.7)
      : 0.08 + flapAmp * asym;
    // Slight wrist/hand fold on upstroke so it looks like feathering through air instead of a stiff paddle!
    const upstrokeFlex = isGliding ? 0 : Math.max(0, Math.cos(this.flapPhase)) * 0.22;
    const flyHandZ = isGliding
      ? -0.05
      : 0.40 * Math.sin(this.flapPhase - 1.05);
    const flyHandY = isGliding ? 0.04 : upstrokeFlex;
    const flyPrimSpread = isGliding ? 0.72 : (rawS < 0 ? 1.0 : 0.62);

    // Smooth state blending
    this.wingFold = THREE.MathUtils.lerp(this.wingFold, wantFold, Math.min(1, dt * 6.8));
    this.legExtend = THREE.MathUtils.lerp(this.legExtend, wantLegs, Math.min(1, dt * 7.8));
    this.tailSpread = THREE.MathUtils.lerp(this.tailSpread, wantTailSpread, Math.min(1, dt * 6.5));
    this.tailPitch = THREE.MathUtils.lerp(this.tailPitch, wantTailPitch, Math.min(1, dt * 6.5));
    this.headYaw = THREE.MathUtils.lerp(this.headYaw, this.targetHeadYaw, Math.min(1, dt * 7.5));
    this.headPitch = THREE.MathUtils.lerp(this.headPitch, this.targetHeadPitch, Math.min(1, dt * 7.5));
    this.headRoll = THREE.MathUtils.lerp(this.headRoll, this.targetHeadRoll, Math.min(1, dt * 7.5));

    // Sleek folded perched wing posture (tucks snugly along flanks + fans outer primaries inward!)
    const f = this.wingFold;
    const shoulderZ = THREE.MathUtils.lerp(flyShZ, -0.40, f);
    const handZ = THREE.MathUtils.lerp(flyHandZ, -0.24, f);
    const handY = THREE.MathUtils.lerp(flyHandY, 0.34, f);
    const primarySpread = THREE.MathUtils.lerp(flyPrimSpread, 0.0, f);

    // Smooth velocity-derived orientation when flying
    this.vel.subVectors(this.pos, this.prevPos);
    const moveLen = this.vel.length();
    if (bodyYawOverride === null && moveLen > 0.0004) {
      const desiredYaw = Math.atan2(this.vel.x, this.vel.z);
      const dy = Math.atan2(Math.sin(desiredYaw - this.yaw), Math.cos(desiredYaw - this.yaw));
      this.yawRate = THREE.MathUtils.lerp(this.yawRate, THREE.MathUtils.clamp(dy * 4.2, -2.8, 2.8), Math.min(1, dt * 4.6));
      this.yaw += dy * Math.min(1, dt * 5.2);
      const desiredPitch = THREE.MathUtils.clamp(-Math.asin(THREE.MathUtils.clamp(this.vel.y / moveLen, -0.48, 0.48)), -0.38, 0.38);
      this.pitch = THREE.MathUtils.lerp(this.pitch, desiredPitch, Math.min(1, dt * 4.8));
      this.bank = THREE.MathUtils.lerp(this.bank, THREE.MathUtils.clamp(-this.yawRate * 0.28, -0.42, 0.42), Math.min(1, dt * 4.4));
    } else {
      if (bodyYawOverride !== null) {
        const dy = Math.atan2(Math.sin(bodyYawOverride - this.yaw), Math.cos(bodyYawOverride - this.yaw));
        this.yaw += dy * Math.min(1, dt * 5.8);
      }
      if (bodyPitchOverride !== null) {
        this.pitch = THREE.MathUtils.lerp(this.pitch, bodyPitchOverride, Math.min(1, dt * 5.8));
      }
      if (bodyBankOverride !== null) {
        this.bank = THREE.MathUtils.lerp(this.bank, bodyBankOverride, Math.min(1, dt * 5.8));
      }
    }

    // Natural blinking (even when resting calmly!)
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

    const baseLegRotX = THREE.MathUtils.lerp(1.25, 0.03, this.legExtend);
    const baseLegScaleY = THREE.MathUtils.lerp(0.42, 1.0, this.legExtend);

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
      wingFold: this.wingFold,
      shoulderZ,
      handZ,
      handY,
      primarySpread,
      legExtend: this.legExtend,
      leftLegRotX: baseLegRotX + leftLegStride,
      rightLegRotX: baseLegRotX + rightLegStride,
      leftLegScaleY: baseLegScaleY * leftLegScale,
      rightLegScaleY: baseLegScaleY * rightLegScale,
      blink,
      trailOpacityTarget,
      shadowX: onPerchState ? this.perchX : anchors.buttonPerch.x,
      shadowOpacity,
      paperEvent,
      carryingPaper: this.carryingPaper,
    };
  }
}
