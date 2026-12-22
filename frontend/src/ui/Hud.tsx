// The game HUD: DOM panels over the canvas (dice clock, players, hand and build
// buttons, bank trade, event log, notices, game over, key settings). It reads the
// store and sends intents; it never changes game state itself.
import type { TFunction } from "i18next";
import { render } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

import type { Action, Bindings } from "../input/bindings";
import type { ModeInfo } from "../input/controller";
import type { LinkInfo } from "../net/connection";
import type { BuildKind, Intent, Resource } from "../protocol/types";
import { playerColour } from "../render2d/palette";
import type { GameStore } from "../state/store";
import "./hud.css";
import { cardCount, devPlayer, knightVictims, type RobberPick } from "../state/devcards";
import { ChatPanel, ChatToggle, type GameChat } from "../chat/ChatDock";
import { DevCardsDialog, VictimDialog } from "./DevCards";
import { Dialog, useEscape } from "./Dialog";
import { GuidePanel, HelpDialog } from "./Guide";
import { CostPips, Die, ResChips, ResIcon, TradeArrow } from "./icons";
import { KeySettings } from "./KeySettings";
import { ResignDialog, StatsDialog, StatsPanel } from "./Stats";
import { othersOffers, playerTradesOn } from "../state/tradeboard";
import { advanceBlock, ageStep, agePlayer, agesOn, populationHolder, unlockAge } from "../state/ages";
import { buySettlerBlock, gatherNumbers, settlerLimit, settlersStay } from "../state/settlers";
import { missionOf, scoreMatters } from "../state/mission";
import { MissionOver, MissionPanel, SceneDialog, type StoryConfig } from "./Story";
import { TradeBoard } from "./TradeBoard";
import { clockText } from "../state/stats";
import { userGender } from "../i18n/gender";
import {
  MANY_PLAYERS, RESOURCES, canAfford, checkTrade, costOf, countdownShare, errorText, formatRes, handTotal, logLine,
  rollInterval, victoryTarget, visibleScoreSeats, prettyCombo, type LogLine,
} from "./model";

export interface HudControls {
  /** Run an input action (build buttons call build_road etc.). */
  action(a: Action): void;
  /** Pause keyboard input while a dialog is open. */
  setPaused(paused: boolean): void;
  setBindings(b: Bindings): void;
  /** Show the whole island; with several islands, switch between the starting island and the whole map. */
  fitView(): void;
  /** What the camera button shows next ("home", "all"), or null on a single island. */
  nextFit?(): "home" | "all" | null;
  /** Knight card (or veteran / elite knight): let the player pick the robber's hex on the board. */
  startRobber(card?: RobberPick): void;
}

export interface HudProps {
  store: GameStore;
  t: TFunction;
  now: () => number;
  send: (intent: Intent) => string | null;
  controls: HudControls;
  bindings: Bindings;
  csrfToken: string;
  lobbyUrl: string;
  /** The full rules page ("How to play"). */
  helpUrl?: string;
  /** Reconnect now instead of waiting for the next attempt. */
  reconnect?: () => void;
  /** A touch screen is the main pointer: show touch help, hide keyboard-only bits. */
  touch?: boolean;
  /** Story mode: the words of the mission being played. */
  story?: StoryConfig;
  /** The players' chat (button by the camera buttons, panel over the board). */
  chat?: GameChat;
}

/** What the page feeds the HUD from outside the store. */
export interface HudFeed {
  link: string;
  /** Reconnection attempts and when the next one starts (see net/connection). */
  linkInfo?: LinkInfo;
  mode: ModeInfo | null;
}

export interface HudHandle {
  setLink(link: string, info?: LinkInfo): void;
  setMode(mode: ModeInfo | null): void;
  notify(code: string, params?: Record<string, unknown>): void;
  /** Pop up an already translated line. */
  notifyText(text: string): void;
  openTrade(): void;
  /** The player picked the robber's hex for a knight: play it (asking whom to rob if needed). */
  robberPicked(hex: number, card?: RobberPick): void;
  /** Buy a development card (keyboard shortcut). */
  buyCard(): void;
  /** Buy a settler (keyboard shortcut; settlers variation). */
  buySettler(): void;
}

const LOG_KEEP = 50;
const NOTICE_MS = 4000;
const TICK_MS = 200;

type Notice = { id: number; text: string };

export function mountHud(el: HTMLElement, props: HudProps): HudHandle {
  const handle: HudHandle = {
    setLink: () => {}, setMode: () => {}, notify: () => {}, notifyText: () => {}, openTrade: () => {}, robberPicked: () => {}, buyCard: () => {}, buySettler: () => {},
  };
  render(<Hud {...props} handle={handle} />, el);
  return handle;
}

