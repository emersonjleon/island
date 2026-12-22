// Wire protocol (proto 1). Shapes follow docs/STAGE1_PLAN.md §4.3 and the golden
// fixtures in protocol/fixtures, which src/state/store.test.ts feeds through the store.

export const PROTO = 1;

export type Resource = "lumber" | "brick" | "wool" | "grain" | "ore" | "fish";
export type ResMap = Partial<Record<Resource, number>>;
export type BuildKind = "road" | "settlement" | "city" | "megacity" | "route" | "boat";
/** Pieces that go on an edge (the rest go on a vertex). */
export const EDGE_KINDS: readonly BuildKind[] = ["road", "route"];
export type Terrain = "forest" | "pasture" | "fields" | "hills" | "mountains" | "desert";

export interface HexInfo { id: number; q: number; r: number; land: boolean; terrain: Terrain | null; token: number | null }
export interface VertexInfo { id: number; q: number; r: number; c: "N" | "S"; hexes: number[]; adj_v: number[]; adj_e: number[] }
export interface EdgeInfo { id: number; v: [number, number]; hexes: number[] }
export interface HarborInfo { edge: number; vertices: number[]; resource: Resource | null; ratio: number }

export interface BoardMsg {
  t: "board";
  hexes: HexInfo[];
  vertices: VertexInfo[];
  edges: EdgeInfo[];
  fishing: { hex: number; token: number | null }[];
  harbors: HarborInfo[];
  robber_start: number | null;
  /** Growing sight: only the hexes this player has seen are listed. */
  partial?: boolean;
}

/** Board pieces newly seen, as in a ``revealed`` event (shaped like the board message). */
export type BoardParts = Pick<BoardMsg, "hexes" | "vertices" | "edges" | "fishing" | "harbors">;

export interface SettlerStep { edge: number; from_v: number; to_v: number; t0: number; t1: number }
export interface SettlerView { id: number; seat: number; vertex: number; path: number[]; step: SettlerStep | null;
  /** Aboard this fishing boat (its vertex is the boat's). */
  boat?: number | null;
  /** Inside its own building (war ground work): it does not work or guard. */
  sheltered?: boolean;
  /** A soldier (war): it fights and never builds or gathers. */
  soldier?: boolean }
/** A fishing boat out at sea: sails from sea corner to sea corner like a settler walks. */
export interface BoatView { id: number; seat: number; vertex: number; path: number[]; step: SettlerStep | null }
export interface ConstructionView {
  id: number; seat: number; kind: BuildKind; target: number; builder: number | null; t0: number; t1: number; paid: ResMap; setup?: boolean;
}
export interface PlayerView {
  seat: number; name: string; colour: string;
  pieces: Partial<Record<BuildKind, number>>;
  setup: { remaining: Partial<Record<BuildKind, number>>; done: boolean; settlements_built: number };
  settlers: number[];
  hand?: ResMap; hand_count?: number; points?: number;
  /** Stage 2: the player gave up (their pieces stay, they no longer play). */
  resigned?: boolean;
}
export interface BuildableSets { roads: number[]; settlements: number[]; cities: number[]; megacities?: number[]; routes?: number[]; boats?: number[];
  /** Sea routes the viewer may still start at no cost (``navigation.segments_per_purchase``). */
  free_routes?: number }

export interface ConflictView {
  hp?: Record<string, number>;
  targets?: Record<string, { kind: string; target: number }>;
  training?: Record<string, { done: number; soldier: boolean }>;
  plunder?: Record<string, number>;
  /** War: vertices whose building has a Wall, and truces (vertex -> until). */
  walls?: number[];
  truce?: Record<string, number>;
  /** Client only: attacks announced to this player (``attack_warning``), newest last. */
  warnings?: AttackWarningView[];
}

export interface AttackWarningView { by: number; seat: number; kind: string; target: number; arrive: number }

