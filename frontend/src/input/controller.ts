// Keyboard, mouse and touch controls: turns key presses and pointer gestures into
// intents (move_settler, build) and camera moves. It reads the store, never
// changes it, and only knows the renderer through the Renderer interface.
import { BoardGeometry, dist2, walkableNeighbours, type Pt } from "../board/geometry";
import { EDGE_KINDS, type BoatView, type BuildKind, type Intent, type SettlerView } from "../protocol/types";
import type { Overlays, Renderer } from "../render/Renderer";
import { settlerPosition } from "../sim/interp";
import type { GameStore } from "../state/store";
import { type Action, type Bindings, comboOf, keymap } from "./bindings";
import { heldDirection, neighbourToward } from "./directions";
import { TouchGestures } from "./touch";
import {
  army, canAttack, siegeBlock, siegeOn, trainBlock, trainees, trainingSpots, wallSpots, warOn, warTargets, type Block,
} from "../state/conflict";
import { canAfford, costOf } from "../ui/model";
import { devPlayer, knightHexes, type RobberPick } from "../state/devcards";
import { builderSpots } from "../state/settlers";

export type BuildChoice = "road" | "settlement" | "city" | "megacity" | "route" | "boat";
/** What a pick mode places: a building, the robber (knight card), soldiers (what to attack) or a Wall. */
export type ModeKind = BuildChoice | "robber" | "attack" | "wall";

export interface ModeInfo {
  kind: ModeKind;
  count: number;
  /** Opened by the game itself: setup asks for the road next to the settlement just built. */
  prompt?: boolean;
  /** Free roads left from a road building card (road mode only, when there are any). */
  free?: number;
}

export interface MenuItem {
  label: BuildChoice | "walk" | "shelter" | "unshelter" | "soldier" | "unsoldier" | "cut" | "plunder" | "siege" | "wall";
  run: () => void;
  /** Shown but not possible now, and why. */
  blocked?: Block;
}

export interface InputOptions {
  store: GameStore;
  renderer: Renderer;
  send: (intent: Intent) => string | null;
  /** Estimated server time (ms). */
  now: () => number;
  bindings: Bindings;
  /** Build mode changed (null = left build mode). */
  onMode?: (mode: ModeInfo | null) => void;
  /** The camera framing changed (the HUD updates its button). */
  onFit?: () => void;
  /** Robber mode picked a hex (knight card). */
  onRobber?: (hex: number, card: RobberPick) => void;
  /** Actions the HUD owns (open_trade, buy_dev_card, buy_settler). */
  onAction?: (action: Action) => void;
  /** Show a right-click menu at a screen point; returns a close function. */
  showMenu?: (x: number, y: number, items: MenuItem[]) => () => void;
}

/** Tunables for feel; client-side only, they never affect game rules. */
export const FEEL = {
  /** Queue the next keyboard step when the current one has this share left (or less). */
  queueShare: 0.35,
  /** ...or this many ms left, whichever is larger (covers network latency). */
  queueMs: 300,
  /** Forget an unconfirmed move after this long and allow a new one. */
  awaitMs: 1500,
  dragPx: 6,
  cameraKeyPxPerS: 700,
  edgePushPx: 12,
  edgePushPxPerS: 600,
  zoomStep: 1.2,
  wheelZoom: 0.0015,
  /** Touch: a finger that moves at most this far (px) and lifts within touchTapMs is a tap. */
  touchTapPx: 10,
  touchTapMs: 600,
  /** Touch: fingers are blunt, so taps hit things up to this far away (screen px). */
  touchPickPx: 26,
  /** Robber mode: a click or tap this close (screen px) to a hex centre picks that hex. */
  hexPickPx: 48,
} as const;

const DIRS: ReadonlySet<Action> = new Set(["move_up", "move_down", "move_left", "move_right"]);
const CAMERA: Partial<Record<Action, Pt>> = {
  camera_up: { x: 0, y: 1 }, camera_down: { x: 0, y: -1 }, camera_left: { x: 1, y: 0 }, camera_right: { x: -1, y: 0 },
};
const BUILD_KEYS: Partial<Record<Action, BuildChoice>> = {
  build_road: "road", build_settlement: "settlement", build_city: "city", build_megacity: "megacity",
  build_route: "route", build_boat: "boat",
};
/** Whether a pick mode places a piece on an edge (road, sea route). */
const onEdge = (kind: ModeKind): boolean => (EDGE_KINDS as readonly string[]).includes(kind);
/** Attack mode picks among corners and edges together: edge ``e`` is candidate ``-e - 1``. */
const edgeTarget = (e: number): number => -e - 1;
/** How long a finished setup settlement waits for its road candidates before giving up the prompt. */
const ROAD_PROMPT_MS = 3000;
const BUILDABLE_FIELD = { road: "roads", settlement: "settlements", city: "cities", megacity: "megacities", route: "routes", boat: "boats" } as const;

interface Awaiting { target: number; at: number }
interface PendingBuild { kind: BuildChoice; target: number; spots: number[] }

export class InputController {
  selected: number[] = [];
  /** The own fishing boat picked with a click or tap: the next order on the sea sails it. */
  selectedBoat: number | null = null;
  /** Settlers walking to the shore next to a boat to go aboard: settler id -> boat id. */
  private boarding = new Map<number, number>();
  /** True while a HUD dialog is open: keys go to the dialog, not the game. */
  paused = false;
  mode: { kind: ModeKind; focus: number | null; prompt?: boolean } | null = null;
  private keys: Map<string, Action>;
  private held = new Set<Action>();
  private lean = new Map<number, number>();
  private awaiting = new Map<number, Awaiting>();
  private pending = new Map<number, PendingBuild>();
  /** Settlers walking to an own city to train as soldiers: settler id -> the city's vertex. */
  private toTrain = new Map<number, number>();
  /** Attack mode: how many soldiers to send (the nearest ones). */
  private attackCount = 0;
  private geo: BoardGeometry | null = null;
  /** The knight card the robber pick mode is for (knight, veteran or elite). */
  private robberCard: RobberPick = "knight";
  private overlayKey = "";
  private modeCount = -1;
  private modeFree = 0;
  /** Our finished buildings last frame (null until the first state), to notice a new setup settlement. */
  private myBuildings: Set<number> | null = null;
  /** A setup settlement waiting for its road prompt (the road candidates may arrive a frame later). */
  private roadPrompt: { vertex: number; until: number } | null = null;
  /** Free roads (road building card) seen last frame, and whether road mode should open for them. */
  private freeSeen = 0;
  private freePrompt = false;
  private freeRoutesSeen = 0;
  private freeRoutePrompt = false;
  private pointer: { x: number; y: number; inside: boolean } = { x: 0, y: 0, inside: false };
  private press: { button: number; x: number; y: number; dragging: boolean } | null = null;
  private box: HTMLDivElement | null = null;
  private closeMenu: (() => void) | null = null;
  private el: HTMLElement | null = null;
  private cleanup: (() => void)[] = [];
  private touch = new TouchGestures({ tapPx: FEEL.touchTapPx, tapMs: FEEL.touchTapMs });

  constructor(private opts: InputOptions) {
    this.keys = keymap(opts.bindings);
  }

  setPaused(paused: boolean): void {
    this.paused = paused;
    if (paused) this.held.clear();
  }

