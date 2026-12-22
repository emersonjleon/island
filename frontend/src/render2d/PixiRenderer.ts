// PixiJS 2D renderer. World units are hex radii scaled by UNIT pixels; the camera
// is the transform of the world container, moved by the input package through
// panBy / zoomAt / centerOn.
import { Application, Container, Graphics, Sprite, Text, Texture } from "pixi.js";

import { BoardGeometry, hexCenter, hexCorners, homeIsland, landIslands, type Pt } from "../board/geometry";
import type { BoardMsg, BoatView, Resource } from "../protocol/types";
import type { FitTarget, Insets, Overlays, PickResult, Renderer } from "../render/Renderer";
import { constructionProgress, settlerPosition } from "../sim/interp";
import { missionTargets } from "../state/mission";
import { buildingLife, conflictLife } from "../state/conflict";
import { ownGatherNumbers } from "../state/settlers";
import { agePlayer } from "../state/ages";
import { known, WARNING_HOLD_MS, type GameStore } from "../state/store";
import { drawBoat, drawBuilding } from "./buildings";
import { drawTerrainDecor, drawWaves } from "./decor";
import { drawHarbor } from "./harbor";
import { animatePile, ConfettiBurst, drawPile, PILE_MIN_PX, PILE_R, stackOffset, type PileSprite } from "./party";
import * as P from "./palette";

const UNIT = 60;
const MIN_ZOOM = 0.2;
const MAX_ZOOM = 4;
const MAX_RESOLUTION = 2;
/** Largest side of the cached board texture, in pixels. Phones get a smaller one and no
 * multisampling: a 4096px multisampled texture takes about 256 MB, enough for some
 * phones to drop the WebGL context, which blanks the board. */
const MAX_CACHE_PX = 4096;
const MAX_CACHE_PX_PHONE = 3072;
/** Build candidates: dash and gap along a road (hex radii), line width (px), dashes round a spot. */
const DASH = 0.08;
const GAP = 0.075;
const CAND_W = 4;
const RING_DASHES = 8;
/** Roads stop this share of the edge short of each vertex. */
const ROAD_INSET = 0.18;
/** One beat of the chosen candidate's glow (ms). */
const PULSE_MS = 1100;
/** The chosen spot's preview building is see-through, so it never passes for a built one. */
const GHOST_ALPHA = 0.5;
/** Smallest width and height (hex radii) the camera frames at the start under Growing sight. */
const MIN_PARTIAL_SPAN = 8;
/** Rings of mist drawn round the land a player has seen (Growing sight), and how thick
 * each one is, from the edge of the seen land outwards: a soft fade, not a wall. */
const MIST_ALPHA = [0.55, 0.85, 1, 1];
const CLOUD_RINGS = MIST_ALPHA.length;
/** Diameter of one soft puff of mist, in hex radii: puffs overlap so no hex outline shows. */
const MIST_PUFF = 3.4;

/** Fog over land seen before but not in sight now: what stands there is only remembered.
 * Puff size (hex radii) and thickness, plus smaller puffs round each hex so the edge of
 * the field of vision is a soft, uneven bank of mist instead of a line. */
const VEIL_PUFF = 2.3;
const VEIL_ALPHA = 0.72;
/** Live fog: nothing shows out of sight, so the mist there is opaque. */
const VEIL_ALPHA_LIVE = 1;
/** Live fog: size (hex radii) of the extra puff over hexes deep in the mist. */
const VEIL_DEEP_PUFF = 3.4;
/** Live fog: size of the puffs pushed outwards from hexes at the edge of the field of vision. */
const VEIL_EDGE_PUFF = 1.9;
const VEIL_WISPS = 3;
const VEIL_WISP_PUFF = 1.5;
const VEIL_WISP_ALPHA = 0.5;
/** How long (ms) the fog takes to drift in or clear when the field of vision changes. */
const VEIL_FADE_MS = 600;

let puffTexture: Texture | null = null;
/** A white disc that fades out towards its rim (drawn once, tinted per use). Soft
 * sprites instead of a blur filter: filters get clipped to the screen when the board
 * is cached, and are slow on phones. */
function puff(): Texture {
  if (puffTexture) return puffTexture;
  const size = 128;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const grad = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.4, "rgba(255,255,255,0.95)");
  grad.addColorStop(0.7, "rgba(255,255,255,0.6)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, size, size);
  puffTexture = Texture.from(canvas);
  return puffTexture;
}
const HEX_DIRS: [number, number][] = [[1, 0], [1, -1], [0, -1], [-1, 0], [-1, 1], [0, 1]];