export interface GameStateView {
  phase: "setup" | "running" | "finished";
  now: number;
  viewer: number | null;
  bank: ResMap;
  players: PlayerView[];
  buildings: { kind: BuildKind; seat: number; vertex: number }[];
  roads: { edge: number; seat: number }[];
  /** Sea routes (only in games with ``navigation.enabled``). */
  routes?: { edge: number; seat: number }[];
  /** Fishing boats (only in games with ``navigation.enabled``). */
  boats?: BoatView[];
  settlers: SettlerView[];
  constructions: ConstructionView[];
  robber: number | null;
  clock_started: boolean;
  next_roll_at: number | null;
  last_roll: number[] | null;
  dice_history: number[];
  winner: number | null;
  finished_at: number | null;
  /** Stage 2. Lengths are keyed by seat (as a string). */
  longest_road?: { holder: number | null; lengths: Record<string, number> };
  /** Longest Sea Route: roads and sea routes together, crossing the sea at least once. */
  longest_sea_route?: { holder: number | null; lengths: Record<string, number> };
  /** Islands design: island index (as a string) -> the seat holding its dominion (empty object when not played). */
  dominion?: { holders?: Record<string, number> };
  /** Stage 2: development cards and Largest Army. */
  dev_cards?: DevCardsView;
  /** Stage 2: open offers on the player trade board, oldest first. */
  trade_board?: { offers: TradeOffer[] };
  /** Stage 2: score history and dice production per seat (as a string), where visible. */
  stats?: StatsView;
  /** Why the game ended (set once finished). */
  end_reason?: "target" | "resign" | "time" | "mission" | null;
  /** Story mode: the mission and its objectives (empty object in ordinary games). */
  mission?: import("../state/mission").MissionView | Record<string, never>;
  buildable?: BuildableSets;
  /** Stage 3: the map rule, and for players under fog the hexes seen and in sight now. */
  visibility?: { map: string; hidden_numbers: boolean; seen?: number[]; in_sight?: number[] };
  /** Stage 3: each player's age and research in progress (when ages are on). */
  ages?: import("../state/ages").AgesView;
  /** Dice deck games: cards left in the deck (empty object when the game rolls dice). */
  dice_deck?: { left?: number };
  /** Stage 3 (``robber.move_on_seven = player``): who is placing the robber after a 7, and until when (empty when nobody). */
  robber_choice?: { seat?: number; until?: number };
  largest_population?: import("../state/ages").PopulationView;
  /** Stage 3 (``clock.host_pause``): the creator's pause. ``host``: the seat that may pause (null when off);
   * ``at``: game ms it started; ``limit_ms``: real ms after which it ends by itself (null: no limit). */
  pause?: PauseView;
  /** Party mode: the cards lying on the hexes, by pile id (empty object when the game is not a party). */
  party?: { piles?: Record<string, PartyPile> };
  /** Hexes the raider may not enter: a settler stands guard on a corner (``settlers.block_robber``). */
  guard?: { hexes?: number[] };
  /** War: life of what is damaged ("u<settler>", "road:<edge>", "route:<edge>"), soldiers' targets,
   * training under way (settler id -> when it is ready) and plunders (vertex -> since). */
  conflict?: ConflictView;
}

/** Party mode: ``cards`` of ``resource`` on ``hex``; ``stake``: seat (as a string) -> cards its buildings put there. */
export interface PartyPile { hex: number; resource: string; cards: number; stake: Record<string, number>; expires_at: number }

export interface PauseView { paused: boolean; by: number | null; at: number | null; limit_ms: number | null; host: number | null }

/** ``timeline``: [game ms, points] whenever the score changed; ``produced``: cards from dice. */
export interface StatsView { timeline: Record<string, [number, number][]>; produced: Record<string, ResMap> }

/** One engine event as the server sends it to this audience (already redacted). */
export type GameEvent = { k: string; at?: number; [field: string]: unknown };