function Hud(props: HudProps & { handle: HudHandle }) {
  const { store, t, handle } = props;
  const [, setVersion] = useState(0);
  const [, setClock] = useState(0);
  const [feed, setFeed] = useState<HudFeed>({ link: "connecting", mode: null });
  const [log, setLog] = useState<LogLine[]>([]);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [dialog, setDialog] = useState<"trade" | "keys" | "dev" | "stats" | "resign" | "fullscreen" | "help" | "story" | null>(null);
  const [overHidden, setOverHidden] = useState(false);
  const [victim, setVictim] = useState<{ hex: number; victims: number[]; card: RobberPick } | null>(null);
  const [bindings, setBindings] = useState(props.bindings);

  useEffect(() => {
    let seq = -1;
    const name = (seat: number) => store.player(seat)?.name ?? "?";
    const off = store.subscribe(() => {
      setVersion((v) => v + 1);
      if (store.seq !== seq && store.lastEvents.length) {
        const lines = store.lastEvents.map((ev) => logLine(t, ev, name, store.seat)).filter((l): l is LogLine => !!l);
        if (lines.length) setLog((old) => [...old, ...lines].slice(-LOG_KEEP));
        // A build of yours that stops is easy to miss in the log: pop it up too.
        for (const ev of store.lastEvents) {
          // Chosen to place the robber after a 7: go straight to picking its hex.
          if (ev.k === "robber_choice" && ev.seat === store.seat && store.state?.phase === "running") props.controls.startRobber("seven");
          if (ev.k === "construction_cancelled" && ev.seat === store.seat && ev.reason !== "cancelled") {
            const line = logLine(t, ev, name, store.seat);
            if (line) handle.notifyText(line.text);
          }
        }
      }
      seq = store.seq;
    });
    const timer = setInterval(() => setClock((c) => c + 1), TICK_MS);
    return () => { off(); clearInterval(timer); };
  }, [store, t]);

  useEffect(() => {
    let next = 0;
    let lost = false;
    handle.setLink = (link, info) => {
      setFeed((f) => ({ ...f, link, linkInfo: info }));
      if (link === "closed" && store.state) lost = true;
      if (link === "open" && lost) {
        lost = false;
        handle.notify("net.reconnected");
      }
    };
    handle.setMode = (mode) => setFeed((f) => ({ ...f, mode }));
    handle.notifyText = (text) => {
      const id = ++next;
      setNotices((n) => [...n.slice(-2), { id, text }]);
      setTimeout(() => setNotices((n) => n.filter((x) => x.id !== id)), NOTICE_MS);
    };
    handle.notify = (code, params) => handle.notifyText(errorText(t, code, params));
    handle.openTrade = () => setDialog((d) => (d === "trade" ? null : "trade"));
    handle.buyCard = () => props.send({ a: "buy_dev_card" });
    handle.buySettler = () => {
      const why = buySettlerBlock(store.settings, store.state, store.seat);
      if (why && why !== "settler.not_available") handle.notify(why, why === "settler.max" ? { max: settlerLimit(store.settings, store.state, store.seat) } : {});
      else if (!why) props.send({ a: "buy_settler" });
    };
    handle.robberPicked = (hex, card = "knight") => {
      const s = store.state;
      const seat = store.seat;
      if (!s || seat === null || !store.board) return;
      const steals = card !== "seven" || sevenSteal(store.settings) > 0;
      const robbable = steals ? knightVictims(store.board, s, hex, seat, store.settings).filter((v) => (store.player(v)?.hand_count ?? 1) > 0) : [];
      const victim = robbable.length ? { victim: robbable[0] } : {};
      if (robbable.length > 1) setVictim({ hex, victims: robbable, card });
      else props.send(card === "seven" ? { a: "move_robber", hex, ...victim } : { a: "play_dev_card", card, hex, ...victim });
    };
  }, [handle, t, store, props]);

  const s = store.state;
  const story = missionOf(s) ? props.story : undefined;
  // A mission starts paused: its opening scene shows until the player goes ahead.
  const opening = !!story && !!s?.pause?.paused && s.pause.at === 0 && s.pause.by === store.seat;
  useEffect(() => props.controls.setPaused(dialog !== null || victim !== null || opening), [dialog, victim, opening, props.controls]);

  const seated = store.seat !== null;
  const finished = s?.phase === "finished";
  const resigned = seated && !!store.player(store.seat!)?.resigned;
  const playing = seated && !finished && !resigned;
  // Only the game's creator may pause it (stage 3, clock.host_pause).
  const canPause = !!s && seated && !finished && feed.link === "open" && !s.pause?.paused
    && s.pause?.host !== null && s.pause?.host !== undefined && s.pause.host === store.seat;
  return (
    <div class={props.touch ? "hud touch" : "hud"}>
      <div class="hud-top-left">
        <DiceClock {...props} feed={feed} onResults={finished && overHidden ? () => setOverHidden(false) : undefined} />
        {s && story && !opening && <MissionPanel store={store} story={story} t={t} onHelp={() => setDialog("help")} onStory={() => setDialog("story")} />}
        {s && !story && <GuidePanel store={store} t={t} touch={!!props.touch} onHelp={() => setDialog("help")} />}
      </div>
      {s && (
        <Scores {...props} onStats={() => setDialog("stats")} onResign={playing ? () => setDialog("resign") : undefined}
                onPause={canPause ? () => props.send({ a: "pause" }) : undefined} />
      )}
      <div class="hud-bottom">
        <div class="hud-slot-log">{s && <Log t={t} lines={log} />}</div>
        <div class="hud-slot-hand">
          {s && playing && (
            <HandBar {...props} mode={feed.mode} devOpen={dialog === "dev"} onTrade={() => setDialog("trade")} onKeys={() => setDialog("keys")} onDev={() => setDialog("dev")} />
          )}
          {s && resigned && !finished && (
            <div class="hud-spectator hud-resigned">
              {t("hud:resign.done")} <a href={props.lobbyUrl}>{t("hud:resign.back")}</a>
            </div>
          )}
          {!seated && s && <div class="hud-spectator">{t("hud:spectator")}</div>}
        </div>
        <div class="hud-slot-camera">
          {s && <CameraButtons {...props} bindings={bindings} onFullscreenHelp={() => setDialog("fullscreen")} />}
          {s && props.chat && <ChatToggle chat={props.chat} t={t} />}
        </div>
      </div>
      {s && props.chat && <ChatPanel chat={props.chat} t={t} touch={!!props.touch} />}
      {s && !finished && feed.link !== "open" && <LinkBanner t={t} feed={feed} now={Date.now()} reconnect={props.reconnect} />}
      <div class="hud-notices" aria-live="polite">
        {notices.map((n) => <div key={n.id} class="hud-notice">{n.text}</div>)}
      </div>
      {dialog === "fullscreen" && <FullscreenHelp t={t} onClose={() => setDialog(null)} />}
      {dialog === "help" && s && (
        <HelpDialog store={store} t={t} touch={!!props.touch} helpUrl={props.helpUrl ?? "/how-to-play/"} onClose={() => setDialog(null)} />
      )}
      {dialog === "stats" && s && <StatsDialog store={store} t={t} now={props.now} onClose={() => setDialog(null)} />}
      {dialog === "resign" && s && playing && (
        <ResignDialog t={t} onClose={() => setDialog(null)} onConfirm={() => { props.send({ a: "resign" }); setDialog(null); }} />
      )}
      {dialog === "trade" && s && playing && <TradeDialog {...props} onClose={() => setDialog(null)} />}
      {dialog === "dev" && s && playing && (
        <DevCardsDialog store={store} t={t} now={props.now} send={props.send}
                        startRobber={(card) => props.controls.startRobber(card)} onClose={() => setDialog(null)} />
      )}
      {victim && s && (
        <VictimDialog store={store} t={t} hex={victim.hex} victims={victim.victims} card={victim.card} send={props.send} onClose={() => setVictim(null)} />
      )}
      {dialog === "keys" && (
        <KeySettings
          t={t} bindings={bindings} csrfToken={props.csrfToken}
          onChange={(b) => { setBindings(b); props.controls.setBindings(b); }}
          onClose={() => setDialog(null)}
        />
      )}
      {opening && !finished && feed.link === "open" && (
        <SceneDialog story={story} t={t} startKey="hud:story.start" onDone={() => props.send({ a: "resume" })} />
      )}
      {dialog === "story" && story && !opening && (
        <SceneDialog story={story} t={t} startKey="hud:help.close" onDone={() => setDialog(null)} />
      )}
      {finished && !overHidden && (story
        ? <MissionOver store={store} story={story} t={t} csrfToken={props.csrfToken} storyUrl={props.lobbyUrl} onHide={() => setOverHidden(true)} />
        : <GameOver {...props} onHide={() => setOverHidden(true)} />)}
    </div>
  );
}