/** A small deterministic hash of a hex position (0..1), so the mist looks the same every redraw. */
function hexNoise(q: number, r: number, salt: number): number {
  let h = (q * 374761393 + r * 668265263 + salt * 2147483647) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

/** Dashes from ``a`` to ``b`` (pixels), centred so both ends look the same. */
function dashedLine(g: Graphics, a: Pt, b: Pt, dash: number, gap: number): void {
  const len = Math.hypot(b.x - a.x, b.y - a.y);
  if (len <= 0) return;
  const n = Math.max(1, Math.round((len + gap) / (dash + gap)));
  const d = (len - gap * (n - 1)) / n;
  const ux = (b.x - a.x) / len;
  const uy = (b.y - a.y) / len;
  for (let i = 0; i < n; i++) {
    const s0 = i * (d + gap);
    g.moveTo(a.x + ux * s0, a.y + uy * s0).lineTo(a.x + ux * (s0 + d), a.y + uy * (s0 + d));
  }
}

/** True for colours that need a dark halo to show (white, yellow). */
function isLight(c: number): boolean {
  const r = (c >> 16) & 0xff;
  const g = (c >> 8) & 0xff;
  const b = c & 0xff;
  return r * 299 + g * 587 + b * 114 > 150_000;
}

/** A ring of ``n`` dashes round (x, y). */
function dashedRing(g: Graphics, x: number, y: number, r: number, n: number): void {
  const step = (Math.PI * 2) / n;
  for (let i = 0; i < n; i++) {
    const a0 = i * step;
    g.moveTo(x + Math.cos(a0) * r, y + Math.sin(a0) * r).arc(x, y, r, a0, a0 + step * 0.6);
  }
}

export class PixiRenderer implements Renderer {
  private app = new Application();
  private world = new Container();
  private boardLayer = new Container();
  private piecesLayer = new Graphics();
  private overlayLayer = new Graphics();
  private progressLayer = new Graphics();
  private settlerLayer = new Graphics();
  /** Gathering numbers under the viewer's own settlers (settlers variation), by settler id. */
  private settlerLabels = new Container();
  private settlerLabelText = new Map<number, Text>();
  /** War: countdowns over the pieces an attack is coming to, by "kind:target". */
  private warningLabels = new Container();
  private warningText = new Map<string, Text>();
  /** Which way each boat's bow points (1 right, -1 left), kept from its last move. */
  private boatFacing = new Map<number, number>();
  private robberLayer = new Graphics();
  /** Under fog: mist over land seen before but not in sight now. Each change of the
   * field of vision draws a new bank that fades in while the old one fades out. */
  private veilLayer = new Container();
  private veilKey = "";
  private veilFades: { c: Container; from: number; to: number; t0: number }[] = [];
  private focusLayer = new Graphics();
  /** Party mode: the cards on the hexes (rebuilt when the state changes). */
  private partyLayer = new Container();
  private piles = new Map<string, { sprite: PileSprite; cx: number; cy: number; dx: number; dy: number; x: number; y: number;
    expires: number; born: number }>();
  /** When each pile id was first seen (so a redraw does not replay its pop-in). */
  private pileBorn = new Map<string, number>();
  private bursts: ConfettiBurst[] = [];
  private partyBursts = new Graphics();
  /** The events batch whose grabs already burst (redraws must not replay them). */
  private burstBatch: unknown = null;
  private geo: BoardGeometry | null = null;
  private board: BoardMsg | null = null;
  private drawnVersion = -1;
  /** Resolution the static board is cached at (0 = not cached yet). */
  private cacheRes = 0;
  private overlays: Overlays = {};
  private store: GameStore | null = null;
  private lastNow = 0;
  private resizeObserver: ResizeObserver | null = null;
  private coarse = false;
  /** Set when the GPU lost what it held (context lost, page hidden): redraw the board. */
  private boardStale = false;
  private onContextRestored = () => { this.boardStale = true; };
  private onVisibility = () => { if (document.visibilityState === "visible") this.boardStale = true; };
  private fitInsets: () => Insets = () => ({ top: 0, right: 0, bottom: 0, left: 0 });

  async mount(el: HTMLElement): Promise<void> {
    // Phones: no MSAA and at most 2x pixels, which keeps the frame rate up and the battery cool.
    const coarse = typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches;
    this.coarse = coarse;
    // The sea around the board is the page's own gradient behind a transparent canvas.
    await this.app.init({ resizeTo: el, backgroundAlpha: 0, antialias: !coarse, autoDensity: true,
                          resolution: Math.min(window.devicePixelRatio || 1, MAX_RESOLUTION),
                          ...(coarse ? { powerPreference: "low-power" as const } : {}) });
    el.appendChild(this.app.canvas);
    this.keepCentreOnResize(el);
    // Phones drop the WebGL context when the game goes to the background (or runs short of
    // memory). Pixi restores the context, but the cached board texture comes back empty and
    // the number tokens' text textures come back blank (their canvases went back to a shared
    // pool), so the board is drawn again from scratch.
    this.app.canvas.addEventListener("webglcontextrestored", this.onContextRestored);
    document.addEventListener("visibilitychange", this.onVisibility);
    this.world.addChild(this.boardLayer, this.piecesLayer, this.progressLayer, this.robberLayer, this.veilLayer,
                        this.overlayLayer, this.focusLayer, this.settlerLayer, this.settlerLabels,
                        this.warningLabels, this.partyLayer, this.partyBursts);
    this.app.stage.addChild(this.world);
  }

  update(store: GameStore, now: number): void {
    this.store = store;
    this.lastNow = now;
    if (this.boardStale && this.board && this.geo) {
      this.boardStale = false;
      this.drawBoard();
      this.cacheRes = 0;
      this.drawnVersion = -1;
    }
    if (store.board && store.board !== this.board) {
      // Newly seen land (Growing sight) redraws the board but leaves the camera where it is.
      const refit = this.board === null || !store.board.partial;
      this.board = store.board;
      this.geo = new BoardGeometry(store.board);
      this.drawBoard();
      this.cacheRes = 0;
      if (refit) this.fit();
      this.drawnVersion = -1;
    }
    if (!this.geo || !store.state) return;
    if (store.version !== this.drawnVersion) {
      this.drawPieces(store);
      this.drawVeil(store);
      this.drawOverlays();
      this.drawnVersion = store.version;
    }
    this.fadeVeil();
    this.drawMoving(store, now);
    this.drawParty(store, now);
    this.drawFocus(now);
    this.cacheBoard();
  }

  // ------------------------------------------------------------------ board
  private drawBoard(): void {
    const geo = this.geo!;
    const board = this.board!;
    this.boardLayer.cacheAsTexture(false);
    this.boardLayer.removeChildren().forEach((c) => c.destroy({ children: true }));
    const fishing = new Map(board.fishing.map((f) => [f.hex, f.token]));
    const land = board.hexes.filter((h) => h.land && h.terrain);

    // Sea: a faint grid, darker fishing grounds and a few waves.
    const sea = new Graphics();
    for (const h of known(board.hexes)) {
      if (h.land) continue;
      const c = geo.hex[h.id]!;
      const fish = fishing.has(h.id);
      sea.poly(this.hexPts(h.q, h.r, 0.97)).fill({ color: fish ? P.FISHING : P.SEA, alpha: fish ? 0.9 : 0.3 })
        .stroke({ width: 1, color: P.SEA_EDGE, alpha: fish ? 0.9 : 0.35 });
      drawWaves(sea, h.id, c.x * UNIT, c.y * UNIT, UNIT, P.WAVE, fish ? 0.35 : 0.22);
    }
    // Coast: shallow water, then a sandy beach, under every land hex.
    const coast = new Graphics();
    for (const h of land) coast.poly(this.hexPts(h.q, h.r, 1.3)).fill({ color: P.SHALLOWS, alpha: 0.55 });
    for (const h of land) coast.poly(this.hexPts(h.q, h.r, 1.12)).fill(P.SAND);
    for (const h of land) coast.poly(this.hexPts(h.q, h.r, 1.12)).stroke({ width: 1.5, color: P.SAND_EDGE, alpha: 0.6 });
    // Land: each hex with a darker rim, a lighter top and its details.
    const tiles = new Graphics();
    for (const h of land) {
      const terrain = h.terrain!;
      const c = geo.hex[h.id]!;
      tiles.poly(this.hexPts(h.q, h.r, 0.985)).fill(P.TERRAIN_EDGE[terrain]);
      tiles.poly(this.hexPts(h.q, h.r, 0.9)).fill(P.TERRAIN[terrain]);
      tiles.poly(this.hexPts(h.q, h.r, 0.9)).stroke({ width: 2, color: 0xffffff, alpha: 0.18 });
      drawTerrainDecor(tiles, terrain, h.id, c.x * UNIT, c.y * UNIT, UNIT);
    }
    this.boardLayer.addChild(sea, coast, tiles);

    for (const h of known(board.hexes)) {
      const token = h.land ? h.token : fishing.get(h.id) ?? null;
      const hidden = token === null && (fishing.has(h.id) || (h.land && h.terrain !== null && h.terrain !== "desert"));
      if (token) this.boardLayer.addChild(this.token(geo.hex[h.id]!, token, !h.land));
      else if (hidden) this.boardLayer.addChild(this.hiddenToken(geo.hex[h.id]!));
    }
    if (board.partial) this.boardLayer.addChild(this.clouds(board));
    for (const hb of board.harbors) this.boardLayer.addChild(this.harbor(hb.vertices, hb.ratio, hb.resource));
  }

  /** Under fog: cover the land the player has seen but does not see now with mist, so
   * only the field of vision shows what happens now (what stands under the mist is only
   * remembered). The edge is soft: puffs spill a little into the field of vision. A new
   * field of vision fades in over the old one, so the fog drifts as settlers walk.
   * Redrawn only when the sight changes. */
  private drawVeil(store: GameStore): void {
    const vis = store.state?.visibility;
    const board = store.board;
    const fog = !!board?.partial && !!vis && vis.map !== "open" && Array.isArray(vis.in_sight);
    const inSight = new Set(fog ? vis!.in_sight : []);
    const out = fog ? known(board!.hexes).filter((h) => !inSight.has(h.id)) : [];
    const key = `${vis?.map}|${out.map((h) => h.id).join(",")}`;
    if (key === this.veilKey) return;
    const first = this.veilKey === "" && this.veilLayer.children.length === 0;
    this.veilKey = key;
    const now = performance.now();
    for (const f of this.veilFades) f.c.alpha = this.fadeAlpha(f, now);
    // What is on screen now fades out from where it is.
    this.veilFades = this.veilLayer.children.map((c) => ({ c: c as Container, from: c.alpha, to: 0, t0: now }));
    const bank = new Container();
    const live = vis?.map === "live_fog";
    const thick = live ? VEIL_ALPHA_LIVE : VEIL_ALPHA;
    // Live fog: hexes deep in the mist (every neighbour out of sight too) get a big extra
    // puff, so nothing shows through there; hexes at the edge keep the small soft puffs.
    const outKeys = new Set(out.map((h) => `${h.q},${h.r}`));
    const knownKeys = new Set(out.length ? known(board!.hexes).map((h) => `${h.q},${h.r}`) : []);
    const deep = (q: number, r: number) =>
      HEX_DIRS.every(([dq, dr]) => outKeys.has(`${q + dq},${r + dr}`) || !knownKeys.has(`${q + dq},${r + dr}`));
    for (const h of out) {
      const c = hexCenter(h.q, h.r);
      if (live && deep(h.q, h.r)) bank.addChild(this.veilPuff(c.x, c.y, VEIL_DEEP_PUFF, 1));
      else if (live) {
        // At the edge of the field of vision: thick puffs pushed away from it, towards
        // each side that is not in sight, so the hex and its coast are covered too.
        for (const [dq, dr] of HEX_DIRS) {
          const k = `${h.q + dq},${h.r + dr}`;
          if (knownKeys.has(k) && !outKeys.has(k)) continue;
          const n = hexCenter(h.q + dq, h.r + dr);
          bank.addChild(this.veilPuff(c.x + (n.x - c.x) * 0.45, c.y + (n.y - c.y) * 0.45, VEIL_EDGE_PUFF, 1));
        }
      }
      bank.addChild(this.veilPuff(c.x, c.y, VEIL_PUFF, thick));
      for (let i = 0; i < VEIL_WISPS; i++) {
        // Smaller puffs towards the corners, jittered, so the bank of mist is uneven.
        const a = (Math.PI / 3) * (i * 2 + hexNoise(h.q, h.r, 11 + i));
        const d = 0.45 + 0.25 * hexNoise(h.q, h.r, 21 + i);
        bank.addChild(this.veilPuff(c.x + Math.cos(a) * d, c.y + Math.sin(a) * d, VEIL_WISP_PUFF, live ? 1 : VEIL_WISP_ALPHA));
      }
    }
    bank.alpha = first ? 1 : 0;
    this.veilLayer.addChild(bank);
    if (!first) this.veilFades.push({ c: bank, from: 0, to: 1, t0: now });
  }

  private veilPuff(x: number, y: number, size: number, alpha: number): Sprite {
    const s = new Sprite(puff());
    s.anchor.set(0.5);
    s.width = s.height = size * UNIT;
    s.position.set(x * UNIT, y * UNIT);
    s.tint = P.CLOUD;
    s.alpha = alpha;
    return s;
  }

  private fadeAlpha(f: { from: number; to: number; t0: number }, now: number): number {
    const k = Math.min(1, Math.max(0, (now - f.t0) / VEIL_FADE_MS));
    const e = k * k * (3 - 2 * k);   // ease in and out
    return f.from + (f.to - f.from) * e;
  }

  /** Step the fog's fades; banks that have cleared are dropped. */
  private fadeVeil(): void {
    if (!this.veilFades.length) return;
    const now = performance.now();
    this.veilFades = this.veilFades.filter((f) => {
      f.c.alpha = this.fadeAlpha(f, now);
      if (now - f.t0 < VEIL_FADE_MS) return true;
      if (f.to === 0) {
        this.veilLayer.removeChild(f.c);
        f.c.destroy({ children: true });
      }
      return false;
    });
  }

  /** Whether both ends of ``edge`` are on the board this player knows. */
  private knownEdge(edge: number): boolean {
    const e = this.board?.edges[edge];
    return !!e && !!this.geo?.vertex[e.v[0]] && !!this.geo?.vertex[e.v[1]];
  }

  private hexPts(q: number, r: number, k: number): number[] {
    const c = hexCenter(q, r);
    return hexCorners(q, r).flatMap((p) => [(c.x + (p.x - c.x) * k) * UNIT, (c.y + (p.y - c.y) * k) * UNIT]);
  }

  private token(c: Pt, value: number, fish: boolean): Container {
    const box = new Container();
    box.position.set(c.x * UNIT, c.y * UNIT);
    const red = value === 6 || value === 8;
    const g = new Graphics()
      .circle(UNIT * 0.02, UNIT * 0.035, UNIT * 0.3).fill({ color: P.SHADOW, alpha: 0.3 })
      .circle(0, 0, UNIT * 0.3).fill(P.TOKEN_BG).stroke({ width: 2, color: fish ? P.WAVE : P.TOKEN_RING })
      .circle(0, 0, UNIT * 0.25).stroke({ width: 1, color: P.TOKEN_RING, alpha: 0.5 });
    const label = new Text({ text: String(value), style: { fontFamily: "Georgia, 'Times New Roman', serif", fontSize: UNIT * 0.27,
      fontWeight: "700", fill: red ? P.TOKEN_RED : P.TOKEN_TEXT } });
    label.anchor.set(0.5, 0.62);
    const dots = new Graphics();
    const n = P.pips(value);
    for (let i = 0; i < n; i++) dots.circle((i - (n - 1) / 2) * UNIT * 0.07, UNIT * 0.15, UNIT * 0.025);
    dots.fill(red ? P.TOKEN_RED : P.TOKEN_TEXT);
    box.addChild(g, label, dots);
    if (fish) {
      // A little fish above the token marks a fishing ground.
      const y = -UNIT * 0.45;
      const fishMark = new Graphics()
        .ellipse(0, y, UNIT * 0.09, UNIT * 0.045)
        .poly([UNIT * 0.07, y, UNIT * 0.14, y - UNIT * 0.045, UNIT * 0.14, y + UNIT * 0.045])
        .fill(P.WAVE)
        .circle(-UNIT * 0.045, y - UNIT * 0.01, UNIT * 0.012).fill(P.SEA);
      box.addChild(fishMark);
    }
    return box;
  }

  /** A token whose number is hidden until a building stands next to its hex. */
  private hiddenToken(c: Pt): Container {
    const box = new Container();
    box.position.set(c.x * UNIT, c.y * UNIT);
    const g = new Graphics()
      .circle(0, 0, UNIT * 0.26).fill({ color: P.TOKEN_BG, alpha: 0.55 })
      .stroke({ width: 1.5, color: P.TOKEN_RING, alpha: 0.6 });
    const label = new Text({ text: "?", style: { fontFamily: "Georgia, 'Times New Roman', serif", fontSize: UNIT * 0.26,
      fontWeight: "700", fill: P.TOKEN_TEXT } });
    label.anchor.set(0.5, 0.55);
    label.alpha = 0.7;
    box.addChild(g, label);
    return box;
  }

  /** Mist over the hexes round the seen land: thin at the coast of what the player
   * knows and thicker further out, blurred so it reads as weather, not as tiles. A few
   * brighter wisps drift over it. */
  private clouds(board: BoardMsg): Container {
    const seen = new Set(known(board.hexes).map((h) => `${h.q},${h.r}`));
    const ring = new Map<string, [number, number, number]>();
    let frontier = known(board.hexes).map((h) => [h.q, h.r] as [number, number]);
    for (let depth = 1; depth <= CLOUD_RINGS; depth++) {
      const next: [number, number][] = [];
      for (const [q, r] of frontier) {
        for (const [dq, dr] of HEX_DIRS) {
          const key = `${q + dq},${r + dr}`;
          if (seen.has(key) || ring.has(key)) continue;
          ring.set(key, [q + dq, r + dr, depth]);
          next.push([q + dq, r + dr]);
        }
      }
      frontier = next;
    }
    const box = new Container();
    const wisps: Sprite[] = [];
    for (const [q, r, depth] of ring.values()) {
      const c = hexCenter(q, r);
      const s = new Sprite(puff());
      s.anchor.set(0.5);
      s.width = s.height = MIST_PUFF * UNIT;
      // A little jitter so the edge of the mist is not a perfect honeycomb.
      s.position.set((c.x + (hexNoise(q, r, 5) - 0.5) * 0.3) * UNIT, (c.y + (hexNoise(q, r, 6) - 0.5) * 0.3) * UNIT);
      s.tint = P.CLOUD;
      s.alpha = MIST_ALPHA[depth - 1]!;
      box.addChild(s);
      if (depth > 1 && hexNoise(q, r, 1) < 0.4) {
        // A brighter, elongated wisp drifting over the mist.
        const w = new Sprite(puff());
        w.anchor.set(0.5);
        w.width = (1.1 + hexNoise(q, r, 4) * 0.9) * UNIT;
        w.height = w.width * 0.38;
        w.position.set((c.x + (hexNoise(q, r, 2) - 0.5) * 0.8) * UNIT, (c.y + (hexNoise(q, r, 3) - 0.5) * 0.6) * UNIT);
        w.tint = P.CLOUD_LIGHT;
        w.alpha = 0.6;
        wisps.push(w);
      }
    }
    for (const w of wisps) box.addChild(w);
    return box;
  }

  private harbor(vertices: number[], ratio: number, resource: Resource | null): Container {
    const geo = this.geo!;
    const a = geo.vertex[vertices[0]!]!;
    const b = geo.vertex[vertices[1]!]!;
    const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    // Push the medallion out to sea: away from the centre of the land hexes next to the edge.
    const out = this.seaward(mid);
    const pos = { x: mid.x + out.x * 0.55, y: mid.y + out.y * 0.55 };
    const px = (p: Pt) => ({ x: p.x * UNIT, y: p.y * UNIT });
    return drawHarbor(px(a), px(b), px(pos), ratio, resource, UNIT);
  }

  private seaward(p: Pt): Pt {
    const geo = this.geo!;
    let sx = 0;
    let sy = 0;
    for (const h of known(this.board!.hexes)) {
      if (!h.land) continue;
      const c = geo.hex[h.id]!;
      const d2 = (c.x - p.x) ** 2 + (c.y - p.y) ** 2;
      if (d2 < 1.2) {
        sx += p.x - c.x;
        sy += p.y - c.y;
      }
    }
    const len = Math.hypot(sx, sy) || 1;
    return { x: sx / len, y: sy / len };
  }

  /** The board never changes during a game, so it is drawn once into a texture and
   * re-cached only when the zoom moves far enough to make it look soft. Drawing all
   * the sea, beaches and details every frame is too slow on weak phones. */
  private cacheBoard(): void {
    const b = this.boardLayer.getLocalBounds();
    const side = Math.max(b.width, b.height, 1);
    const want = this.world.scale.x * this.app.renderer.resolution;
    // Steps of √2 so small zooms don't re-cache; never larger than the texture limit.
    const step = Math.SQRT2 ** Math.ceil(Math.log(Math.max(want, 0.25)) / Math.log(Math.SQRT2));
    const res = Math.min(step, this.maxCachePx() / side);
    if (Math.abs(res - this.cacheRes) < 1e-6) return;
    this.cacheRes = res;
    this.boardLayer.cacheAsTexture(false);
    this.boardLayer.cacheAsTexture({ resolution: res, antialias: !this.coarse });
  }

  /** The cache limit for this device, never above what its GPU can hold in one texture. */
  private maxCachePx(): number {
    const limit = this.coarse ? MAX_CACHE_PX_PHONE : MAX_CACHE_PX;
    const gl = (this.app.renderer as { gl?: WebGLRenderingContext }).gl;
    const gpu = gl && !gl.isContextLost() ? Number(gl.getParameter(gl.MAX_TEXTURE_SIZE)) : 0;
    return gpu > 0 ? Math.min(limit, gpu) : limit;
  }

  // ------------------------------------------------------------------ pieces
  private drawPieces(store: GameStore): void {
    const geo = this.geo!;
    const s = store.state!;
    const g = this.piecesLayer.clear();
    for (const route of s.routes ?? []) this.route(g, route.edge, P.playerColour(store.colourOf(route.seat)), 1);
    for (const road of s.roads) this.road(g, road.edge, P.playerColour(store.colourOf(road.seat)), 1);
    for (const c of s.constructions) {
      if (c.kind === "road") this.road(g, c.target, P.playerColour(store.colourOf(c.seat)), 0.35);
      if (c.kind === "route") this.route(g, c.target, P.playerColour(store.colourOf(c.seat)), 0.35);
    }
    const walls = new Set(s.conflict?.walls ?? []);
    for (const b of s.buildings) {
      const p = geo.vertex[b.vertex];
      if (!p) continue;
      if (walls.has(b.vertex)) drawWall(g, p.x * UNIT, p.y * UNIT);
      this.building(g, p, b.kind, P.playerColour(store.colourOf(b.seat)), 1, agePlayer(s, b.seat).age);
    }
    for (const c of s.constructions) {
      const p = geo.vertex[c.target];
      if (c.kind === "boat") {
        if (p) drawBoat(g, p.x * UNIT, p.y * UNIT, UNIT, { colour: P.playerColour(store.colourOf(c.seat)),
                                                         age: agePlayer(s, c.seat).age, alpha: 0.35, facing: 1 });
      }
      else if (c.kind !== "road" && c.kind !== "route" && p) this.building(g, p, c.kind, P.playerColour(store.colourOf(c.seat)), 0.35);
    }
    this.buildPiles(store);
    const r = this.robberLayer.clear();
    if (s.robber !== null && geo.hex[s.robber]) {
      const c = geo.hex[s.robber]!;
      // Beside the number, covering part of its token.
      const x = c.x * UNIT + UNIT * 0.2;
      const y = c.y * UNIT + UNIT * 0.04;
      this.raider(r, x, y);
    }
  }

  /** Party mode: one star per pile of cards, on its hex; confetti for piles just grabbed. */
  private buildPiles(store: GameStore): void {
    const old = new Map([...this.piles].map(([id, p]) => [id, { x: p.x, y: p.y }]));
    for (const { sprite } of this.piles.values()) sprite.box.destroy({ children: true });
    this.piles.clear();
    this.partyLayer.removeChildren();
    const geo = this.geo!;
    const seat = store.seat;
    const life = this.pileLife(store);
    const live = store.state?.party?.piles ?? {};
    // Piles sharing a hex (cards that do not pile up) spread around its centre, oldest on top.
    const byHex = new Map<number, string[]>();
    for (const [id, pile] of Object.entries(live)) byHex.set(pile.hex, [...(byHex.get(pile.hex) ?? []), id]);
    for (const ids of byHex.values()) ids.sort((a, b) => Number(b) - Number(a));
    for (const [id, pile] of Object.entries(live).sort(([a], [b]) => Number(b) - Number(a))) {
      const c = geo.hex[pile.hex];
      if (!c) continue;
      const mine = seat !== null && seat !== undefined && (pile.stake[String(seat)] ?? 0) > 0;
      const sprite = drawPile(pile, UNIT, mine, (pile.hex * 2.39) % (Math.PI * 2));
      const ids = byHex.get(pile.hex)!;
      const off = stackOffset(ids.indexOf(id), ids.length);
      this.partyLayer.addChild(sprite.box);
      if (!this.pileBorn.has(id)) this.pileBorn.set(id, Math.min(this.lastNow, pile.expires_at - life));
      this.piles.set(id, { sprite, cx: c.x * UNIT, cy: c.y * UNIT, dx: off.dx, dy: off.dy, x: c.x * UNIT, y: c.y * UNIT,
        expires: pile.expires_at, born: this.pileBorn.get(id)! });
    }
    for (const id of [...this.pileBorn.keys()]) if (!(id in live)) this.pileBorn.delete(id);
    if (store.lastEvents === this.burstBatch) return;
    this.burstBatch = store.lastEvents;
    for (const ev of store.lastEvents) {
      if (ev.k !== "party_taken") continue;
      const at = old.get(String(ev.token)) ?? this.piles.get(String(ev.token));
      if (!at) continue;
      const colour = P.playerColour(store.colourOf(Number(ev.seat)));
      const spark = P.RESOURCE[String(ev.resource) as keyof typeof P.RESOURCE] ?? 0xffffff;
      const burst = new ConfettiBurst(at.x, at.y, this.lastNow, UNIT * PILE_R, colour, Number(ev.cards), spark);
      this.bursts.push(burst);
      this.partyLayer.parent?.addChild(burst.label);
    }
  }

  private pileLife(store: GameStore): number {
    return Number((store.settings as { party?: { token_ms?: number } } | null)?.party?.token_ms ?? 5000);
  }

  /** The pile's scale on this frame: at least PILE_MIN_PX on screen. */
  private pileScale(): number {
    return Math.max(1, PILE_MIN_PX / (UNIT * PILE_R * this.world.scale.x));
  }

  private drawParty(store: GameStore, now: number): void {
    const k = this.pileScale();
    for (const p of this.piles.values()) {
      // The spread grows with the pile's on-screen size, so zoomed-out piles do not overlap.
      p.x = p.cx + p.dx * UNIT * PILE_R * k;
      p.y = p.cy + p.dy * UNIT * PILE_R * k;
      p.sprite.box.position.set(p.x, p.y);
      animatePile(p.sprite, now, p.born, k);
    }
    const b = this.partyBursts.clear();
    this.bursts = this.bursts.filter((burst) => {
      const alive = burst.draw(b, now, UNIT * PILE_R * k);
      if (!alive) burst.label.destroy();
      return alive;
    });
  }

  /** Party mode: the pile under a screen point (its star, widened by ``slopPx``). */
  pickPile(sx: number, sy: number, slopPx = 0): number | null {
    const k = this.pileScale() * this.world.scale.x;
    let best: { id: number; d2: number } | null = null;
    for (const [id, p] of this.piles) {
      const at = this.world.toGlobal({ x: p.x, y: p.y });
      const r = UNIT * PILE_R * 1.25 * k + slopPx;
      const d2 = (at.x - sx) ** 2 + (at.y - sy) ** 2;
      if (d2 <= r * r && (!best || d2 < best.d2)) best = { id: Number(id), d2 };
    }
    return best ? best.id : null;
  }

  /** The raider: a cloaked bandit with a scarf over the face, a stolen sack and a knife. */
  private raider(r: Graphics, x: number, y: number): void {
    const u = UNIT;
    r.ellipse(x + u * 0.02, y + u * 0.2, u * 0.15, u * 0.05).fill({ color: P.SHADOW, alpha: 0.45 });
    // The stolen sack behind the left shoulder.
    r.ellipse(x - u * 0.1, y - u * 0.06, u * 0.075, u * 0.085).fill(P.RAIDER_SACK).stroke({ width: 1, color: P.RAIDER_LEATHER });
    r.moveTo(x - u * 0.13, y - u * 0.12).lineTo(x - u * 0.07, y).stroke({ width: 1, color: P.RAIDER_LEATHER });
    // Cloak, with a few folds and a lit edge.
    r.poly([x - u * 0.12, y + u * 0.2, x - u * 0.075, y - u * 0.03, x - u * 0.055, y - u * 0.1,
      x + u * 0.055, y - u * 0.1, x + u * 0.075, y - u * 0.03, x + u * 0.12, y + u * 0.2])
      .fill(P.RAIDER_CLOAK).stroke({ width: 1.5, color: P.RAIDER_OUTLINE, join: "round" });
    for (const [a, b, c, d] of [[-0.04, 0, -0.06, 0.19], [0, 0.02, 0, 0.19], [0.04, 0, 0.06, 0.19]] as const) {
      r.moveTo(x + u * a, y + u * b).lineTo(x + u * c, y + u * d).stroke({ width: 0.8, color: 0x000000, alpha: 0.55 });
    }
    r.moveTo(x - u * 0.065, y - u * 0.02).lineTo(x - u * 0.1, y + u * 0.18).stroke({ width: 0.8, color: 0xffffff, alpha: 0.12 });
    // Belt and knife.
    r.poly([x - u * 0.085, y + u * 0.06, x + u * 0.085, y + u * 0.06, x + u * 0.088, y + u * 0.08, x - u * 0.088, y + u * 0.08])
      .fill(P.RAIDER_LEATHER);
    r.poly([x + u * 0.04, y + u * 0.07, x + u * 0.05, y + u * 0.07, x + u * 0.055, y + u * 0.15, x + u * 0.045, y + u * 0.16])
      .fill(P.RAIDER_BLADE).stroke({ width: 0.5, color: P.RAIDER_BLADE_EDGE });
    r.rect(x + u * 0.035, y + u * 0.065, u * 0.025, u * 0.01).fill(P.RAIDER_LEATHER);
    // Hood, face, scarf, and eyes under frowning brows.
    r.circle(x, y - u * 0.13, u * 0.065).fill(P.RAIDER_HOOD).stroke({ width: 1.2, color: P.RAIDER_OUTLINE });
    r.ellipse(x, y - u * 0.125, u * 0.04, u * 0.042).fill(P.RAIDER_SKIN);
    r.poly([x - u * 0.045, y - u * 0.12, x + u * 0.045, y - u * 0.12, x + u * 0.04, y - u * 0.085, x - u * 0.04, y - u * 0.085])
      .fill(P.RAIDER_SCARF);
    for (const s of [-1, 1]) {
      r.ellipse(x + s * u * 0.016, y - u * 0.138, u * 0.009, u * 0.006).fill(P.RAIDER_EYES);
      r.poly([x + s * u * 0.03, y - u * 0.152, x + s * u * 0.005, y - u * 0.146, x + s * u * 0.005, y - u * 0.142,
        x + s * u * 0.03, y - u * 0.147]).fill(P.RAIDER_EYES);
    }
  }

  private road(g: Graphics, edge: number, colour: number, alpha: number): void {
    if (!this.knownEdge(edge)) return;
    const [a, b] = this.geo!.edgeEnds(edge);
    const t = ROAD_INSET;
    const a2 = { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
    const b2 = { x: b.x + (a.x - b.x) * t, y: b.y + (a.y - b.y) * t };
    const line = (dx: number, dy: number) => g.moveTo(a2.x * UNIT + dx, a2.y * UNIT + dy).lineTo(b2.x * UNIT + dx, b2.y * UNIT + dy);
    line(1.5, 2.5).stroke({ width: 10, color: P.SHADOW, alpha: 0.3 * alpha, cap: "round" });
    line(0, 0).stroke({ width: 10, color: P.OUTLINE, alpha, cap: "round" });
    line(0, 0).stroke({ width: 7, color: colour, alpha, cap: "round" });
    line(0, -1.5).stroke({ width: 2, color: 0xffffff, alpha: 0.3 * alpha, cap: "round" });
  }

  /** A sea route: a light-blue sea lane, with the owner's colour only on one small buoy
   * (Emerson, Dec 9, 2026), so it never passes for a road even along the coast. */
  private route(g: Graphics, edge: number, colour: number, alpha: number): void {
    if (!this.knownEdge(edge)) return;
    const [a, b] = this.roadEnds(edge);
    const line = () => g.moveTo(a.x, a.y).lineTo(b.x, b.y);
    line().stroke({ width: 10, color: P.ROUTE_EDGE, alpha: 0.55 * alpha, cap: "round" });
    line().stroke({ width: 7, color: P.ROUTE_WATER, alpha, cap: "round" });
    line().stroke({ width: 2, color: 0xffffff, alpha: 0.45 * alpha, cap: "round" });
    // the owner: one small buoy in the middle
    const m = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
    g.circle(m.x, m.y, 3).fill({ color: colour, alpha }).stroke({ width: 1, color: 0xffffff, alpha: 0.8 * alpha });
  }

  private building(g: Graphics, p: Pt, kind: string, colour: number, alpha: number, age = 1): void {
    drawBuilding(g, kind, p.x * UNIT, p.y * UNIT, UNIT, colour, alpha, age);
  }

  /** Build mode candidates: dashed roads and dashed rings in the player's colour, all
   * the same width, over a dark outline so they show on every terrain. */
  private drawOverlays(): void {
    const geo = this.geo!;
    const g = this.overlayLayer.clear();
    const colour = P.playerColour(this.overlays.colour ?? "");
    // A pale halo keeps candidates apart from built roads (which have a dark outline);
    // light player colours get a dark one instead so they still show.
    const halo = isLight(colour) ? P.OUTLINE : 0xffffff;
    for (const e of this.overlays.edges ?? []) {
      if (e === this.overlays.focusEdge || !this.knownEdge(e)) continue;
      const [a, b] = this.roadEnds(e);
      dashedLine(g, a, b, UNIT * DASH, UNIT * GAP);
    }
    g.stroke({ width: CAND_W + 4, color: halo, alpha: 0.85, cap: "round" });
    for (const e of this.overlays.edges ?? []) {
      if (e === this.overlays.focusEdge || !this.knownEdge(e)) continue;
      const [a, b] = this.roadEnds(e);
      dashedLine(g, a, b, UNIT * DASH, UNIT * GAP);
    }
    g.stroke({ width: CAND_W, color: colour, cap: "round" });
    for (const v of this.overlays.vertices ?? []) {
      if (v === this.overlays.focusVertex) continue;
      const p = geo.vertex[v];
      if (!p) continue;
      g.circle(p.x * UNIT, p.y * UNIT, UNIT * 0.13).fill({ color: 0xffffff, alpha: 0.3 });
      dashedRing(g, p.x * UNIT, p.y * UNIT, UNIT * 0.13, RING_DASHES);
      g.stroke({ width: CAND_W + 4, color: halo, alpha: 0.85, cap: "round" });
      dashedRing(g, p.x * UNIT, p.y * UNIT, UNIT * 0.13, RING_DASHES);
      g.stroke({ width: CAND_W, color: colour, cap: "round" });
    }
    for (const h of this.overlays.guardedHexes ?? []) {
      const p = geo.hex[h];
      if (p) drawShield(g, p.x * UNIT, p.y * UNIT - UNIT * 0.3, UNIT * 0.14);
    }
    for (const h of this.overlays.hexes ?? []) {
      if (h === this.overlays.focusHex) continue;
      const p = geo.hex[h];
      if (!p) continue;
      dashedRing(g, p.x * UNIT, p.y * UNIT, UNIT * 0.42, 14);
      g.stroke({ width: CAND_W + 4, color: halo, alpha: 0.85, cap: "round" });
      dashedRing(g, p.x * UNIT, p.y * UNIT, UNIT * 0.42, 14);
      g.stroke({ width: CAND_W, color: P.HIGHLIGHT, cap: "round" });
    }
  }

  /** A road's drawn ends: the edge pulled in a little at both vertices. */
  private roadEnds(edge: number): [Pt, Pt] {
    const [a, b] = this.geo!.edgeEnds(edge);
    const t = ROAD_INSET;
    return [
      { x: (a.x + (b.x - a.x) * t) * UNIT, y: (a.y + (b.y - a.y) * t) * UNIT },
      { x: (b.x + (a.x - b.x) * t) * UNIT, y: (b.y + (a.y - b.y) * t) * UNIT },
    ];
  }

  /** The candidate about to be chosen: a pulsing glow and a see-through preview of the
   * piece itself (redrawn every frame, it is only a few shapes). */
  /** Story mode: the corners of the current objective glow, each under a bobbing arrow. */
  private drawTargets(g: Graphics, pulse: number): void {
    for (const v of missionTargets(this.store?.state)) {
      const p = this.geo!.vertex[v];
      if (!p) continue;
      const x = p.x * UNIT;
      const y = p.y * UNIT;
      g.circle(x, y, UNIT * (0.2 + 0.1 * pulse)).fill({ color: P.HIGHLIGHT, alpha: 0.4 - 0.25 * pulse })
        .stroke({ width: 5, color: P.HIGHLIGHT, alpha: 0.95 });
      const tip = y - UNIT * (0.34 + 0.08 * pulse);
      const w = UNIT * 0.16;
      g.poly([x, tip, x - w, tip - w * 1.3, x + w, tip - w * 1.3]).fill(P.HIGHLIGHT).stroke({ width: 3, color: P.OUTLINE, alignment: 0 });
    }
  }

  private drawFocus(now: number): void {
    const geo = this.geo!;
    const g = this.focusLayer.clear();
    const o = this.overlays;
    const colour = P.playerColour(o.colour ?? "");
    const pulse = 0.5 + 0.5 * Math.sin((now % PULSE_MS) / PULSE_MS * Math.PI * 2);
    this.drawTargets(g, pulse);
    const fe = o.focusEdge;
    if (fe != null && geo.edgeMid[fe]) {
      // Still dashed and see-through: a choice, not a built road (those are solid).
      const [a, b] = this.roadEnds(fe);
      g.moveTo(a.x, a.y).lineTo(b.x, b.y)
        .stroke({ width: 20 + 6 * pulse, color: P.HIGHLIGHT, alpha: 0.25 + 0.3 * pulse, cap: "round" });
      const halo = isLight(colour) ? P.OUTLINE : 0xffffff;
      dashedLine(g, a, b, UNIT * DASH * 1.4, UNIT * GAP);
      g.stroke({ width: CAND_W + 7, color: halo, alpha: 0.9, cap: "round" });
      dashedLine(g, a, b, UNIT * DASH * 1.4, UNIT * GAP);
      g.stroke({ width: CAND_W + 3, color: colour, alpha: 0.85, cap: "round" });
    }
    const fv = o.focusVertex;
    const fp = fv == null ? undefined : geo.vertex[fv];
    if (fp) {
      const x = fp.x * UNIT;
      const y = fp.y * UNIT;
      const r = UNIT * (0.24 + 0.05 * pulse);
      g.circle(x, y, r).fill({ color: P.HIGHLIGHT, alpha: 0.2 + 0.2 * pulse }).stroke({ width: 7, color: P.OUTLINE, alpha: 0.6 });
      g.circle(x, y, r).stroke({ width: 4, color: P.HIGHLIGHT });
      // A fishing boat previews as a boat, never as a building (drawBuilding draws any
      // other kind as a megacity).
      if (o.focusKind === "boat") drawBoat(g, x, y, UNIT, { colour, age: 1, alpha: GHOST_ALPHA, facing: 1 });
      else drawBuilding(g, o.focusKind ?? "settlement", x, y, UNIT, colour, GHOST_ALPHA);
    }
    const fh = o.focusHex;
    const hp = fh == null ? undefined : geo.hex[fh];
    if (hp) {
      const r = UNIT * (0.46 + 0.05 * pulse);
      g.circle(hp.x * UNIT, hp.y * UNIT, r).fill({ color: P.HIGHLIGHT, alpha: 0.18 + 0.15 * pulse })
        .stroke({ width: 8, color: P.OUTLINE, alpha: 0.6 });
      g.circle(hp.x * UNIT, hp.y * UNIT, r).stroke({ width: 5, color: P.HIGHLIGHT });
    }
  }

  // ------------------------------------------------------------------ per frame
  private drawMoving(store: GameStore, now: number): void {
    const geo = this.geo!;
    const s = store.state!;
    const prog = this.progressLayer.clear();
    for (const c of s.constructions) {
      const p = c.kind === "road" || c.kind === "route" ? geo.edgeMid[c.target] : geo.vertex[c.target];
      if (!p) continue;
      const w = UNIT * 0.5;
      const x = p.x * UNIT - w / 2;
      const y = p.y * UNIT + UNIT * 0.22;
      prog.roundRect(x - 1.5, y - 1.5, w + 3, 9, 4.5).fill({ color: P.OUTLINE, alpha: 0.85 })
        .roundRect(x, y, Math.max(6, w * constructionProgress(c, now)), 6, 3).fill(P.playerColour(store.colourOf(c.seat)));
    }
    const war = conflictLife(store.settings);
    const walled = new Set(s.conflict?.walls ?? []);
    for (const [key, hp] of Object.entries(s.conflict?.hp ?? {})) {
      if (key.startsWith("u")) continue;
      const [kind, id] = key.split(":");
      if (kind === "bld") {
        const b = s.buildings.find((x) => x.vertex === Number(id));
        const p = geo.vertex[Number(id)];
        const full = b ? buildingLife(war, b.kind, walled.has(b.vertex)) : 0;
        if (p && b && hp < full) lifeBar(prog, p.x * UNIT, p.y * UNIT - UNIT * 0.42, UNIT * 0.5, hp / full);
        continue;
      }
      const full = kind === "route" ? war.route : war.road;
      const p = geo.edgeMid[Number(id)];
      if (p && hp < full) lifeBar(prog, p.x * UNIT, p.y * UNIT - UNIT * 0.12, UNIT * 0.4, hp / full);
    }
    this.drawWarnings(prog, store, now);
    const g = this.settlerLayer.clear();
    this.drawBoats(g, store, now);
    const numbers = ownGatherNumbers(store.settings, s, store.seat);
    const labelled = new Set<number>();
    for (const settler of s.settlers) {
      if (settler.boat != null) continue;          // drawn on its boat's deck
      const p = settlerPosition(geo, settler, now);
      if (!p) continue;

      const colour = P.playerColour(store.colourOf(settler.seat));
      const selected = this.overlays.selectedSettlers?.includes(settler.id) ?? false;
      if (settler.sheltered) {
        // Inside its building: a small token at the roof's corner (no numbers: it does not work there).
        const i = s.settlers.filter((o) => o.sheltered && o.vertex === settler.vertex && o.id < settler.id).length;
        const sx = p.x * UNIT + UNIT * (0.2 + 0.13 * i);
        const sy = p.y * UNIT - UNIT * 0.24;
        g.circle(sx, sy, UNIT * 0.075).fill(colour).stroke({ width: selected ? 3 : 1.5, color: selected ? P.HIGHLIGHT : P.OUTLINE });
        g.circle(sx, sy - UNIT * 0.02, UNIT * 0.022).fill(P.OUTLINE);
        continue;
      }
      const x = p.x * UNIT;
      const y = p.y * UNIT;
      if (selected) {
        // A pulsing gold ring and a little marker above: easy to spot among other tokens.
        const pulse = 0.5 + 0.5 * Math.sin((now % PULSE_MS) / PULSE_MS * Math.PI * 2);
        const r = UNIT * (0.25 + 0.03 * pulse);
        g.circle(x, y, r).fill({ color: P.HIGHLIGHT, alpha: 0.2 + 0.15 * pulse }).stroke({ width: 6, color: P.OUTLINE, alpha: 0.5 });
        g.circle(x, y, r).stroke({ width: 3, color: P.HIGHLIGHT });
        const my = y - UNIT * (0.36 + 0.04 * pulse);
        g.poly([x - UNIT * 0.08, my - UNIT * 0.07, x + UNIT * 0.08, my - UNIT * 0.07, x, my + UNIT * 0.03])
          .fill(P.HIGHLIGHT).stroke({ width: 2, color: P.OUTLINE, join: "round" });
      }
      g.ellipse(x + 2, y + UNIT * 0.14, UNIT * 0.15, UNIT * 0.05).fill({ color: P.SHADOW, alpha: 0.4 });
      g.circle(x, y, UNIT * 0.16).fill(colour).stroke({ width: selected ? 4 : 2, color: selected ? P.HIGHLIGHT : P.OUTLINE });
      g.circle(x - UNIT * 0.05, y - UNIT * 0.06, UNIT * 0.05).fill({ color: 0xffffff, alpha: 0.35 });
      if (settler.soldier) {
        // A soldier: a helmet and a spear across the token.
        g.moveTo(x - UNIT * 0.1, y + UNIT * 0.11).lineTo(x + UNIT * 0.12, y - UNIT * 0.13).stroke({ width: 3, color: P.OUTLINE });
        g.poly([x + UNIT * 0.12, y - UNIT * 0.19, x + UNIT * 0.15, y - UNIT * 0.1, x + UNIT * 0.07, y - UNIT * 0.12]).fill(P.OUTLINE);
        g.arc(x - UNIT * 0.02, y, UNIT * 0.08, Math.PI, 0).fill(P.OUTLINE);
        g.rect(x - UNIT * 0.11, y - UNIT * 0.005, UNIT * 0.18, UNIT * 0.03).fill(P.OUTLINE);
      } else {
        // A tiny figure on the token: head and shoulders.
        g.circle(x, y - UNIT * 0.05, UNIT * 0.045).fill(P.OUTLINE);
        g.ellipse(x, y + UNIT * 0.05, UNIT * 0.075, UNIT * 0.045).fill(P.OUTLINE);
      }
      const hp = s.conflict?.hp?.[`u${settler.id}`];
      const full = settler.soldier ? war.soldier : war.settler;
      if (hp !== undefined && hp < full) lifeBar(g, x, y - UNIT * 0.26, UNIT * 0.34, hp / full);
      const training = s.conflict?.training?.[String(settler.id)];
      if (training && war.trainMs > 0) {
        const share = Math.min(1, Math.max(0, 1 - (training.done - now) / war.trainMs));
        lifeBar(g, x, y + UNIT * 0.24, UNIT * 0.34, share, P.HIGHLIGHT);
      }
      if (settler.path.length) {
        let prev = settler.step ? geo.vertex[settler.step.to_v] ?? p : p;
        for (const v of settler.path) {
          const q = geo.vertex[v];
          if (!q) break;
          g.moveTo(prev.x * UNIT, prev.y * UNIT).lineTo(q.x * UNIT, q.y * UNIT);
          prev = q;
        }
        g.stroke({ width: 2, color: colour, alpha: 0.7 });
      }
      const nums = numbers.get(settler.id);
      if (nums) {
        labelled.add(settler.id);
        this.gatherLabel(g, settler.id, nums, x, y);
      }
    }
    for (const [id, text] of this.settlerLabelText) {
      if (labelled.has(id)) continue;
      text.destroy();
      this.settlerLabelText.delete(id);
    }
  }

  /** Fishing boats where they sail now, with the settlers aboard on deck; the selected
   * one gets a gold ring and its course. Bows face the way the boat last sailed. */
  private drawBoats(g: Graphics, store: GameStore, now: number): void {
    const geo = this.geo!;
    const s = store.state!;
    const pulse = 0.5 + 0.5 * Math.sin((now % PULSE_MS) / PULSE_MS * Math.PI * 2);
    for (const b of s.boats ?? []) {
      const p = settlerPosition(geo, b, now);
      if (!p) continue;
      const colour = P.playerColour(store.colourOf(b.seat));
      const x = p.x * UNIT;
      const y = p.y * UNIT;
      if (b.step) {
        const a = geo.vertex[b.step.from_v];
        const c = geo.vertex[b.step.to_v];
        if (a && c && Math.abs(c.x - a.x) > 1e-6) this.boatFacing.set(b.id, c.x > a.x ? 1 : -1);
      }
      const selected = this.overlays.selectedBoat === b.id;
      if (selected) {
        const r = UNIT * (0.3 + 0.03 * pulse);
        g.circle(x, y, r).fill({ color: P.HIGHLIGHT, alpha: 0.18 + 0.15 * pulse }).stroke({ width: 6, color: P.OUTLINE, alpha: 0.5 });
        g.circle(x, y, r).stroke({ width: 3, color: P.HIGHLIGHT });
        this.course(g, geo, b, p, colour);
      }
      const passengers = s.settlers.filter((x) => x.boat === b.id).map((x) => P.playerColour(store.colourOf(x.seat)));
      drawBoat(g, x, y, UNIT, { colour, age: agePlayer(s, b.seat).age, alpha: 1,
                                facing: this.boatFacing.get(b.id) ?? 1, passengers });
    }
  }

  /** A dashed line along the corners a boat still sails to. */
  private course(g: Graphics, geo: BoardGeometry, b: BoatView, at: Pt, colour: number): void {
    const stops = [...(b.step ? [b.step.to_v] : []), ...b.path];
    let prev = at;
    for (const v of stops) {
      const q = geo.vertex[v];
      if (!q) break;
      dashedLine(g, { x: prev.x * UNIT, y: prev.y * UNIT }, { x: q.x * UNIT, y: q.y * UNIT }, UNIT * 0.08, UNIT * 0.06);
      prev = q;
    }
    g.stroke({ width: 2.5, color: colour, alpha: 0.85, cap: "round" });
  }

  /** War: over each piece an attack on the viewer (or by the viewer) is coming to, a red
   * pill with the seconds until the first soldier arrives ("!" once it is there). */
  private drawWarnings(g: Graphics, store: GameStore, now: number): void {
    const geo = this.geo!;
    const me = store.seat;
    const shown = new Set<string>();
    for (const w of store.state!.conflict?.warnings ?? []) {
      if (me === null || (w.seat !== me && w.by !== me) || now > w.arrive + WARNING_HOLD_MS) continue;
      const edge = w.kind === "road" || w.kind === "route";
      const p = edge ? geo.edgeMid[w.target] : geo.vertex[w.target];
      if (!p) continue;
      const key = `${w.kind}:${w.target}`;
      shown.add(key);
      const left = Math.ceil((w.arrive - now) / 1000);
      const value = left > 0 ? `⚔ ${left}s` : "⚔ !";
      let text = this.warningText.get(key);
      if (!text) {
        text = new Text({ text: value, style: { fontFamily: "system-ui, sans-serif", fontSize: UNIT * 0.2,
                                               fontWeight: "bold", fill: 0xffffff } });
        text.anchor.set(0.5);
        this.warningLabels.addChild(text);
        this.warningText.set(key, text);
      } else if (text.text !== value) text.text = value;
      const x = p.x * UNIT;
      const y = p.y * UNIT - UNIT * (edge ? 0.3 : 0.6);
      const width = Math.max(UNIT * 0.4, text.width + UNIT * 0.14);
      g.roundRect(x - width / 2, y - UNIT * 0.12, width, UNIT * 0.24, UNIT * 0.12).fill({ color: 0xc0392b, alpha: 0.95 })
        .stroke({ width: 2, color: P.OUTLINE });
      text.position.set(x, y);
    }
    for (const [key, text] of this.warningText) {
      if (shown.has(key)) continue;
      text.destroy();
      this.warningText.delete(key);
    }
  }

  /** A small pill under a settler with the numbers it gathers on (e.g. "2·12"). */
  private gatherLabel(g: Graphics, id: number, nums: number[], x: number, y: number): void {
    const value = nums.join("·");
    let text = this.settlerLabelText.get(id);
    if (!text || text.text !== value) {
      text?.destroy();
      text = new Text({ text: value, style: { fontFamily: "Georgia, 'Times New Roman', serif", fontSize: UNIT * 0.2,
                                             fontWeight: "bold", fill: P.OUTLINE } });
      text.anchor.set(0.5);
      this.settlerLabels.addChild(text);
      this.settlerLabelText.set(id, text);
    }
    const ly = y + UNIT * 0.4;
    const w = Math.max(UNIT * 0.24, text.width + UNIT * 0.1);
    g.roundRect(x - w / 2, ly - UNIT * 0.11, w, UNIT * 0.22, UNIT * 0.11).fill({ color: 0xfff6dc, alpha: 0.92 })
      .stroke({ width: 1.5, color: P.OUTLINE });
    text.position.set(x, ly);
  }

  // ------------------------------------------------------------------ camera
  /** Phones resize the page all the time (address bar, keyboard, rotation): keep the
   * point at the centre of the screen where it was instead of refitting the island. */
  private keepCentreOnResize(el: HTMLElement): void {
    if (typeof ResizeObserver !== "function") return;
    let w = this.app.screen.width;
    let h = this.app.screen.height;
    this.resizeObserver = new ResizeObserver(() => {
      this.app.resize();
      const nw = this.app.screen.width;
      const nh = this.app.screen.height;
      if (nw === w && nh === h) return;
      // A turned phone gets the whole island again; other resizes keep the camera where it was.
      if (w > 0 && h > 0 && (nw > nh) !== (w > h)) this.fit();
      else this.panBy((nw - w) / 2, (nh - h) / 2);
      w = nw;
      h = nh;
    });
    this.resizeObserver.observe(el);
  }

  setFitInsets(fn: () => Insets): void {
    this.fitInsets = fn;
  }

  /** What the last fit framed. */
  private fitTarget: FitTarget = "all";

  private manyIslands(): boolean {
    return !!this.board && landIslands(this.board).length > 1;
  }

  nextFit(): FitTarget | null {
    if (!this.manyIslands()) return null;
    return this.fitTarget === "all" ? "home" : "all";
  }

  toggleFit(): FitTarget {
    const next = this.nextFit() ?? "all";
    this.fit(next);
    return next;
  }

  fit(target: FitTarget = "all"): void {
    if (!this.geo) return;
    this.fitTarget = target;
    const { minX, minY, maxX, maxY } = this.islandBounds(target === "home" && this.manyIslands());
    const sw = this.app.screen.width;
    const sh = this.app.screen.height;
    // Fit into the part of the screen the HUD leaves free, unless that is too small to be useful.
    let ins = this.fitInsets();
    if (sw - ins.left - ins.right < sw * 0.5 || sh - ins.top - ins.bottom < sh * 0.4) ins = { top: 0, right: 0, bottom: 0, left: 0 };
    const w = sw - ins.left - ins.right;
    const h = sh - ins.top - ins.bottom;
    const scale = Math.min(w / ((maxX - minX) * UNIT), h / ((maxY - minY) * UNIT)) * 0.95;
    this.world.scale.set(Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, scale)));
    const s = this.world.scale.x;
    this.world.position.set(ins.left + w / 2 - ((minX + maxX) / 2) * UNIT * s, ins.top + h / 2 - ((minY + maxY) / 2) * UNIT * s);
  }

  /** Land and fishing grounds (plus a hex radius): open sea around them is not worth screen space. */
  private islandBounds(home = false): { minX: number; minY: number; maxX: number; maxY: number } {
    const geo = this.geo!;
    const fishing = new Set(this.board!.fishing.map((f) => f.hex));
    const shown = home ? new Set(homeIsland(this.board!, this.store?.settings ?? {}, this.store?.seat ?? null)) : null;
    const pts = this.board!.hexes
      .filter((h) => (shown ? shown.has(h.id) : h.land || fishing.has(h.id)))
      .map((h) => geo.hex[h.id]!);
    if (!pts.length) return geo.bounds;
    const xs = pts.map((p) => p.x);
    const ys = pts.map((p) => p.y);
    const box = { minX: Math.min(...xs) - 1, minY: Math.min(...ys) - 1, maxX: Math.max(...xs) + 1, maxY: Math.max(...ys) + 1 };
    // Growing sight starts with a few hexes: frame some cloud round them rather than zooming right in.
    if (this.board!.partial) {
      const grow = (lo: number, hi: number): [number, number] => {
        const pad = Math.max(0, MIN_PARTIAL_SPAN - (hi - lo)) / 2;
        return [lo - pad, hi + pad];
      };
      [box.minX, box.maxX] = grow(box.minX, box.maxX);
      [box.minY, box.maxY] = grow(box.minY, box.maxY);
    }
    return box;
  }

  screenToWorld(sx: number, sy: number): Pt {
    const p = this.world.toLocal({ x: sx, y: sy });
    return { x: p.x / UNIT, y: p.y / UNIT };
  }

  pick(sx: number, sy: number, slopPx = 0): PickResult {
    if (!this.geo) return null;
    const w = this.screenToWorld(sx, sy);
    const now = this.lastNow;
    // A finger's slop in world units; vertices stay tighter so edges remain reachable.
    const slop = slopPx / (UNIT * this.world.scale.x);
    const settlerR = Math.max(0.2, slop);
    let best: { id: number; d2: number } | null = null;
    for (const s of this.store?.state?.settlers ?? []) {
      if (s.boat != null) continue;
      const p = settlerPosition(this.geo, s, now);
      if (!p) continue;
      const d2 = (p.x - w.x) ** 2 + (p.y - w.y) ** 2;
      if (d2 < settlerR ** 2 && (!best || d2 < best.d2)) best = { id: s.id, d2 };
    }
    if (best) return { kind: "settler", id: best.id };
    const boatR = Math.max(0.28, slop);
    for (const b of this.store?.state?.boats ?? []) {
      const p = settlerPosition(this.geo, b, now);
      if (!p) continue;
      // The hull sits on the corner and the sails rise above it: aim a little higher.
      const d2 = (p.x - w.x) ** 2 + (p.y - 0.12 - w.y) ** 2;
      if (d2 < boatR ** 2 && (!best || d2 < best.d2)) best = { id: b.id, d2 };
    }
    if (best) return { kind: "boat", id: best.id };
    const v = this.geo.nearestVertex(w, Math.max(0.3, Math.min(slop, 0.38)));
    if (v !== null) return { kind: "vertex", id: v };
    const e = this.geo.nearestEdge(w, Math.max(0.3, slop));
    if (e !== null) return { kind: "edge", id: e };
    const h = this.geo.nearestHex(w, 0.9);
    return h !== null ? { kind: "hex", id: h } : null;
  }

  setOverlays(opts: Overlays): void {
    this.overlays = opts;
    this.drawnVersion = -1;
  }

  worldToScreen(p: Pt): Pt {
    const g = this.world.toGlobal({ x: p.x * UNIT, y: p.y * UNIT });
    return { x: g.x, y: g.y };
  }

  panBy(dx: number, dy: number): void {
    this.world.position.x += dx;
    this.world.position.y += dy;
  }

  zoomAt(factor: number, sx: number, sy: number): void {
    const before = this.world.toLocal({ x: sx, y: sy });
    this.world.scale.set(Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, this.world.scale.x * factor)));
    const after = this.world.toGlobal(before);
    this.panBy(sx - after.x, sy - after.y);
  }

  centerOn(p: Pt): void {
    const s = this.worldToScreen(p);
    this.panBy(this.app.screen.width / 2 - s.x, this.app.screen.height / 2 - s.y);
  }

  destroy(): void {
    this.resizeObserver?.disconnect();
    this.app.canvas.removeEventListener("webglcontextrestored", this.onContextRestored);
    document.removeEventListener("visibilitychange", this.onVisibility);
    this.app.destroy(true, { children: true });
  }
}