export interface WelcomeMsg { t: "welcome"; game: string; seat: number | null; proto: number; settings: Record<string, unknown> }
export interface StateMsg { t: "state"; seq: number; now: number; state: GameStateView; resumed?: boolean }
export interface EventsMsg { t: "events"; seq: number; now: number; events: GameEvent[] }
export interface AckMsg { t: "ack"; cid: string }
export interface RejectMsg { t: "reject"; cid: string | null; code: string; params: Record<string, unknown> }
export interface NoticeMsg { t: "notice"; code: string; params: Record<string, unknown> }
export interface PongMsg { t: "pong"; c: number | null; now: number }
/** Chat lines (not game state): history on connect, then each new line. See src/chat/model.ts. */
export interface ChatMsg { t: "chat"; msgs: unknown[]; history?: boolean }

/** A seat's connection came or went (others' sockets; spectators never count). */
export interface PresenceMsg { t: "presence"; seat: number; online: boolean }
export type ServerMsg = WelcomeMsg | BoardMsg | StateMsg | EventsMsg | AckMsg | RejectMsg | NoticeMsg | PongMsg | ChatMsg
  | PresenceMsg;

export type Intent =
  | { a: "move_settler"; settler: number; to_vertex: number; mode: "replace" | "append" }
  | { a: "move_boat"; boat: number; to_vertex: number }
  | { a: "board_boat"; settler: number; boat: number }
  | { a: "leave_boat"; settler: number; vertex: number }
  | { a: "build"; kind: BuildKind; vertex?: number; edge?: number; settler?: number }
  | { a: "cancel_build"; construction: number }
  | { a: "pause" }
  | { a: "claim_cards"; token: number }
  | { a: "shelter_settler"; settler: number; inside: boolean }
  | { a: "train_soldier"; settler: number; soldier: boolean }
  | { a: "soldier_target"; soldiers: number[]; kind: "road" | "route" | "plunder" | "siege" | "none"; target?: number | null }
  | { a: "build_wall"; vertex: number }
  | { a: "resume" }
  | { a: "bank_trade"; give: ResMap; get: ResMap }
  | { a: "buy_dev_card"; tier?: number }
  | { a: "buy_settler"; vertex?: number }
  | { a: "advance_age" }
  | { a: "cancel_age" }
  | { a: "move_robber"; hex: number; victim?: number }
  | { a: "play_dev_card"; card: DevCardKind; hex?: number; victim?: number; resources?: Resource[]; resource?: Resource }
  | { a: "post_offer"; give: ResMap; get: ResMap; to?: number[] }
  | { a: "cancel_offer"; offer: number }
  | { a: "accept_offer"; offer: number }
  | { a: "resign" };

export type DevCardKind = "knight" | "victory_point" | "road_building" | "year_of_plenty" | "monopoly"
  | "veteran_knight" | "fishing_fleet" | "merchant" | "causeway" | "bountiful_harvest"
  | "elite_knight" | "architect" | "great_market" | "tribute";
/** One of the viewer's own cards: when it was bought (game ms, and dice rolls so far). */
export interface DevCard { kind: DevCardKind; at?: number; roll?: number; tier?: number }
export interface DevCardsPlayer {
  knights: number;
  count?: number;
  cards?: DevCard[];
  last_play?: { at: number; roll: number } | null;
  free_roads?: number;
  /** Effects on (fishing fleet, merchant, great market, architect): kind -> rolls left. Public. */
  effects?: Partial<Record<DevCardKind, number>>;
  /** Advanced developments on: cards per tier ("1", "2", "3"), when the count is shown. */
  tiers?: Record<string, number>;
}
/** An offer on the trade board: ``seat`` gives ``give`` for ``get``. */
/** ``to``: the only seats that may accept it (stage 3 private offers; null or missing: anyone). */
export interface TradeOffer { id: number; seat: number; give: ResMap; get: ResMap; at: number; expires_at: number | null; to?: number[] | null }
export interface DevCardsView { deck_left: number; army: number | null; players: Record<string, DevCardsPlayer>; decks_left?: Record<string, number> }

const KINDS = new Set(["welcome", "board", "state", "events", "ack", "reject", "notice", "pong", "chat", "presence"]);

export function parseServerMsg(data: string): ServerMsg | null {
  try {
    const msg = JSON.parse(data) as { t?: unknown };
    return typeof msg.t === "string" && KINDS.has(msg.t) ? (msg as ServerMsg) : null;
  } catch {
    return null;
  }
}