// ------------------------------------------------------------------ connection
/** Shown while a game page has lost its connection: the game goes on without you. */
function LinkBanner({ t, feed, now, reconnect }: { t: TFunction; feed: HudFeed; now: number; reconnect?: () => void }) {
  const info = feed.linkInfo;
  const wait = info?.retryAt ? Math.max(0, Math.ceil((info.retryAt - now) / 1000)) : null;
  return (
    <div class="hud-offline" role="status">
      <strong>{t("hud:net.lost")}</strong>{" "}
      <span>{wait === null ? t("hud:net.trying") : t("hud:net.retryIn", { count: wait, attempt: info?.attempt ?? 1 })}</span>
      {reconnect && wait !== null && <button type="button" class="primary" onClick={reconnect}>{t("hud:net.retryNow")}</button>}
    </div>
  );
}

// ------------------------------------------------------------------ dice clock
function DiceClock(props: HudProps & { feed: HudFeed; onResults?: () => void }) {
  const { store, t, now, feed } = props;
  const s = store.state;
  let body;
  if (feed.link !== "open") {
    body = <span>{t(feed.link === "connecting" && !s ? "connecting" : "reconnecting")}</span>;
  } else if (!s) {
    body = <span>{t("loading")}</span>;
  } else if (s.pause?.paused) {
    body = <PauseBanner {...props} />;
  } else if (feed.mode) {
    const help = !feed.mode.count ? "input:mode.none" : feed.mode.kind === "robber" ? "input:mode.robberHelp"
      : feed.mode.prompt ? (props.touch ? "input:mode.setupRoadTouch" : "input:mode.setupRoadHelp")
      : props.touch ? "input:mode.touchHelp" : "input:mode.help";
    const title = feed.mode.prompt ? "input:mode.setupRoad" : feed.mode.free ? "input:mode.freeRoad" : `input:mode.${feed.mode.kind}`;
    const choice = s.robber_choice;
    const choiceSecs = feed.mode.kind === "robber" && choice?.seat === store.seat && choice.until !== undefined
      ? Math.max(0, Math.ceil((choice.until - now()) / 1000)) : null;
    body = (
      <>
        <span class={`hud-mode mode-${feed.mode.kind}${feed.mode.prompt || feed.mode.free ? " prompt" : ""}`}>
          <strong>{t(title, { count: feed.mode.free ?? 0 })}{choiceSecs !== null && ` (${choiceSecs} s)`}</strong> <span>{t(help)}</span>
        </span>
        <button type="button" class="hud-cancel" onClick={() => props.controls.action("cancel")}>{t("hud:action.cancel")}</button>
      </>
    );
  } else if (s.phase === "finished") {
    body = (
      <>
        <span>{t("status.finished")}</span>
        {props.onResults && <button type="button" class="primary" onClick={props.onResults}>{t("hud:over.results")}</button>}
      </>
    );
  } else if (!s.clock_started) {
    body = <span>{t("status.setup")}</span>;
  } else {
    const n = now();
    const share = countdownShare(s.next_roll_at, n, rollInterval(store.settings));
    const secs = s.next_roll_at === null ? 0 : Math.max(0, Math.ceil((s.next_roll_at - n) / 1000));
    const timeLeft = timeLimitLeft(store.settings, n);
    const choice = s.robber_choice;
    body = (
      <>
        <Ring share={share} label={String(secs)} title={t("hud:dice.next")} />
        {s.last_roll && (
          <span class="hud-dice" title={t("hud:dice.last")}>
            {s.last_roll.map((d, i) => <Die key={i} value={d} />)}
            <strong class="hud-sum">{s.last_roll.reduce((a, b) => a + b, 0)}</strong>
          </span>
        )}
        {s.dice_deck?.left !== undefined && (
          <span class="hud-deck-left" title={t("hud:clock.deckLeft", { count: s.dice_deck.left })}>
            🂠 {s.dice_deck.left}
          </span>
        )}
        {choice?.seat !== undefined && choice.until !== undefined && (
          <span class="hud-robber-choice">
            {choice.seat === store.seat
              ? <button type="button" class="primary" onClick={() => props.controls.startRobber("seven")}>
                  {t("hud:robberChoice.you", { secs: Math.max(0, Math.ceil((choice.until - n) / 1000)) })}
                </button>
              : t("hud:robberChoice.other", { who: store.player(choice.seat)?.name ?? "?",
                  secs: Math.max(0, Math.ceil((choice.until - n) / 1000)) })}
          </span>
        )}
        {timeLeft !== null && (
          <span class={`hud-time-left${timeLeft <= LAST_MINUTES_MS ? " soon" : ""}`} title={t("hud:clock.timeLeft")}>
            ⏳ {clockText(timeLeft)}
          </span>
        )}
        {s.dice_history.length > 1 && (
          <span class="hud-history" title={t("hud:dice.history")}>
            {s.dice_history.slice(-8, -1).reverse().map((d, i) => <span key={i} class={d === 7 ? "seven" : ""}>{d}</span>)}
          </span>
        )}
      </>
    );
  }
  return (
    <div class={`hud-panel hud-clock${feed.mode && s ? " in-mode" : ""}${s?.pause?.paused ? " paused" : ""}`} role="status">
      {body}
    </div>
  );
}