  setBindings(b: Bindings): void {
    this.keys = keymap(b);
  }

  // ------------------------------------------------------------------ wiring
  attach(el: HTMLElement, win: Window = window): void {
    this.el = el;
    const on = <K extends keyof HTMLElementEventMap>(t: EventTarget, type: K | string, fn: (e: never) => void,
                                                     o?: AddEventListenerOptions) => {
      t.addEventListener(type, fn as EventListener, o);
      this.cleanup.push(() => t.removeEventListener(type, fn as EventListener, o));
    };
    on(win, "keydown", (e: KeyboardEvent) => this.keyDown(e));
    on(win, "keyup", (e: KeyboardEvent) => this.keyUp(e));
    on(win, "blur", () => this.held.clear());
    on(el, "contextmenu", (e: MouseEvent) => e.preventDefault());
    on(el, "pointerdown", (e: PointerEvent) => this.pointerDown(e));
    on(win, "pointermove", (e: PointerEvent) => this.pointerMove(e));
    on(win, "pointerup", (e: PointerEvent) => this.pointerUp(e));
    on(win, "pointercancel", (e: PointerEvent) => this.pointerUp(e, true));
    on(el, "pointerleave", () => (this.pointer.inside = false));
    // After a resize or a turn of the phone the last pointer position means nothing:
    // left as it was it can sit in the edge band and scroll the island off screen.
    on(win, "resize", () => (this.pointer.inside = false));
    on(el, "dblclick", (e: MouseEvent) => this.doubleClick(e));
    on(el, "wheel", (e: WheelEvent) => {
      e.preventDefault();
      const p = this.local(e);
      this.opts.renderer.zoomAt(Math.exp(-e.deltaY * FEEL.wheelZoom), p.x, p.y);
    }, { passive: false });
  }

  detach(): void {
    this.cleanup.forEach((f) => f());
    this.cleanup = [];
  }

  // ------------------------------------------------------------------ helpers
  private get state() { return this.opts.store.state; }

  private geometry(): BoardGeometry | null {
    const board = this.opts.store.board;
    if (board && this.geo?.board !== board) this.geo = new BoardGeometry(board);
    return board ? this.geo : null;
  }

  private mine(): SettlerView[] {
    const s = this.state;
    const seat = this.opts.store.seat;
    if (!s || seat === null || s.phase === "finished") return [];
    return s.settlers.filter((x) => x.seat === seat).sort((a, b) => a.id - b.id);
  }

  private myBoats(): BoatView[] {
    const s = this.state;
    const seat = this.opts.store.seat;
    if (!s || seat === null || s.phase === "finished") return [];
    return (s.boats ?? []).filter((b) => b.seat === seat);
  }

  private isLand(v: number): boolean {
    const board = this.opts.store.board;
    return !!board?.vertices[v]?.hexes.some((h) => board.hexes[h]?.land);
  }

  /** Land corners next to a sea corner: where settlers go aboard or ashore. */
  private shoreOf(v: number): number[] {
    return (this.opts.store.board?.vertices[v]?.adj_v ?? []).filter((n) => this.isLand(n));
  }

  private settler(id: number): SettlerView | undefined {
    return this.state?.settlers.find((s) => s.id === id);
  }

  private selectedSettlers(): SettlerView[] {
    const mine = this.mine();
    return this.selected.map((id) => mine.find((s) => s.id === id)).filter((s): s is SettlerView => !!s);
  }

  private settlerAt(s: SettlerView): Pt | null {
    return settlerPosition(this.geometry()!, s, this.opts.now());
  }

  private local(e: { clientX: number; clientY: number }): Pt {
    const r = this.el?.getBoundingClientRect();
    return { x: e.clientX - (r?.left ?? 0), y: e.clientY - (r?.top ?? 0) };
  }

  private send(intent: Intent): void {
    this.opts.send(intent);
  }

  /** Where a settler's queued walk ends. */
  private frontier(s: SettlerView): number {
    return s.path.length ? s.path[s.path.length - 1]! : s.step ? s.step.to_v : s.vertex;
  }

  private atRest(s: SettlerView): boolean {
    return !s.step && s.path.length === 0;
  }

  private busy(id: number): boolean {
    return this.state?.constructions.some((c) => c.builder === id) ?? false;
  }

  // ------------------------------------------------------------------ selection
  select(ids: number[], add = false): void {
    const next = add ? [...new Set([...this.selected, ...ids])] : ids;
    this.selected = next;
  }

  private selectIndex(n: number): void {
    const s = this.mine()[n];
    if (s) this.select([s.id]);
  }

  private selectNext(): void {
    const mine = this.mine();
    if (!mine.length) return;
    const cur = mine.findIndex((s) => s.id === this.selected[0]);
    this.select([mine[(cur + 1) % mine.length]!.id]);
  }