/** A small shield: a hex the raider may not enter, a settler stands guard there. */
function drawShield(g: Graphics, x: number, y: number, r: number): void {
  const pts = [x - r, y - r * 0.9, x + r, y - r * 0.9, x + r, y, x, y + r * 1.1, x - r, y];
  g.poly(pts).fill({ color: 0xffffff, alpha: 0.92 }).stroke({ width: 3, color: P.OUTLINE, join: "round" });
  g.moveTo(x, y - r * 0.6).lineTo(x, y + r * 0.6).stroke({ width: 2.5, color: P.OUTLINE });
}

/** War: a ring of grey stones around a building with a Wall. */
function drawWall(g: Graphics, x: number, y: number): void {
  const r = UNIT * 0.36;
  g.circle(x, y, r).stroke({ width: 9, color: P.OUTLINE, alpha: 0.8 });
  g.circle(x, y, r).stroke({ width: 6, color: 0x9a948a });
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * Math.PI * 2;
    g.moveTo(x + Math.cos(a) * (r - 3), y + Math.sin(a) * (r - 3)).lineTo(x + Math.cos(a) * (r + 3), y + Math.sin(a) * (r + 3))
      .stroke({ width: 1.5, color: P.OUTLINE, alpha: 0.7 });
  }
}

/** A small bar of life (or progress) centred on ``x``. */
function lifeBar(g: Graphics, x: number, y: number, w: number, share: number, colour?: number): void {
  const fill = colour ?? (share > 0.5 ? 0x5cc75c : share > 0.25 ? 0xf0c94f : 0xe0503c);
  g.roundRect(x - w / 2 - 1.5, y - 1.5, w + 3, 8, 4).fill({ color: P.OUTLINE, alpha: 0.85 })
    .roundRect(x - w / 2, y, Math.max(3, w * share), 5, 2.5).fill(fill);
}