/** The game is paused by its creator: who, how long it may still last, and (for them) a resume button. */
function PauseBanner(props: HudProps) {
  const { store, t } = props;
  const pause = props.store.state!.pause!;
  // The limit runs in real time, from when this page first saw the pause.
  const seen = useRef<{ at: number | null; since: number }>({ at: null, since: 0 });
  if (seen.current.at !== pause.at) seen.current = { at: pause.at, since: Date.now() };
  const left = pause.limit_ms === null ? null : Math.max(0, pause.limit_ms - (Date.now() - seen.current.since));
  const mine = pause.by === store.seat;
  const who = pause.by === null ? "?" : store.player(pause.by)?.name ?? "?";
  return (
    <>
      <strong class="hud-paused">⏸ {mine ? t("hud:pause.byYou") : t("hud:pause.by", { who })}</strong>
      {left !== null && <span class="hud-pause-left">{t("hud:pause.left", { time: clockText(left + 999) })}</span>}
      {mine && <button type="button" class="primary" onClick={() => props.send({ a: "resume" })}>{t("hud:pause.resume")}</button>}
    </>
  );
}

function Ring({ share, label, title }: { share: number; label: string; title: string }) {
  const r = 16;
  const c = 2 * Math.PI * r;
  return (
    <svg class="hud-ring" width="40" height="40" viewBox="0 0 40 40" role="img" aria-label={`${title}: ${label}`}>
      <circle cx="20" cy="20" r={r} class="ring-bg" />
      <circle cx="20" cy="20" r={r} class="ring-fg" stroke-dasharray={`${c * share} ${c}`} transform="rotate(-90 20 20)" />
      <text x="20" y="25" text-anchor="middle">{label}</text>
    </svg>
  );
}

// ------------------------------------------------------------------ players
function smallScreen(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    && window.matchMedia("(max-width: 720px), (max-height: 500px)").matches;
}