  // ------------------------------------------------------------------ keyboard
  private keyDown(e: KeyboardEvent): void {
    if (this.paused) return;
    const t = e.target as HTMLElement | null;
    if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName))) return;
    const action = this.keys.get(comboOf(e));
    if (!action) return;
    e.preventDefault();
    if (e.repeat && (DIRS.has(action) || action in CAMERA)) return;
    this.action(action);
  }

  private keyUp(e: KeyboardEvent): void {
    // Release by key code whatever modifiers are now down (Shift may be let go first).
    for (const [combo, action] of this.keys) {
      if (combo.split("+").pop() === e.code) this.held.delete(action);
    }
  }

  /** Run one action (also used by tests and the HUD). */
  action(a: Action): void {
    this.closeMenu?.();
    if (DIRS.has(a)) {
      this.held.add(a);
      if (this.mode) this.moveFocus(a);
      else this.walkKeys();
      return;
    }
    if (a in CAMERA) { this.held.add(a); return; }
    const kind = BUILD_KEYS[a];
    if (kind) { this.toggleMode(kind); return; }
    switch (a) {
      case "select_next": this.mode ? this.cycleFocus(1) : this.selectNext(); break;
      case "select_1": this.selectIndex(0); break;
      case "select_2": this.selectIndex(1); break;
      case "select_3": this.selectIndex(2); break;
      case "confirm": if (this.mode?.focus != null) this.build(this.mode.kind, this.mode.focus); break;
      case "cancel": this.setMode(null); this.selectedBoat = null; break;
      case "zoom_in": case "zoom_out": {
        const r = this.el?.getBoundingClientRect();
        const f = a === "zoom_in" ? FEEL.zoomStep : 1 / FEEL.zoomStep;
        this.opts.renderer.zoomAt(f, (r?.width ?? 0) / 2, (r?.height ?? 0) / 2);
        break;
      }
      case "center_selected": this.centerSelected(); break;
      case "fit_view": this.toggleFit(); break;
      case "shelter": this.toggleShelter(this.selectedSettlers()); break;
      case "soldier": {
        const sel = this.selectedSettlers().filter((x) => x.boat == null && this.atRest(x));
        const toSoldier = sel.some((x) => !x.soldier);
        this.train(sel.filter((x) => !x.soldier === toSoldier), toSoldier);
        break;
      }
      default: this.opts.onAction?.(a);
    }
  }

  /** Room for settlers in the own building on ``v`` (``settlers.shelter``), 0 when not the viewer's. */
  private shelterRoom(v: number): number {
    const b = this.state?.buildings.find((x) => x.vertex === v);
    if (!b || b.seat !== this.opts.store.seat) return 0;
    const ss = (this.opts.store.settings["settlers"] as { leave_after_setup?: boolean;
      shelter?: Partial<Record<string, number>> } | undefined) ?? {};
    if (ss.leave_after_setup !== false) return 0;
    const room: Record<string, number> = { settlement: 0, city: 2, megacity: 3, ...ss.shelter };
    return room[b.kind] ?? 0;
  }

  /** The settlers that may go inside the building on ``v`` now (standing there, idle). */
  private canShelter(v: number, settlers: SettlerView[]): SettlerView[] {
    const inside = this.state?.settlers.filter((x) => x.sheltered && x.vertex === v).length ?? 0;
    const room = this.shelterRoom(v) - inside;
    return settlers.filter((s) => !s.sheltered && s.boat == null && s.vertex === v && this.atRest(s) && !this.busy(s.id))
      .slice(0, Math.max(0, room));
  }

  /** War orders offered on a corner: train or untrain the selected settlers standing in an own
   * city or megacity, put a Wall around an own building (War), or send the selected soldiers
   * to plunder or besiege a rival's building. */
  private warItemsAtVertex(v: number, sel: SettlerView[], items: MenuItem[]): void {
    const b = this.state?.buildings.find((x) => x.vertex === v);
    if (!b) return;
    const me = this.opts.store.seat;
    const { settings, state } = this.opts.store;
    const early = this.warBlock();
    const training = this.state?.conflict?.training ?? {};
    if (b.seat === me && (b.kind === "city" || b.kind === "megacity")) {
      const here = sel.filter((s) => s.vertex === v && s.boat == null && this.atRest(s) && !training[String(s.id)]);
      const settlers = here.filter((s) => !s.soldier);
      const soldiers = here.filter((s) => s.soldier);
      const why = settlers.length ? trainBlock(settings, state, me) ?? this.costBlock("soldier", "conflict.cannot_afford") : null;
      if (settlers.length) items.push({ label: "soldier", run: () => this.train(settlers, true), ...(why ? { blocked: why } : {}) });
      if (soldiers.length) items.push({ label: "unsoldier", run: () => this.train(soldiers, false) });
    }
    const war = siegeOn(settings);
    if (b.seat === me && war && !(this.state?.conflict?.walls ?? []).includes(v)) {
      const why = early ?? this.costBlock("wall", "conflict.wall_cannot_afford");
      items.push({ label: "wall", run: () => this.send({ a: "build_wall", vertex: v }), ...(why ? { blocked: why } : {}) });
    } else if (b.seat !== me) {
      const soldiers = sel.filter((s) => s.soldier).map((s) => s.id);
      if (soldiers.length) this.attackItems(v, soldiers, items);
    }
  }

  /** What soldiers can do to a rival's building: plunder it and, in War, besiege it. */
  private attackItems(v: number, soldiers: number[], items: MenuItem[]): void {
    const { settings, state } = this.opts.store;
    const early = this.warBlock();
    items.push({ label: "plunder", run: () => this.send({ a: "soldier_target", soldiers, kind: "plunder", target: v }),
                 ...(early ? { blocked: early } : {}) });
    if (!siegeOn(settings) || !state) return;
    const why = early ?? siegeBlock(settings, state, v, this.opts.now());
    items.push({ label: "siege", run: () => this.send({ a: "soldier_target", soldiers, kind: "siege", target: v }), ...(why ? { blocked: why } : {}) });
  }

  /** Too early for war (ages), or null. */
  private warBlock(): Block | null {
    const { settings, state, seat } = this.opts.store;
    if (canAttack(settings, state, seat)) return null;
    return trainBlock(settings, state, seat);
  }

  private costBlock(kind: "soldier" | "wall", code: string): Block | null {
    const { settings, seat } = this.opts.store;
    const hand = seat === null ? undefined : this.opts.store.player(seat)?.hand;
    return hand && !canAfford(hand, costOf(settings, kind as BuildKind)) ? { code, params: {} } : null;
  }

  // ------------------------------------------------------------------ war (the HUD's War panel)
  /** Make one more soldier: the free settler nearest an own city trains there, walking to it first if needed. */
  trainSoldier(): void {
    const { state, seat } = this.opts.store;
    const geo = this.geometry();
    if (!geo) return;
    const spots = trainingSpots(state, seat);
    let best: { s: SettlerView; v: number; d: number } | null = null;
    for (const s of trainees(state, seat)) {
      if (this.toTrain.has(s.id) || this.pending.has(s.id)) continue;
      for (const v of spots) {
        const d = dist2(geo.vertex[s.vertex]!, geo.vertex[v]!);
        if (!best || d < best.d) best = { s, v, d };
      }
    }
    if (!best) return;
    this.select([best.s.id]);
    this.revealSpot(geo.vertex[best.v]!);
    if (best.s.vertex === best.v) { this.train([best.s], true); return; }
    this.boarding.delete(best.s.id);
    this.move(best.s.id, best.v, "replace");
    this.toTrain.set(best.s.id, best.v);
  }

  private runToTrain(): void {
    for (const [id, v] of this.toTrain) {
      const s = this.settler(id);
      if (!s || s.soldier) { this.toTrain.delete(id); continue; }
      if (!this.confirmed(s) || !this.atRest(s)) continue;
      this.toTrain.delete(id);
      if (s.vertex === v) this.train([s], true);
    }
  }

  /** Pick what ``count`` soldiers (the nearest ones) attack: a tap on a highlighted piece. */
  startAttack(count: number): void {
    this.attackCount = count;
    if (this.mode?.kind !== "attack") this.toggleMode("attack");
  }

  /** Pick the own building to put a Wall around. */
  startWall(): void {
    if (this.mode?.kind !== "wall") this.toggleMode("wall");
  }

  /** Call the attack off. */
  callOff(): void {
    const targets = this.state?.conflict?.targets ?? {};
    const soldiers = army(this.state, this.opts.store.seat).filter((s) => targets[String(s.id)]);
    if (!soldiers.length) return;
    this.send({ a: "soldier_target", soldiers: soldiers.map((s) => s.id), kind: "none" });
    // On the way: stop at the next corner they can stand on.
    const rivals = new Set(this.state?.buildings.filter((b) => b.seat !== this.opts.store.seat).map((b) => b.vertex));
    for (const s of soldiers) {
      const stop = [...(s.step ? [s.step.to_v] : []), ...s.path].find((v) => !rivals.has(v));
      if (s.path.length && stop !== undefined) this.move(s.id, stop, "replace");
    }
  }

  private pieceAt(target: { kind: string; target: number }): Pt | undefined {
    const geo = this.geometry();
    return target.kind === "road" || target.kind === "route" ? geo?.edgeMid[target.target] : geo?.vertex[target.target];
  }

  /** Show a piece under attack. */
  showTarget(target: { kind: string; target: number }): void {
    const p = this.pieceAt(target);
    if (p) this.opts.renderer.centerOn(p);
  }

  /** Every soldier runs to an own piece under attack; there they fight on their own. */
  defend(target: { kind: string; target: number }): void {
    const board = this.opts.store.board;
    const edge = target.kind === "road" || target.kind === "route";
    const to = edge ? board?.edges[target.target]?.v.find((v) => this.isLand(v)
      && !this.state?.buildings.some((b) => b.vertex === v && b.seat !== this.opts.store.seat)) : target.target;
    if (to === undefined) return;
    const soldiers = army(this.state, this.opts.store.seat);
    for (const s of soldiers) if (s.vertex !== to || !this.atRest(s)) this.move(s.id, to, "replace");
    if (soldiers.length) this.select(soldiers.map((s) => s.id));
    this.showTarget(target);
  }

  /** Attack mode chose ``target``: cut a road at once; ask what to do with a building. */
  private attack(target: number): void {
    const at = this.spotPos("attack", target);
    const s = this.state;
    if (!at || !s) return;
    const near = army(s, this.opts.store.seat)
      .map((x) => ({ id: x.id, d: dist2(this.settlerAt(x) ?? at, at) })).sort((a, b) => a.d - b.d || a.id - b.id);
    const soldiers = near.slice(0, Math.max(1, this.attackCount)).map((x) => x.id);
    if (!soldiers.length) return;
    this.select(soldiers);
    if (target < 0) {
      const edge = edgeTarget(target);
      const kind = s.roads.some((r) => r.edge === edge) ? "road" : "route";
      this.send({ a: "soldier_target", soldiers, kind, target: edge });
      return;
    }
    const items: MenuItem[] = [];
    this.attackItems(target, soldiers, items);
    const p = this.opts.renderer.worldToScreen(at);
    if (items.length === 1 || !this.opts.showMenu) items[0]!.run();
    else this.openMenu(p, items);
  }

  private train(settlers: SettlerView[], soldier: boolean): void {
    for (const s of settlers) this.send({ a: "train_soldier", settler: s.id, soldier });
  }

  /** Shelter key: the selected settlers inside go out; the others go into the building they stand on. */
  private toggleShelter(settlers: SettlerView[]): void {
    const inside = settlers.filter((s) => s.sheltered);
    if (inside.length) {
      for (const s of inside) this.send({ a: "shelter_settler", settler: s.id, inside: false });
      return;
    }
    const byVertex = new Set(settlers.map((s) => s.vertex));
    for (const v of byVertex) {
      for (const s of this.canShelter(v, settlers)) this.send({ a: "shelter_settler", settler: s.id, inside: true });
    }
  }

  private centerSelected(): void {
    const s = this.selectedSettlers()[0];
    const p = s && this.geometry() ? this.settlerAt(s) : null;
    if (p) this.opts.renderer.centerOn(p);
  }

  /** Keyboard walking: queue one more step for each selected settler when it is due. */
  private walkKeys(): void {
    const dir = heldDirection(this.held);
    const geo = this.geometry();
    const board = this.opts.store.board;
    if (!dir || !geo || !board) return;
    const now = this.opts.now();
    for (const s of this.selectedSettlers()) {
      if (!this.stepDue(s, now)) continue;
      const from = this.frontier(s);
      const fromAt = this.opts.renderer.worldToScreen(geo.vertex[from]!);
      const ns = walkableNeighbours(board, from).map((id) => ({ id, at: this.opts.renderer.worldToScreen(geo.vertex[id]!) }));
      const pick = neighbourToward(fromAt, ns, dir, this.lean.get(s.id) ?? -1);
      if (!pick) continue;
      if (pick.side) this.lean.set(s.id, -pick.side);
      this.pending.delete(s.id);
      this.toTrain.delete(s.id);
      this.move(s.id, pick.id, "append");
    }
  }

  private stepDue(s: SettlerView, now: number): boolean {
    if (!this.confirmed(s) || s.path.length) return false;
    return !s.step || this.stepEnding(s, now);
  }

  private stepEnding(s: SettlerView, now: number): boolean {
    const st = s.step!;
    const left = st.t1 - now;
    return left <= Math.max(FEEL.queueMs, (st.t1 - st.t0) * FEEL.queueShare);
  }

  private move(settler: number, to: number, mode: "replace" | "append"): void {
    this.awaiting.set(settler, { target: to, at: this.opts.now() });
    this.send({ a: "move_settler", settler, to_vertex: to, mode });
  }

  /** Starting island / whole map (F, the camera button): asks the renderer, then tells the HUD. */
  toggleFit(): void {
    const r = this.opts.renderer;
    if (r.toggleFit) r.toggleFit();
    else r.fit();
    this.opts.onFit?.();
  }

  /** Walk the selected settlers to a vertex (right-click). */
  walkTo(v: number, append = false): void {
    for (const s of this.selectedSettlers()) {
      this.boarding.delete(s.id);
      if (s.boat != null) {
        // Aboard: a land corner next to the boat lands the settler there; anything else waits.
        if (this.shoreOf(s.vertex).includes(v)) this.send({ a: "leave_boat", settler: s.id, vertex: v });
        continue;
      }
      this.pending.delete(s.id);
      this.toTrain.delete(s.id);
      this.move(s.id, v, append ? "append" : "replace");
    }
  }

  // ------------------------------------------------------------------ build mode
  private candidates(kind: ModeKind): number[] {
    if (kind === "robber") {
      const board = this.opts.store.board;
      return board && this.state ? knightHexes(board, this.state, this.opts.store.settings, this.robberCard) : [];
    }
    const { settings, state, board, seat } = this.opts.store;
    if (kind === "attack") {
      const t = warTargets(settings, state, board, seat);
      return [...t.vertices, ...t.edges.map(edgeTarget)];
    }
    if (kind === "wall") return wallSpots(settings, state, seat);
    return this.state?.buildable?.[BUILDABLE_FIELD[kind]] ?? [];
  }

  private spotPos(kind: ModeKind, id: number): Pt | undefined {
    const geo = this.geometry();
    if (kind === "robber") return geo?.hex[id];
    if (kind === "attack" && id < 0) return geo?.edgeMid[edgeTarget(id)];
    return onEdge(kind) ? geo?.edgeMid[id] : geo?.vertex[id];
  }

  private reference(): Pt | null {
    const s = this.selectedSettlers()[0] ?? this.mine()[0];
    return s && this.geometry() ? this.settlerAt(s) : null;
  }

  private toggleMode(kind: ModeKind): void {
    // The game opened this mode for the player: their own press keeps it open instead of closing it.
    if (this.mode?.kind === kind && this.mode.prompt) { this.setMode({ kind, focus: this.mode.focus }); return; }
    if (this.mode?.kind === kind) { this.setMode(null); return; }
    if (this.opts.store.seat === null || !this.state || this.state.phase === "finished") return;
    const focus = this.nearest(kind, this.candidates(kind));
    this.setMode({ kind, focus });
  }

  private setMode(mode: { kind: ModeKind; focus: number | null; prompt?: boolean } | null): void {
    this.mode = mode;
    this.modeCount = mode ? this.candidates(mode.kind).length : -1;
    this.modeFree = mode ? this.freeFor(mode.kind) : 0;
    this.opts.onMode?.(mode && this.modeInfo(mode, this.modeCount));
  }

  private modeInfo(mode: { kind: ModeKind; prompt?: boolean }, count: number): ModeInfo {
    const free = this.freeFor(mode.kind);
    return { kind: mode.kind, count, ...(mode.prompt ? { prompt: true } : {}), ...(free > 0 ? { free } : {}) };
  }

  /** Roads this player may still build for free (road building card). */
  private freeRoads(): number {
    return devPlayer(this.state, this.opts.store.seat)?.free_roads ?? 0;
  }

  /** Sea routes this player may still build for free (the other segments of a bought route). */
  private freeRoutes(): number {
    return this.state?.buildable?.free_routes ?? 0;
  }

  private freeFor(kind: ModeKind): number {
    return kind === "road" ? this.freeRoads() : kind === "route" ? this.freeRoutes() : 0;
  }

  /** Candidates change while build mode is open (a build finishes, resources arrive). */
  private refreshMode(): void {
    const mode = this.mode!;
    const cands = this.candidates(mode.kind);
    if (mode.focus === null || !cands.includes(mode.focus)) {
      this.mode = { ...mode, focus: this.nearest(mode.kind, cands) };
    }
    const free = this.freeFor(mode.kind);
    if (cands.length !== this.modeCount || free !== this.modeFree) {
      this.modeCount = cands.length;
      this.modeFree = free;
      this.opts.onMode?.(this.modeInfo(mode, cands.length));
    }
  }

  private nearest(kind: ModeKind, cands: number[]): number | null {
    const ref = this.reference();
    if (!ref) return cands[0] ?? null;
    let focus: number | null = null;
    let best = Infinity;
    for (const c of cands) {
      const p = this.spotPos(kind, c);
      if (p && dist2(p, ref) < best) { best = dist2(p, ref); focus = c; }
    }
    return focus;
  }

  /** Setup: once a setup settlement is finished and a setup road is still owed, open road
   * mode on the edges next to it, so the player only has to pick one. */
  private watchSetupRoad(): void {
    const s = this.state;
    const seat = this.opts.store.seat;
    if (!s || seat === null) return;
    const mine = new Set(s.buildings.filter((b) => b.seat === seat).map((b) => b.vertex));
    const before = this.myBuildings;
    this.myBuildings = mine;
    const me = this.opts.store.player(seat);
    const owesRoad = !!me && !me.setup.done && (me.setup.remaining.road ?? 0) > 0
      && !s.constructions.some((c) => c.seat === seat && c.setup && c.kind === "road");
    if (before) {
      const fresh = [...mine].find((v) => !before.has(v));
      if (fresh !== undefined && owesRoad) this.roadPrompt = { vertex: fresh, until: this.opts.now() + ROAD_PROMPT_MS };
    }
    const p = this.roadPrompt;
    if (!p) return;
    if (!owesRoad || this.mode || this.opts.now() > p.until) { this.roadPrompt = null; return; }
    const cands = this.candidates("road");
    if (!cands.length) return;
    this.roadPrompt = null;
    const geo = this.geometry()!;
    const at = geo.vertex[p.vertex]!;
    let focus = cands[0]!;
    for (const c of cands) if (dist2(geo.edgeMid[c]!, at) < dist2(geo.edgeMid[focus]!, at)) focus = c;
    this.setMode({ kind: "road", focus, prompt: true });
    this.revealSpot(at);
  }

  /** Road building card: open road mode when free roads arrive, and again after each
   * free road while some are left, so the player only has to pick the edges. */
  private watchFreeRoads(): void {
    const free = this.freeRoads();
    if (free !== this.freeSeen) this.freePrompt = free > 0;
    this.freeSeen = free;
    if (!this.freePrompt || this.mode || this.roadPrompt || !this.state || this.state.phase === "finished") return;
    const cands = this.candidates("road");
    if (!cands.length) return;
    this.freePrompt = false;
    this.setMode({ kind: "road", focus: this.nearest("road", cands) });
  }

  /** Sailing: a bought route brings free segments; open route mode again for each one
   * once there is somewhere to put it (usually when the first segment is finished). */
  private watchFreeRoutes(): void {
    const free = this.freeRoutes();
    if (free !== this.freeRoutesSeen) this.freeRoutePrompt = free > 0;
    this.freeRoutesSeen = free;
    if (!this.freeRoutePrompt || this.mode || this.roadPrompt || this.freePrompt || !this.state || this.state.phase === "finished") return;
    const cands = this.candidates("route");
    const own = this.state.constructions.some((c) => c.seat === this.opts.store.seat && c.kind === "route");
    if (!cands.length || own) return;                  // wait for the segment under way
    this.freeRoutePrompt = false;
    this.setMode({ kind: "route", focus: this.nearest("route", cands) });
  }

  /** Centre the camera on ``p`` if it is outside the middle of the screen. */
  private revealSpot(p: Pt): void {
    const r = this.el?.getBoundingClientRect();
    if (!r || !r.width) return;
    const s = this.opts.renderer.worldToScreen(p);
    const mx = r.width * 0.2;
    const my = r.height * 0.2;
    if (s.x < mx || s.x > r.width - mx || s.y < my || s.y > r.height - my) this.opts.renderer.centerOn(p);
  }

  /** Tab in build mode: next candidate by distance from the selected settler. */
  private cycleFocus(step: number): void {
    if (!this.mode) return;
    const ref = this.reference();
    const kind = this.mode.kind;
    const cands = [...this.candidates(kind)];
    if (!cands.length) return;
    if (ref) cands.sort((a, b) => dist2(this.spotPos(kind, a)!, ref) - dist2(this.spotPos(kind, b)!, ref));
    const i = this.mode.focus === null ? -1 : cands.indexOf(this.mode.focus);
    this.mode = { kind, focus: cands[(i + step + cands.length) % cands.length]! };
  }

  /** Arrow keys in build mode: the nearest candidate in that screen direction. */
  private moveFocus(a: Action): void {
    const mode = this.mode!;
    const dir = heldDirection(new Set([a]))!;
    const from = mode.focus === null ? null : this.spotPos(mode.kind, mode.focus);
    if (!from) { this.cycleFocus(1); return; }
    const r = this.opts.renderer;
    const f = r.worldToScreen(from);
    let best: { id: number; score: number } | null = null;
    for (const c of this.candidates(mode.kind)) {
      if (c === mode.focus) continue;
      const p = r.worldToScreen(this.spotPos(mode.kind, c)!);
      const dx = p.x - f.x;
      const dy = p.y - f.y;
      const len = Math.hypot(dx, dy);
      const cos = (dx * dir.x + dy * dir.y) / len;
      if (!(cos > 0)) continue;
      const score = len * (2 - cos);
      if (!best || score < best.score) best = { id: c, score };
    }
    if (best) this.mode = { ...mode, focus: best.id };
  }

  /** Mirrors engine construction.builder_required: setup builds (this player's setup,
   * which can outlast the game-wide setup phase once the dice clock starts) or "always". */
  private builderRequired(): boolean {
    if (this.state?.phase === "setup") return true;
    const seat = this.opts.store.seat;
    const me = seat === null ? undefined : this.opts.store.player(seat);
    if (me && !me.setup.done) return true;
    const settlers = this.opts.store.settings["settlers"] as { builder_required?: string } | undefined;
    return settlers?.builder_required === "always";
  }

  /** Knight card, or placing the robber after a 7: pick the hex the robber goes to (the HUD then sends it). */
  startRobber(card: RobberPick = "knight"): void {
    this.robberCard = card;
    if (this.mode?.kind === "robber") return;
    this.toggleMode("robber");
  }

  /** Build ``kind`` at ``target``: build now if a settler stands there (or within
   * ``settlers.build_reach_edges``), else walk one there first. */
  build(kind: ModeKind, target: number): void {
    this.setMode(null);
    if (kind === "robber") { this.opts.onRobber?.(target, this.robberCard); return; }
    if (kind === "attack") { this.attack(target); return; }
    if (kind === "wall") { this.send({ a: "build_wall", vertex: target }); return; }
    const geo = this.geometry();
    const board = this.opts.store.board;
    if (!geo || !board) return;
    const where: Intent = onEdge(kind)
      ? { a: "build", kind: kind as BuildKind, edge: target }
      : { a: "build", kind: kind as BuildKind, vertex: target };
    // Sea routes and fishing boats are built from the network: they never need a settler.
    if (!this.builderRequired() || kind === "route" || kind === "boat") { this.send(where); return; }
    const spots = builderSpots(board, this.opts.store.settings, onEdge(kind), target);
    const pool = this.selectedSettlers().filter((s) => !this.busy(s.id));
    const free = pool.length ? pool : this.mine().filter((s) => !this.busy(s.id));
    const ready = free.find((s) => this.atRest(s) && spots.includes(s.vertex));
    if (ready) {
      this.send({ ...where, settler: ready.id } as Intent);
      return;
    }
    let best: { s: SettlerView; spot: number; d: number } | null = null;
    for (const s of free) {
      const from = geo.vertex[this.frontier(s)]!;
      for (const spot of spots) {
        const d = dist2(from, geo.vertex[spot]!);
        if (!best || d < best.d) best = { s, spot, d };
      }
    }
    if (!best) return;
    this.select([best.s.id]);
    this.move(best.s.id, best.spot, "replace");
    this.pending.set(best.s.id, { kind, target, spots });
  }

  /** The server refused an intent: drop whatever was waiting on it. */
  rejected(intent: Intent | undefined): void {
    if (!intent) return;
    if (intent.a === "move_settler") {
      this.awaiting.delete(intent.settler);
      this.pending.delete(intent.settler);
      this.boarding.delete(intent.settler);
      this.toTrain.delete(intent.settler);
    }
  }

  // ------------------------------------------------------------------ boats
  /** An order while a boat is selected. True when it was for the boat; false hands the
   * click to the settlers (land away from the boat). */
  private boatOrder(p: Pt, slopPx: number): boolean {
    const b = this.myBoats().find((x) => x.id === this.selectedBoat);
    if (!b) { this.selectedBoat = null; return false; }
    const geo = this.geometry();
    if (!geo) return false;
    const hit = this.opts.renderer.pick(p.x, p.y, slopPx);
    if (hit?.kind === "boat") {
      if (this.myBoats().some((x) => x.id === hit.id)) this.selectedBoat = hit.id;
      return true;
    }
    if (hit?.kind === "settler") {
      const s = this.mine().find((x) => x.id === hit.id);
      if (s && s.boat == null) { this.boardWhenThere(s, b); return true; }
    }
    const v = hit?.kind === "vertex" ? hit.id : geo.nearestVertex(this.opts.renderer.screenToWorld(p.x, p.y), 1);
    if (v === null) return true;
    if (!this.isLand(v)) {
      if (v !== stopOf(b)) this.send({ a: "move_boat", boat: b.id, to_vertex: v });
      return true;
    }
    const aboard = this.mine().filter((s) => s.boat === b.id);
    if (aboard.length && this.shoreOf(stopOf(b)).includes(v)) {
      for (const s of aboard) this.send({ a: "leave_boat", settler: s.id, vertex: v });
      return true;
    }
    this.selectedBoat = null;
    return false;
  }

  /** Board ``b`` now if the settler stands on the shore next to it, else walk there first. */
  private boardWhenThere(s: SettlerView, b: BoatView): void {
    const shores = this.shoreOf(stopOf(b));
    if (this.atRest(s) && atRestBoat(b) && shores.includes(s.vertex)) {
      this.send({ a: "board_boat", settler: s.id, boat: b.id });
      return;
    }
    const geo = this.geometry();
    const at = this.settlerAt(s);
    if (!geo || !at || !shores.length) return;
    const near = shores.reduce((x, y) => (dist2(geo.vertex[y]!, at) < dist2(geo.vertex[x]!, at) ? y : x));
    this.pending.delete(s.id);
    if (near !== this.frontier(s)) this.move(s.id, near, "replace");
    this.boarding.set(s.id, b.id);
  }

  private runBoarding(): void {
    for (const [sid, bid] of this.boarding) {
      const s = this.settler(sid);
      const b = this.state?.boats?.find((x) => x.id === bid);
      if (!s || !b || s.boat != null) { this.boarding.delete(sid); continue; }
      if (!this.confirmed(s) || !this.atRest(s) || !atRestBoat(b)) continue;
      this.boarding.delete(sid);
      if (this.shoreOf(b.vertex).includes(s.vertex)) this.send({ a: "board_boat", settler: sid, boat: bid });
    }
  }

  private runPendingBuilds(): void {
    for (const [id, p] of this.pending) {
      const s = this.settler(id);
      if (!s) { this.pending.delete(id); continue; }
      if (!this.confirmed(s)) continue;
      if (!this.atRest(s)) continue;
      this.pending.delete(id);
      if (!p.spots.includes(s.vertex)) continue;
      const intent: Intent = p.kind === "road"
        ? { a: "build", kind: "road", edge: p.target, settler: id }
        : { a: "build", kind: p.kind, vertex: p.target, settler: id };
      this.send(intent);
    }
  }

  /** True once the server has accepted (or forgotten) this settler's last move. */
  private confirmed(s: SettlerView): boolean {
    const aw = this.awaiting.get(s.id);
    if (!aw) return true;
    if (this.frontier(s) === aw.target || s.path.includes(aw.target) || this.opts.now() - aw.at >= FEEL.awaitMs) {
      this.awaiting.delete(s.id);
      return true;
    }
    return false;
  }

  // ------------------------------------------------------------------ pointer
  private pointerDown(e: PointerEvent): void {
    if (this.paused) return;
    this.closeMenu?.();
    const p = this.local(e);
    if (e.pointerType === "touch") {
      this.touch.down(e.pointerId, p, e.timeStamp);
      return;
    }
    this.press = { button: e.button, x: p.x, y: p.y, dragging: false };
    if (e.button === 2) this.rightClick(p, e.shiftKey);
  }

  private pointerMove(e: PointerEvent): void {
    const p = this.local(e);
    if (e.pointerType === "touch") {
      this.touchMove(e.pointerId, p);
      return;
    }
    const r = this.el?.getBoundingClientRect();
    // Only a pointer over the board itself pushes the camera, not one over a HUD panel.
    const overBoard = !!this.el && this.el.contains(e.target as Node | null);
    this.pointer = { x: p.x, y: p.y, inside: overBoard && !!r && p.x >= 0 && p.y >= 0 && p.x <= r.width && p.y <= r.height };
    const pr = this.press;
    if (!pr) return;
    if (!pr.dragging && Math.hypot(p.x - pr.x, p.y - pr.y) > FEEL.dragPx) pr.dragging = true;
    if (!pr.dragging) return;
    if (pr.button === 1) {
      this.opts.renderer.panBy(p.x - pr.x, p.y - pr.y);
      pr.x = p.x;
      pr.y = p.y;
    } else if (pr.button === 0) {
      this.drawBox(pr, p);
    }
  }

  private pointerUp(e: PointerEvent, cancelled = false): void {
    if (e.pointerType === "touch") {
      const tap = this.touch.up(e.pointerId, e.timeStamp, cancelled || this.paused);
      if (tap) this.tap(tap);
      return;
    }
    const pr = this.press;
    this.press = null;
    if (!pr) return;
    const p = this.local(e);
    if (pr.button === 0 && pr.dragging) this.boxSelect(pr, p, e.shiftKey);
    else if (pr.button === 0) this.leftClick(p, e.shiftKey);
    this.box?.remove();
    this.box = null;
  }

  /** Party mode: a click or tap on a pile of cards claims it. */
  private claimPile(p: Pt, slopPx: number): boolean {
    const pile = this.opts.renderer.pickPile?.(p.x, p.y, slopPx) ?? null;
    if (pile === null || this.opts.store.seat === null || this.opts.store.seat === undefined) return false;
    this.send({ a: "claim_cards", token: pile });
    return true;
  }

  private leftClick(p: Pt, shift: boolean): void {
    if (this.mode?.kind !== "robber" && this.claimPile(p, 0)) return;
    const hit = this.opts.renderer.pick(p.x, p.y);
    if (this.mode?.kind === "robber") {
      const h = this.nearestOnScreen("robber", p, FEEL.hexPickPx);
      if (h !== null) this.build("robber", h);
      return;
    }
    if (this.mode?.kind === "attack" || this.mode?.kind === "wall") {
      // Units often stand on what is being chosen: go by the nearest candidate, not by what is on top.
      const spot = this.nearestOnScreen(this.mode.kind, p, FEEL.touchPickPx);
      if (spot !== null) this.build(this.mode.kind, spot);
      return;
    }
    if (this.mode && hit && (hit.kind === "vertex" || hit.kind === "edge")) {
      const want = onEdge(this.mode.kind) ? "edge" : "vertex";
      if (hit.kind === want && this.candidates(this.mode.kind).includes(hit.id)) {
        this.build(this.mode.kind, hit.id);
        return;
      }
    }
    if (hit?.kind === "boat" && this.myBoats().some((b) => b.id === hit.id)) {
      this.selectedBoat = hit.id;
      return;
    }
    if (hit?.kind === "settler" && this.mine().some((s) => s.id === hit.id)) {
      this.selectedBoat = null;
      if (shift && this.selected.includes(hit.id)) this.selected = this.selected.filter((x) => x !== hit.id);
      else this.select([hit.id], shift);
    }
  }

  // ------------------------------------------------------------------ touch
  private touchMove(id: number, p: Pt): void {
    const g = this.touch.move(id, p);
    const r = this.opts.renderer;
    if (g.kind === "pan") r.panBy(g.dx, g.dy);
    else if (g.kind === "pinch") {
      r.panBy(g.dx, g.dy);
      r.zoomAt(g.factor, g.at.x, g.at.y);
    }
  }

  /** One-finger tap: build on a highlighted spot in build mode, pick one of our
   * settlers, or walk / open the build menu there (what right-click does with a mouse). */
  tap(p: Pt): void {
    if (this.paused) return;
    if (this.mode?.kind !== "robber" && this.claimPile(p, FEEL.touchPickPx / 2)) return;
    if (this.mode) {
      const spot = this.nearestOnScreen(this.mode.kind, p, this.mode.kind === "robber" ? FEEL.hexPickPx : FEEL.touchPickPx);
      if (spot !== null) this.build(this.mode.kind, spot);
      return;
    }
    const hit = this.opts.renderer.pick(p.x, p.y, FEEL.touchPickPx);
    if (hit?.kind === "boat" && this.myBoats().some((b) => b.id === hit.id)) {
      this.selectedBoat = hit.id;
      return;
    }
    if (this.selectedBoat !== null && this.boatOrder(p, FEEL.touchPickPx)) return;
    const own = hit?.kind === "settler" ? this.mine().find((s) => s.id === hit.id) : undefined;
    if (own) {
      // First tap: pick it (soldiers standing together go as one). Again: what it can do where it stands.
      if (this.selected.includes(own.id) && this.atRest(own)) this.rightClick(p, false, FEEL.touchPickPx);
      else this.select(own.soldier && this.atRest(own)
        ? this.mine().filter((s) => s.soldier && s.vertex === own.vertex && this.atRest(s)).map((s) => s.id) : [own.id]);
      return;
    }
    this.rightClick(p, false, FEEL.touchPickPx);
  }

  /** The build candidate nearest a screen point, if within ``maxPx``. */
  private nearestOnScreen(kind: ModeKind, p: Pt, maxPx: number): number | null {
    let best: number | null = null;
    let bestD = maxPx * maxPx;
    for (const c of this.candidates(kind)) {
      const w = this.spotPos(kind, c);
      if (!w) continue;
      const d = dist2(this.opts.renderer.worldToScreen(w), p);
      if (d <= bestD) { bestD = d; best = c; }
    }
    return best;
  }

  private doubleClick(e: MouseEvent): void {
    const p = this.local(e);
    const hit = this.opts.renderer.pick(p.x, p.y);
    if (hit?.kind === "settler" && this.selected.includes(hit.id)) this.centerSelected();
  }

  private rightClick(p: Pt, shift: boolean, slopPx = 0): void {
    if (this.selectedBoat !== null && this.boatOrder(p, slopPx)) return;
    const geo = this.geometry();
    if (!geo || !this.selectedSettlers().length && !this.mine().length) return;
    if (!this.selectedSettlers().length) this.select([this.mine()[0]!.id]);
    let hit = this.opts.renderer.pick(p.x, p.y, slopPx);
    // A unit standing on a corner covers what is there (a city, a rival's town): mean the corner.
    const unit = hit?.kind === "settler" ? this.settler(hit.id) : undefined;
    if (unit && this.atRest(unit)) hit = { kind: "vertex", id: unit.vertex };
    if (hit?.kind === "boat") {
      // Settlers right-clicked onto an own boat walk to the shore next to it and go aboard.
      const b = this.myBoats().find((x) => x.id === hit.id);
      if (b) for (const s of this.selectedSettlers()) if (s.boat == null) this.boardWhenThere(s, b);
      return;
    }
    const world = this.opts.renderer.screenToWorld(p.x, p.y);
    const items: MenuItem[] = [];
    let walkTo: number | null = null;
    if (hit?.kind === "vertex") {
      walkTo = hit.id;
      for (const kind of ["settlement", "city", "megacity", "boat"] as const) {
        if (this.candidates(kind).includes(hit.id)) items.push({ label: kind, run: () => this.build(kind, hit.id) });
      }
      const sel = this.selectedSettlers();
      const goIn = this.canShelter(hit.id, sel);
      if (goIn.length) items.push({ label: "shelter", run: () => this.toggleShelter(goIn) });
      const out = sel.filter((s) => s.sheltered && s.vertex === hit.id);
      if (out.length) items.push({ label: "unshelter", run: () => this.toggleShelter(out) });
      if (warOn(this.opts.store.settings)) this.warItemsAtVertex(hit.id, this.withArmy(sel, slopPx), items);
    } else if (hit?.kind === "edge") {
      const [a, b] = this.opts.store.board!.edges[hit.id]!.v;
      walkTo = dist2(geo.vertex[a]!, world) <= dist2(geo.vertex[b]!, world) ? a : b;
      for (const kind of ["road", "route"] as const) {
        if (this.candidates(kind).includes(hit.id)) items.push({ label: kind, run: () => this.build(kind, hit.id) });
      }
      const soldiers = this.withArmy(this.selectedSettlers(), slopPx).filter((x) => x.soldier).map((x) => x.id);
      const me = this.opts.store.seat;
      if (soldiers.length && warOn(this.opts.store.settings)) {
        const road = this.state?.roads.find((r) => r.edge === hit.id);
        const route = this.state?.routes?.find((r) => r.edge === hit.id);
        const piece = road ? "road" : route ? "route" : null;
        if (piece && (road ?? route)!.seat !== me) {
          const early = this.warBlock();
          const edge = hit.id;
          items.push({ label: "cut", run: () => this.send({ a: "soldier_target", soldiers, kind: piece, target: edge }),
                       ...(early ? { blocked: early } : {}) });
        }
      }
    } else {
      walkTo = geo.nearestVertex(world, 1);
    }
    const land = walkTo !== null && this.opts.store.board!.vertices[walkTo]!.hexes
      .some((h) => this.opts.store.board!.hexes[h]?.land);
    if (!land) walkTo = null;
    // Everyone chosen already stands there: nowhere to walk.
    if (unit && this.selectedSettlers().every((s) => this.atRest(s) && s.vertex === walkTo)) walkTo = null;
    if (!items.length || !this.opts.showMenu) {
      if (walkTo !== null) this.walkTo(walkTo, shift);
      return;
    }
    const target = walkTo;
    if (target !== null) items.unshift({ label: "walk", run: () => this.walkTo(target, shift) });
    this.openMenu(p, items);
  }

  private openMenu(p: Pt, items: MenuItem[]): void {
    const close = this.opts.showMenu!(p.x, p.y, items.map((it) => ({
      ...it, run: () => { this.closeMenu = null; it.run(); },
    })));
    this.closeMenu = () => { close(); this.closeMenu = null; };
  }

  /** Touch has no way to box-select an army: with no soldier picked, orders go to all of them. */
  private withArmy(sel: SettlerView[], slopPx: number): SettlerView[] {
    if (slopPx === 0 || sel.some((s) => s.soldier)) return sel;
    return [...sel, ...army(this.state, this.opts.store.seat)];
  }

  private drawBox(a: Pt, b: Pt): void {
    if (!this.el) return;
    if (!this.box) {
      this.box = document.createElement("div");
      this.box.className = "select-box";
      this.el.appendChild(this.box);
    }
    Object.assign(this.box.style, {
      left: `${Math.min(a.x, b.x)}px`, top: `${Math.min(a.y, b.y)}px`,
      width: `${Math.abs(a.x - b.x)}px`, height: `${Math.abs(a.y - b.y)}px`,
    });
  }

  private boxSelect(a: Pt, b: Pt, add: boolean): void {
    if (!this.geometry()) return;
    const [x0, x1] = [Math.min(a.x, b.x), Math.max(a.x, b.x)];
    const [y0, y1] = [Math.min(a.y, b.y), Math.max(a.y, b.y)];
    const inside = this.mine().filter((s) => {
      const at = this.settlerAt(s);
      if (!at) return false;
      const p = this.opts.renderer.worldToScreen(at);
      return p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y <= y1;
    });
    if (inside.length) this.select(inside.map((s) => s.id), add);
  }

  // ------------------------------------------------------------------ per frame
  /** Call once per animation frame with the real elapsed time. */
  tick(dtMs: number): void {
    const mine = this.mine();
    this.selected = this.selected.filter((id) => mine.some((s) => s.id === id));
    if (!this.selected.length && mine.length) this.selected = [mine[0]!.id];
    this.watchRobberChoice();
    if (this.mode) this.refreshMode();
    this.watchSetupRoad();
    this.watchFreeRoads();
    this.watchFreeRoutes();
    this.cameraKeys(dtMs);
    this.edgePush(dtMs);
    if (!this.mode) this.walkKeys();
    if (this.selectedBoat !== null && !this.myBoats().some((b) => b.id === this.selectedBoat)) this.selectedBoat = null;
    this.runPendingBuilds();
    this.runBoarding();
    this.runToTrain();
    this.pushOverlays();
  }

  /** Leave the robber pick mode for a 7 once this player's choice is over (placed, or the time ran out). */
  private watchRobberChoice(): void {
    if (this.mode?.kind !== "robber" || this.robberCard !== "seven") return;
    if (this.state?.robber_choice?.seat !== this.opts.store.seat) this.setMode(null);
  }

  private cameraKeys(dtMs: number): void {
    let x = 0;
    let y = 0;
    for (const a of this.held) {
      const d = CAMERA[a];
      if (d) { x += d.x; y += d.y; }
    }
    if (x || y) {
      const k = (FEEL.cameraKeyPxPerS * dtMs) / 1000;
      this.opts.renderer.panBy(x * k, y * k);
    }
  }

  private edgePush(dtMs: number): void {
    if (!this.pointer.inside || this.press || !this.el) return;
    const r = this.el.getBoundingClientRect();
    const { x, y } = this.pointer;
    const e = FEEL.edgePushPx;
    const dx = x < e ? 1 : x > r.width - e ? -1 : 0;
    const dy = y < e ? 1 : y > r.height - e ? -1 : 0;
    if (dx || dy) {
      const k = (FEEL.edgePushPxPerS * dtMs) / 1000;
      this.opts.renderer.panBy(dx * k, dy * k);
    }
  }

  private pushOverlays(): void {
    const o: Overlays = { selectedSettlers: this.selectedBoat === null ? this.selected : [], selectedBoat: this.selectedBoat };
    if (this.mode) {
      const cands = this.candidates(this.mode.kind);
      const seat = this.opts.store.seat;
      if (seat !== null) o.colour = this.opts.store.colourOf(seat);
      if (this.mode.kind === "robber") {
        o.hexes = cands; o.focusHex = this.mode.focus;
        const guarded = this.state?.guard?.hexes ?? [];
        if (guarded.length) o.guardedHexes = guarded;
      }
      else if (this.mode.kind === "attack" || this.mode.kind === "wall") {
        const f = this.mode.focus;
        o.aim = this.mode.kind;
        o.vertices = cands.filter((c) => c >= 0);
        o.edges = cands.filter((c) => c < 0).map(edgeTarget);
        if (f !== null && f >= 0) o.focusVertex = f;
        else if (f !== null) o.focusEdge = edgeTarget(f);
      }
      else if (onEdge(this.mode.kind)) { o.edges = cands; o.focusEdge = this.mode.focus; }
      else { o.vertices = cands; o.focusVertex = this.mode.focus; o.focusKind = this.mode.kind as Overlays["focusKind"]; }
    }
    const key = JSON.stringify(o);
    if (key !== this.overlayKey) {
      this.overlayKey = key;
      this.opts.renderer.setOverlays(o);
    }
  }
}

/** Where a boat ends up: the end of its course, or where it stands. */
function stopOf(b: BoatView): number {
  return b.path.length ? b.path[b.path.length - 1]! : b.step ? b.step.to_v : b.vertex;
}

function atRestBoat(b: BoatView): boolean {
  return !b.step && b.path.length === 0;
}
