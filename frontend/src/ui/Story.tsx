// Story mode on the game page: the opening scene (the mission waits, paused, until it is
// read), the objectives under the clock, and the end of the mission. The words come from
// the server with the page (story/texts); the progress comes from the game state.
import type { TFunction } from "i18next";
import { useState } from "preact/hooks";

import { missionOf, type MissionObjective } from "../state/mission";
import { clockText } from "../state/stats";
import type { GameStore } from "../state/store";

export interface StoryLine { who: string; text: string }

/** What the page says about the mission (gameplay/views.py). */
export interface StoryConfig {
  title: string;
  learn: string;
  intro: StoryLine[];
  won: StoryLine[];
  lost: StoryLine[];
  steps: Record<string, { title: string; hint: string }>;
  speakers: Record<string, string>;
  /** POST here to play the mission again. */
  retryUrl: string;
  /** POST here to start the next one (null after the last). */
  nextUrl: string | null;
}

function Line({ story, line }: { story: StoryConfig; line: StoryLine }) {
  const name = story.speakers[line.who] ?? line.who;
  return (
    <div class="story-line">
      <span class={`story-face face-${line.who}`} aria-hidden="true">{name.replace(/^(Captain|Capitán) /, "").slice(0, 1)}</span>
      <p><strong>{name}</strong>{line.text}</p>
    </div>
  );
}

/** The characters speak one after another; the last button starts the mission. */
export function SceneDialog({ story, t, startKey, onDone }: {
  story: StoryConfig; t: TFunction; startKey: string; onDone(): void;
}) {
  const [shown, setShown] = useState(1);
  const last = shown >= story.intro.length;
  return (
    <div class="hud-overlay">
      <div class="hud-dialog story-scene" role="dialog" aria-modal="true" aria-label={story.title}>
        <header>
          <h2>{story.title}</h2>
          {!last && <button type="button" class="quiet" onClick={() => setShown(story.intro.length)}>{t("hud:story.showAll")}</button>}
        </header>
        <div aria-live="polite">
          {story.intro.slice(0, shown).map((line, i) => <Line key={i} story={story} line={line} />)}
        </div>
        <div class="over-buttons">
          {last
            ? <button key="start" type="button" class="primary story-start" onClick={onDone}>{t(startKey)}</button>
            : <button key="next" type="button" class="primary story-next" onClick={() => setShown(shown + 1)}>{t("hud:story.next")}</button>}
        </div>
      </div>
    </div>
  );
}

function Step({ story, step }: { story: StoryConfig; step: MissionObjective }) {
  const words = story.steps[step.id];
  const state = step.done ? "done" : step.active ? "active" : "later";
  return (
    <li class={state} aria-current={step.active ? "step" : undefined}>
      <span class="story-step">
        <span aria-hidden="true">{step.done ? "✓" : step.active ? "➤" : "○"}</span> {words?.title ?? step.id}
        {step.active && step.need > 1 && <b> {step.have}/{step.need}</b>}
      </span>
      {step.active && <p>{words?.hint}</p>}
    </li>
  );
}

/** The mission's objectives, in the place of the tips for new players. */
export function MissionPanel({ store, story, t, onHelp, onStory }: {
  store: GameStore; story: StoryConfig; t: TFunction; onHelp(): void; onStory(): void;
}) {
  const [folded, setFolded] = useState(false);
  const mission = missionOf(store.state);
  if (!mission) return null;
  return (
    <div class={`hud-panel hud-guide hud-mission${folded ? " folded" : ""}`} role="status" aria-live="polite">
      <header>
        <h2>{story.title}</h2>
        <button type="button" class="quiet" onClick={onStory} aria-label={t("hud:story.reread")} title={t("hud:story.reread")}>…</button>
        <button type="button" class="quiet help-open" onClick={onHelp} aria-label={t("hud:guide.help")} title={t("hud:guide.help")}>?</button>
        <button type="button" class="quiet story-fold" onClick={() => setFolded(!folded)} aria-expanded={!folded}
                aria-label={t(folded ? "hud:story.unfold" : "hud:story.fold")} title={t(folded ? "hud:story.unfold" : "hud:story.fold")}>{folded ? "▾" : "▴"}</button>
      </header>
      <ol>{mission.objectives.map((o) => <Step key={o.id} story={story} step={o} />)}</ol>
    </div>
  );
}

function PostButton({ url, csrf, primary, children }: { url: string; csrf: string; primary?: boolean; children: string }) {
  return (
    <form method="post" action={url}>
      <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
      <button type="submit" class={primary ? "primary" : undefined}>{children}</button>
    </form>
  );
}

export function MissionOver({ store, story, t, csrfToken, storyUrl, onHide }: {
  store: GameStore; story: StoryConfig; t: TFunction; csrfToken: string; storyUrl: string; onHide(): void;
}) {
  const mission = missionOf(store.state)!;
  const won = mission.result === "won";
  const took = store.state?.finished_at ?? 0;
  const better = won ? mission.star_ms[mission.star_ms.length - mission.stars] : undefined;
  const all = mission.star_ms.length + 1;
  return (
    <div class="hud-overlay" role="dialog" aria-modal="true" aria-labelledby="game-over-title">
      <div class={`hud-dialog hud-over story-over ${won ? "won" : "lost"}`}>
        <h2 id="game-over-title">{story.title}</h2>
        <p class="winner">{t(won ? "hud:story.won" : "hud:story.lost")}</p>
        {won && (
          <p class="story-result">
            <span class="story-stars" role="img" aria-label={t("hud:story.stars", { n: mission.stars, all })}>
              {Array.from({ length: all }, (_, i) => <span key={i} class={i < mission.stars ? "on" : ""}>★</span>)}
            </span>
            <span>{t("hud:story.time", { time: clockText(took) })}{better !== undefined && ` · ${t("hud:story.better", { time: clockText(better) })}`}</span>
          </p>
        )}
        {(won ? story.won : story.lost).map((line, i) => <Line key={i} story={story} line={line} />)}
        <div class="over-buttons">
          <button type="button" onClick={onHide}>{t("hud:over.showBoard")}</button>
          <a class="button" href={storyUrl}>{t("hud:story.back")}</a>
          <PostButton url={story.retryUrl} csrf={csrfToken} primary={!won}>{t("hud:story.retry")}</PostButton>
          {won && story.nextUrl && <PostButton url={story.nextUrl} csrf={csrfToken} primary>{t("hud:story.nextMission")}</PostButton>}
        </div>
      </div>
    </div>
  );
}