function Scores({ store, t, onStats, onResign, onPause }: HudProps & { onStats(): void; onResign?: () => void; onPause?: () => void }) {
  const s = store.state!;
  // Most missions are won by their objectives, not by points: no target to show then.
  const target = scoreMatters(store.state) ? victoryTarget(store.settings) : undefined;
  const many = s.players.length > MANY_PLAYERS;
  const [folded, setFolded] = useState(smallScreen);
  const shown = new Set(visibleScoreSeats(s.players, store.seat, many && folded));
  return (
    <div class={`hud-panel hud-scores${many ? " many" : ""}`}>
      <h2>{t("hud:scores.title")}</h2>
      <ul>
        {s.players.filter((p) => shown.has(p.seat)).map((p) => {
          const cards = p.hand ? handTotal(p.hand) : p.hand_count;
          const road = s.longest_road?.lengths[String(p.seat)] ?? 0;
          const holds = s.longest_road?.holder === p.seat;
          const sea = s.longest_sea_route?.lengths[String(p.seat)] ?? 0;
          const holdsSea = s.longest_sea_route?.holder === p.seat;
          const dev = s.dev_cards?.players[String(p.seat)];
          const army = s.dev_cards?.army === p.seat;
          return (
            <li key={p.seat} class={`${p.seat === store.seat ? "me" : ""}${p.resigned ? " resigned" : ""}`}>
              <Swatch colour={p.colour} />
              <span class="name">
                {p.name} {p.seat === store.seat && <small>{t("hud:scores.you")}</small>}
                {p.resigned && <small class="tag" title={t("hud:scores.resigned")}>⚑</small>}
                {!p.resigned && store.offline.has(p.seat) && (
                  <small class="tag offline" title={t("hud:scores.offlineHelp")}>{t("hud:scores.offline")}</small>
                )}
              </span>
              {p.points !== undefined && (
                <span class="points">{target ? t("hud:scores.points", { points: p.points, target }) : p.points}</span>
              )}
              {cards !== undefined && (
                <span class="cards">
                  {t("hud:scores.cards", { count: cards })}
                  {road > 0 && <> · {t("hud:scores.road", { count: road })}</>}
                  {holds && <> · <strong class="award">{t("hud:scores.longest_road")}</strong></>}
                  {sea > 0 && <> · {t("hud:scores.sea_route", { count: sea })}</>}
                  {holdsSea && <> · <strong class="award">{t("hud:scores.longest_sea_route")}</strong></>}
                  {p.seat !== store.seat && cardCount(dev) > 0 && <> · {t("hud:scores.dev", { count: cardCount(dev) })}</>}
                  {(dev?.knights ?? 0) > 0 && <> · {t("hud:scores.knights", { count: dev!.knights })}</>}
                  {Object.entries(dev?.effects ?? {}).map(([kind, left]) => (
                    <span key={kind}> · <span class="dev-effect" title={t("hud:dev.effect", { card: t(`hud:dev.kind.${kind}`), count: left })}>
                      {t(`hud:dev.kind.${kind}`)} ⏳{left}
                    </span></span>
                  ))}
                  {army && <> · <strong class="award">{t("hud:scores.largest_army")}</strong></>}
                  {populationHolder(s) === p.seat && <> · <strong class="award">{t("hud:scores.largest_population")}</strong></>}
                  {islandsHeld(s, p.seat) > 0 && <> · <strong class="award">{t("hud:scores.islands", { count: islandsHeld(s, p.seat) })}</strong></>}
                  {agesOn(store.settings) && <> · <span class="age-tag">{t("hud:age.short", { n: ageName(agePlayer(s, p.seat).age) })}</span></>}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {many && (
        <button type="button" class="scores-fold" aria-expanded={!folded} onClick={() => setFolded((f) => !f)}>
          {folded ? t("hud:scores.show_all", { count: s.players.length }) : t("hud:scores.show_less")}
        </button>
      )}
      <div class="score-actions">
        <button type="button" class="stats-open" onClick={onStats} aria-label={t("hud:stats.open")} title={t("hud:stats.open")}>
          <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" /></svg>
          <span>{t("hud:stats.open")}</span>
        </button>
        {onPause && (
          <button type="button" class="pause-open" onClick={onPause} aria-label={t("hud:pause.pause")} title={t("hud:pause.pause")}>
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M8 5v14M16 5v14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" /></svg>
            <span>{t("hud:pause.short")}</span>
          </button>
        )}
        {onResign && (
          <button type="button" class="resign-open" onClick={onResign} aria-label={t("hud:resign.open")} title={t("hud:resign.open")}>
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M5 22V3M5 4h12l-3 4 3 4H5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" /></svg>
            <span>{t("hud:resign.open")}</span>
          </button>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ log
function Log({ t, lines }: { t: TFunction; lines: LogLine[] }) {
  if (!lines.length) return null;
  return (
    <div class="hud-panel hud-log">
      <h2>{t("hud:log.title")}</h2>
      <ol>{lines.slice(-6).map((l, i) => <li key={lines.length - 6 + i}>{l.text}</li>)}</ol>
    </div>
  );
}

// ------------------------------------------------------------------ time limit
const LAST_MINUTES_MS = 120_000;

/** Cards whoever places the robber after a 7 steals (``robber.seven_steal``, default 1). */
export function sevenSteal(settings: Record<string, unknown>): number {
  const n = (settings["robber"] as Record<string, unknown> | undefined)?.["seven_steal"];
  return typeof n === "number" ? n : 1;
}

/** Game ms left before the time limit (``victory.time_limit_ms``, counted from the game's start), or null. */
export function timeLimitLeft(settings: Record<string, unknown>, now: number): number | null {
  const victory = settings["victory"] as Record<string, unknown> | undefined;
  const limit = victory?.["time_limit_ms"];
  return typeof limit === "number" ? Math.max(0, limit - now) : null;
}

/** Islands whose dominion ``seat`` holds (islands design). */
export function islandsHeld(s: { dominion?: { holders?: Record<string, number> } }, seat: number): number {
  return Object.values(s.dominion?.holders ?? {}).filter((x) => x === seat).length;
}

// ------------------------------------------------------------------ hand + build
const BUILDS: BuildButton[] = [
  { kind: "road", action: "build_road" },
  { kind: "settlement", action: "build_settlement" },
  { kind: "city", action: "build_city" },
];
const MEGACITY_BUILD: BuildButton = { kind: "megacity", action: "build_megacity" };
const ROUTE_BUILD: BuildButton = { kind: "route", action: "build_route" };
const BOAT_BUILD: BuildButton = { kind: "boat", action: "build_boat" };

type BuildButton = { kind: BuildKind; action: Action };

/** The build buttons. The classic row (road, settlement, city) never changes, so it
 * keeps fitting on a phone; the megacity goes in the row of variations below, and only
 * once the player has a city to upgrade (and the game has megacities). The sea route
 * and the fishing boat go there too, in games with sailing (``navigation.enabled``). */
export function buildButtons(settings: Record<string, unknown>, ownCities: number): { main: BuildButton[]; extra: BuildButton[] } {
  const pieces = settings["pieces"] as Record<string, unknown> | undefined;
  const megacities = typeof pieces?.["megacities"] === "number" ? (pieces["megacities"] as number) : 0;
  const sailing = (settings["navigation"] as Record<string, unknown> | undefined)?.["enabled"] === true;
  const boats = typeof pieces?.["boats"] === "number" ? (pieces["boats"] as number) : 0;
  return { main: BUILDS, extra: [...(sailing ? [ROUTE_BUILD] : []), ...(sailing && boats > 0 ? [BOAT_BUILD] : []), ...(megacities > 0 && ownCities > 0 ? [MEGACITY_BUILD] : [])] };
}

/** Buying a settler (settlers variation): cost, how many you have, the next one's numbers. */
function SettlerButton({ store, t, send }: Pick<HudProps, "store" | "t" | "send">) {
  const seat = store.seat!;
  const hand = store.player(seat)?.hand ?? {};
  const cost = costOf(store.settings, "settler" as BuildKind);
  const count = store.player(seat)?.settlers.length ?? 0;
  const why = buySettlerBlock(store.settings, store.state, seat);
  const nums = gatherNumbers(store.settings, count);
  const help = [t("hud:settler.help"), t("hud:build.cost", { res: formatRes(t, cost) }),
                nums.length ? t("hud:settler.gathers", { nums: nums.join(", ") }) : "",
                why && why !== "settler.max" ? errorText(t, why) : "",
                why === "settler.max" ? errorText(t, why, { max: settlerLimit(store.settings, store.state, seat) }) : ""].filter(Boolean).join(" · ");
  return (
    <button type="button" class={`build buy-settler${why === null && canAfford(hand, cost) ? "" : " short"}`}
            onClick={() => (why === null ? send({ a: "buy_settler" }) : undefined)} title={help} aria-label={help}>
      <span class="build-name">{t("hud:settler.button")}</span>
      <CostPips cost={cost} />
      <span class="badge count-badge" title={t("hud:settler.yours")}>{count}/{settlerLimit(store.settings, store.state, seat)}</span>
    </button>
  );
}

const AGE_NAMES = ["I", "II", "III"];
function ageName(age: number): string {
  return AGE_NAMES[age - 1] ?? String(age);
}

/** How far the research is, in whole percent. */
function ageShare(a: { t0: number; t1: number }, now: number): number {
  return a.t1 <= a.t0 ? 100 : Math.round(Math.min(1, Math.max(0, (now - a.t0) / (a.t1 - a.t0))) * 100);
}

/** Advancing to the next age (ages variation): cost and needs, then the research countdown. */
function AgeButton({ store, t, send, now }: Pick<HudProps, "store" | "t" | "send" | "now">) {
  const seat = store.seat!;
  const me = agePlayer(store.state, seat);
  if (me.advancing) {
    const secs = Math.max(0, Math.ceil((me.advancing.t1 - now()) / 1000));
    const help = `${t("hud:age.advancing", { n: ageName(me.advancing.age), secs })} · ${t("hud:age.cancel")}`;
    return (
      <button type="button" class="build age-advance advancing" onClick={() => send({ a: "cancel_age" })} title={help} aria-label={help}>
        <span class="age-bar" aria-hidden="true" style={{ width: `${ageShare(me.advancing, now())}%` }} />
        <span class="build-name">{t("hud:age.advancing", { n: ageName(me.advancing.age), secs })}</span>
        <span class="age-x" aria-hidden="true">×</span>
      </button>
    );
  }
  const step = ageStep(store.settings, me.age + 1);
  if (!step) return <span class="age-tag age-max">{t("hud:age.short", { n: ageName(me.age) })}</span>;
  const why = advanceBlock(store.settings, store.state, seat);
  const hand = store.player(seat)?.hand ?? {};
  const needs = [step.cities ? t("hud:age.cities", { count: step.cities }) : "", step.points ? t("hud:age.points", { count: step.points }) : ""]
    .filter(Boolean).join(", ");
  const help = [t("hud:age.help", { n: ageName(me.age + 1) }), t("hud:build.cost", { res: formatRes(t, step.cost) }),
                needs ? t("hud:age.needs", { needs }) : ""].filter(Boolean).join(" · ");
  const ok = why === null && canAfford(hand, step.cost);
  return (
    <button type="button" class={`build age-advance${ok ? "" : " short"}`}
            onClick={() => (why === null ? send({ a: "advance_age" }) : undefined)} title={help} aria-label={help}>
      <span class="build-name">{t("hud:age.button", { n: ageName(me.age + 1) })}</span>
      <CostPips cost={step.cost} />
    </button>
  );
}

function HandBar({ store, t, send, now, controls, touch, mode, devOpen, onTrade, onKeys, onDev }:
  HudProps & { mode: ModeInfo | null; devOpen: boolean; onTrade(): void; onKeys(): void; onDev(): void }) {
  const me = store.player(store.seat!);
  const hand = me?.hand ?? {};
  const myCards = cardCount(devPlayer(store.state, store.seat));
  const offerCount = othersOffers(store.state, store.seat).length;
  const devCost = costOf(store.settings, "dev_card" as BuildKind);
  const freeRoads = devPlayer(store.state, store.seat)?.free_roads ?? 0;
  const freeRoutes = store.state?.buildable?.free_routes ?? 0;
  const ownCities = (store.state?.buildings ?? []).filter((b) => b.seat === store.seat && b.kind === "city").length;
  const extraBuilds = buildButtons(store.settings, ownCities).extra;
  const buildButton = (kind: BuildKind, action: Action) => {
    const cost = costOf(store.settings, kind);
    const freeN = kind === "road" ? freeRoads : kind === "route" ? freeRoutes : 0;
    const free = freeN > 0;                              // road building card, or a bought route's second segment
    const needs = unlockAge(store.settings, kind);
    const locked = needs > agePlayer(store.state, store.seat).age;   // ages: e.g. the megacity waits for age III
    const ok = !locked && (free || canAfford(hand, cost));
    const lockText = t("hud:build.locked", { n: ageName(needs) });
    return (
      <button key={kind} type="button" class={`build build-${kind}${ok ? "" : " short"}${locked ? " locked" : ""}`} disabled={locked}
              onClick={() => controls.action(action)} aria-pressed={mode?.kind === kind}
              title={locked ? `${lockText} · ${t("hud:build.cost", { res: formatRes(t, cost) })}` : free ? t("hud:build.free") : t("hud:build.cost", { res: formatRes(t, cost) })}>
        <span class="build-name">{locked && "🔒 "}{t(`hud:build.${kind}`)}</span>
        {locked ? <span class="free-pill">{lockText}</span> : free ? <span class="free-pill">{t("hud:build.free")}</span> : <CostPips cost={cost} />}
        {free && <span class="badge count-badge" title={t("hud:build.free")}>{freeN}</span>}
      </button>
    );
  };
  return (
    <div class="hud-panel hud-hand">
      <div class="cards" aria-label={t("hud:hand")}>
        {RESOURCES.map((r) => (
          <span key={r} class={`card res-${r}${(hand[r] ?? 0) === 0 ? " empty" : ""}`} title={t(`hud:res.${r}`)}>
            <ResIcon res={r} />
            <span class="count">{hand[r] ?? 0}</span>
            <span class="label">{t(`hud:res.${r}`)}</span>
          </span>
        ))}
      </div>
      <div class="actions">
        {buildButtons(store.settings, ownCities).main.map(({ kind, action }) => buildButton(kind, action))}
        <button type="button" class={`build dev-open${canAfford(hand, devCost) ? "" : " short"}`} onClick={onDev}
                aria-pressed={devOpen} title={`${t("hud:dev.menuHelp")} · ${t("hud:build.cost", { res: formatRes(t, devCost) })}`}>
          <span class="build-name">{t("hud:dev.button")}</span>
          <CostPips cost={devCost} />
          {myCards > 0 && <span class="badge count-badge" title={t("hud:dev.yours")}>{myCards}</span>}
        </button>
        <button type="button" class="trade-open" onClick={onTrade} aria-label={t("hud:trade.open")}>
          <svg class="btn-icon" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
            <path d="M4 8h14M14 4l4 4-4 4M20 16H6M10 12l-4 4 4 4" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          <span class="btn-text">{t("hud:trade.open")}</span>
          {offerCount > 0 && <span class="badge" title={t("hud:offers.waiting", { count: offerCount })}>{offerCount}</span>}
        </button>
        {!touch && <button type="button" class="quiet" onClick={onKeys}>{t("hud:keys.open")}</button>}
      </div>
      {/* Variants add their buttons in ONE row below, so the classic row never moves.
          At most one extra row: more options go into a dialog (like the development cards). */}
      {(settlersStay(store.settings) || agesOn(store.settings) || extraBuilds.length > 0) && (
        <div class="actions extras">
          {agesOn(store.settings) && <AgeButton store={store} t={t} send={send} now={now} />}
          {settlersStay(store.settings) && <SettlerButton store={store} t={t} send={send} />}
          {extraBuilds.map(({ kind, action }) => buildButton(kind, action))}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ camera
/** Buttons for what keys and the wheel do on a desktop: centre on the settler, show the island. */
function CameraButtons({ store, t, controls, touch, bindings, onFullscreenHelp }: HudProps & { onFullscreenHelp(): void }) {
  const full = useFullscreen();
  const [fitTick, setFitTick] = useState(0);   // re-render after a click: the button's next target changed
  const next = controls.nextFit?.() ?? null;
  const key = bindings.fit_view?.[0];
  const what = t(next === "home" ? "hud:camera.home" : next === "all" ? "hud:camera.all" : "hud:camera.fit");
  const fitLabel = key ? `${what} (${prettyCombo(key)})` : what;
  const toggle = () => {
    if (full.supported) full.toggle();
    else onFullscreenHelp();
  };
  return (
    <div class="hud-camera">
      {(full.supported || (touch && !full.standalone)) && (
        <button type="button" class="fullscreen" onClick={toggle} aria-pressed={full.active}
                aria-label={t(full.active ? "hud:camera.exitFullscreen" : "hud:camera.fullscreen")}
                title={t(full.active ? "hud:camera.exitFullscreen" : "hud:camera.fullscreen")}>
          <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
            <rect x="2.5" y="5" width="19" height="14" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.8" />
            <path d={full.active ? "M10 8.5v3H7M14 15.5v-3h3" : "M7 11.5v-3h3M17 12.5v3h-3"}
                  fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </button>
      )}
      {store.seat !== null && (
        <button type="button" onClick={() => controls.action("center_selected")} aria-label={t("hud:camera.center")} title={t("hud:camera.center")}>
          <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><circle cx="12" cy="12" r="4" fill="currentColor" /><circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="2" /></svg>
        </button>
      )}
      <button type="button" class="fit-view" onClick={() => { controls.fitView(); setFitTick(fitTick + 1); }}
              aria-label={fitLabel} title={fitLabel}>
        {next === "home"
          ? <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M12 4.5l6.5 3.75v7.5L12 19.5l-6.5-3.75v-7.5z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" /><circle cx="12" cy="12" r="2.2" fill="currentColor" /></svg>
          : <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5" fill="none" stroke="currentColor" stroke-width="2" /></svg>}
      </button>
    </div>
  );
}

// ------------------------------------------------------------------ full screen
type FsDoc = Document & { webkitFullscreenEnabled?: boolean; webkitFullscreenElement?: Element | null; webkitExitFullscreen?: () => void };
type FsEl = HTMLElement & { webkitRequestFullscreen?: () => void };

/** Full screen hides the browser's own bars, which on phones cover part of the game. */
function useFullscreen() {
  const doc = document as FsDoc;
  const supported = !!(doc.fullscreenEnabled || doc.webkitFullscreenEnabled);
  const current = () => !!(doc.fullscreenElement || doc.webkitFullscreenElement);
  const [active, setActive] = useState(current());
  useEffect(() => {
    const on = () => setActive(current());
    document.addEventListener("fullscreenchange", on);
    document.addEventListener("webkitfullscreenchange", on);
    return () => { document.removeEventListener("fullscreenchange", on); document.removeEventListener("webkitfullscreenchange", on); };
  }, []);
  const toggle = () => {
    if (current()) {
      if (doc.exitFullscreen) void doc.exitFullscreen().catch(() => {});
      else doc.webkitExitFullscreen?.();
      return;
    }
    const el = document.documentElement as FsEl;
    if (el.requestFullscreen) void el.requestFullscreen({ navigationUI: "hide" }).catch(() => {});
    else el.webkitRequestFullscreen?.();
  };
  const standalone = matchMedia("(display-mode: standalone), (display-mode: fullscreen)").matches
    || (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return { supported, active, toggle, standalone };
}

/** Phones without the full screen API (iPhone): the game can be added to the home screen. */
function FullscreenHelp({ t, onClose }: { t: TFunction; onClose(): void }) {
  useEscape(onClose);
  return (
    <Dialog title={t("hud:fullscreen.title")} t={t} closeKey="hud:stats.close" onClose={onClose}>
      <p class="resign-body">{t("hud:fullscreen.body")}</p>
    </Dialog>
  );
}

// ------------------------------------------------------------------ trade
function TradeDialog(props: HudProps & { onClose(): void }) {
  const { store, t, onClose } = props;
  const players = playerTradesOn(store.settings);
  const [tab, setTab] = useState<"bank" | "players">(() => (players && othersOffers(store.state, store.seat).length ? "players" : "bank"));
  useEscape(onClose);
  return (
    <Dialog title={t(players ? "hud:trade.titleAll" : "hud:trade.title")} onClose={onClose} t={t} closeKey="hud:trade.close">
      {players && (
        <div class="tabs" role="tablist">
          <button type="button" role="tab" class="tab-bank" aria-selected={tab === "bank"} onClick={() => setTab("bank")}>
            {t("hud:trade.bankTab")}
          </button>
          <button type="button" role="tab" class="tab-players" aria-selected={tab === "players"} onClick={() => setTab("players")}>
            {t("hud:trade.playersTab")}
          </button>
        </div>
      )}
      {tab === "players" && players ? <TradeBoard {...props} /> : <BankTrade {...props} />}
    </Dialog>
  );
}

function BankTrade({ store, t, send, onClose }: HudProps & { onClose(): void }) {
  const s = store.state!;
  const seat = store.seat!;
  const hand = store.player(seat)?.hand ?? {};
  const [give, setGive] = useState<Resource>(RESOURCES.reduce((a, r) => ((hand[r] ?? 0) > (hand[a] ?? 0) ? r : a), "lumber" as Resource));
  // Start on something you lack: the resource you hold least of, never the one you give.
  const [get, setGet] = useState<Resource>(() => RESOURCES.filter((r) => r !== give)
    .reduce((a, r) => ((hand[r] ?? 0) < (hand[a] ?? 0) ? r : a), RESOURCES.find((r) => r !== give)!));
  const [n, setN] = useState(1);
  const check = checkTrade(store.settings, store.board!, s, seat, give, get, n);
  const submit = () => {
    send({ a: "bank_trade", give: { [give]: check.ratio * n }, get: { [get]: n } });
    onClose();
  };
  const giveMap = { [give]: check.ratio * n };
  const getMap = { [get]: n };
  return (
    <>
      <div class="trade-sides">
        <section class="trade-side give">
          <h3>{t("hud:trade.give")}</h3>
          <div class="choices">
            {RESOURCES.map((r) => (
              <button key={r} type="button" aria-pressed={give === r} class={`card res-${r}${(hand[r] ?? 0) === 0 ? " empty" : ""}`}
                      onClick={() => setGive(r)}>
                <ResIcon res={r} />
                <span class="count">{hand[r] ?? 0}</span>
                <span class="label">{t(`hud:res.${r}`)}</span>
                <small>{t("hud:trade.ratio", { ratio: checkTrade(store.settings, store.board!, s, seat, r, get, 1).ratio })}</small>
              </button>
            ))}
          </div>
        </section>
        <TradeArrow />
        <section class="trade-side get">
          <h3>{t("hud:trade.get")}</h3>
          <div class="choices">
            {RESOURCES.map((r) => (
              <button key={r} type="button" aria-pressed={get === r} class={`card res-${r}`} onClick={() => setGet(r)}>
                <ResIcon res={r} />
                <span class="label">{t(`hud:res.${r}`)}</span>
              </button>
            ))}
          </div>
        </section>
      </div>
      <div class="trade-amount">
        <button type="button" onClick={() => setN(Math.max(1, n - 1))} aria-label="−">−</button>
        <span class="trade-deal" aria-label={t("hud:trade.summary", { give: formatRes(t, giveMap), get: formatRes(t, getMap) })}>
          <ResChips res={giveMap} have={hand} /><TradeArrow small /><ResChips res={getMap} />
        </span>
        <button type="button" onClick={() => setN(n + 1)} aria-label="+">+</button>
      </div>
      {!check.ok && check.reason && <p class="trade-why">{errorText(t, check.reason)}</p>}
      <div class="dialog-buttons">
        <button type="button" class="primary" disabled={!check.ok} onClick={submit}>{t("hud:trade.confirm")}</button>
      </div>
    </>
  );
}

// ------------------------------------------------------------------ game over
function GameOver({ store, t, lobbyUrl, now, onHide }: HudProps & { onHide(): void }) {
  const s = store.state!;
  const winner = s.winner === null ? undefined : store.player(s.winner);
  return (
    <div class="hud-overlay" role="dialog" aria-modal="true" aria-labelledby="game-over-title">
      <div class="hud-dialog hud-over">
        <svg class="trophy" viewBox="0 0 64 64" width="64" height="64" aria-hidden="true">
          <path d="M18 8h28v14a14 14 0 0 1-28 0z" fill="#f0c94f" stroke="#a67c1a" stroke-width="2.5" />
          <path d="M18 13H9v4a9 9 0 0 0 9 9M46 13h9v4a9 9 0 0 1-9 9" fill="none" stroke="#a67c1a" stroke-width="3" />
          <path d="M28 36h8v10h-8z" fill="#d9a92f" /><rect x="20" y="46" width="24" height="8" rx="2" fill="#7a5232" />
          <path d="M26 14v8" stroke="#fff" stroke-width="3" stroke-linecap="round" opacity="0.6" />
        </svg>
        <h2 id="game-over-title">{t("hud:over.title")}</h2>
        <p class="winner">
          {!winner ? t("hud:over.noWinner") : winner.seat === store.seat ? t("hud:over.youWin", { context: userGender() }) : t("hud:over.winner", { name: winner.name })}
        </p>
        {s.end_reason === "resign" && <p class="over-reason">{t("hud:over.byResign")}</p>}
        {s.end_reason === "time" && <p class="over-reason">{t("hud:over.byTime")}</p>}
        <StatsPanel store={store} t={t} now={now} />
        <div class="over-buttons">
          <button type="button" onClick={onHide}>{t("hud:over.showBoard")}</button>
          <a class="button primary" href={lobbyUrl}>{t("hud:over.back")}</a>
        </div>
      </div>
    </div>
  );
}

function Swatch({ colour }: { colour: string }) {
  return <span class="swatch" style={{ background: `#${playerColour(colour).toString(16).padStart(6, "0")}` }} />;
}
