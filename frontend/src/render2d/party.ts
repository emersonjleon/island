// Party mode: the cards lying on a hex after a roll. Each pile is a plump five-pointed star
// with rounded tips in the resource's colour, a lighter heart and the resource's icon; more
// than one card shows as stars stacked behind it with a "×n" badge. It pops in, sways and
// twinkles gently. The dice keep the time, so there is no timer on it. When someone grabs it,
// a few small stars fly out and "+n" rises in the taker's colour.
import { Container, Graphics, Text } from "pixi.js";

import type { PartyPile, Resource } from "../protocol/types";
import { ICON_DARK, icon } from "./harbor";
import * as P from "./palette";

/** Radius of a pile in hex radii (big: a race is not decided by a missed tap). */
export const PILE_R = 0.36;
/** On screen a pile is never smaller than this radius in pixels (phones zoomed out). */
export const PILE_MIN_PX = 24;
/** How long a pile takes to pop in, and how long the sparks of a grab last (ms). */
export const POP_MS = 300;
export const BURST_MS = 900;
/** Piles sharing a hex step this far apart (in pile radii), so each stays clickable. */
export const STACK_STEP = 1.25;

const CREAM = 0xfff6d8;
const GOLD = 0xffc93c;
/** Outer radius of the star in pile radii, and its inner radius as a share of the outer. */
const STAR_R = 1.3;
const STAR_IN = 0.52;

export interface PileSprite {
  box: Container;
  /** The star with everything on it (swayed every frame). */
  star: Container;
  /** A small twinkle by one tip (faded in and out every frame). */
  glint: Graphics;
  /** A per-pile phase so piles do not sway in step. */
  phase: number;
}

/** Mix ``c`` toward white by ``t`` (0..1). */
function lighten(c: number, t: number): number {
  const ch = (s: number) => Math.round(((c >> s) & 255) + (255 - ((c >> s) & 255)) * t);
  return (ch(16) << 16) | (ch(8) << 8) | ch(0);
}

/** Add a five-pointed star with rounded tips (radius ``r``, centred on (x, y)) to ``g``'s path. */
export function starPath(g: Graphics, x: number, y: number, r: number, round = 0.2): Graphics {
  const v: [number, number][] = [];
  for (let i = 0; i < 10; i++) {
    const a = (Math.PI * i) / 5 - Math.PI / 2;
    const rr = i % 2 === 0 ? r : r * STAR_IN;
    v.push([x + Math.cos(a) * rr, y + Math.sin(a) * rr]);
  }
  const towards = (a: [number, number], b: [number, number], d: number): [number, number] => {
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    return [a[0] + ((b[0] - a[0]) * d) / len, a[1] + ((b[1] - a[1]) * d) / len];
  };
  const at = (i: number): [number, number] => v[(i + 10) % 10]!;
  const edge = Math.hypot(at(1)[0] - at(0)[0], at(1)[1] - at(0)[1]);
  for (let i = 0; i < 10; i++) {
    const cur = at(i);
    const prev = at(i - 1);
    const next = at(i + 1);
    // Tips are rounded well, the notches between them just a little.
    const d = edge * (i % 2 === 0 ? round : round * 0.35);
    const p0 = towards(cur, prev, d);
    const p1 = towards(cur, next, d);
    if (i === 0) g.moveTo(p0[0], p0[1]);
    else g.lineTo(p0[0], p0[1]);
    g.quadraticCurveTo(cur[0], cur[1], p1[0], p1[1]);
  }
  return g.closePath();
}

/** A tiny four-pointed twinkle of radius ``r`` at (x, y). */
function twinkle(g: Graphics, x: number, y: number, r: number, color: number, alpha = 1): Graphics {
  const w = r * 0.28;
  return g.moveTo(x, y - r).quadraticCurveTo(x + w * 0.3, y - w * 0.3, x + r, y)
    .quadraticCurveTo(x + w * 0.3, y + w * 0.3, x, y + r)
    .quadraticCurveTo(x - w * 0.3, y + w * 0.3, x - r, y)
    .quadraticCurveTo(x - w * 0.3, y - w * 0.3, x, y - r).closePath().fill({ color, alpha });
}

/** The pile's sprite, centred on (0, 0); ``u`` is the hex radius in pixels. */
export function drawPile(pile: PartyPile, u: number, mine: boolean, phase = 0): PileSprite {
  const box = new Container();
  const star = new Container();
  const r = u * PILE_R;
  const R = r * STAR_R;
  const res = pile.resource as Resource;
  const colour = P.RESOURCE[res] ?? 0xffffff;
  const rim = mine ? GOLD : P.OUTLINE;
  const g = new Graphics();
  // Soft shadow on the board.
  starPath(g, r * 0.06, r * 0.12, R).fill({ color: P.SHADOW, alpha: 0.35 });
  // More than one card: stars stacked behind, each a little turned.
  const under = Math.min(2, pile.cards - 1);
  for (let i = under; i >= 1; i--) {
    const s = new Graphics();
    starPath(s, 0, 0, R * 0.96).fill(lighten(colour, 0.55)).stroke({ width: 2, color: P.OUTLINE, alpha: 0.75 });
    s.rotation = i * 0.2;
    s.position.set(i * r * 0.12, i * r * 0.1);
    star.addChild(s);
  }
  // The star: resource colour, a lighter heart, a gloss on the upper left and the icon.
  starPath(g, 0, 0, R).fill(colour).stroke({ width: Math.max(2, r * (mine ? 0.13 : 0.08)), color: rim, join: "round" });
  starPath(g, 0, -r * 0.02, R * 0.7, 0.26).fill({ color: lighten(colour, 0.42), alpha: 0.9 });
  g.ellipse(-R * 0.3, -R * 0.36, R * 0.2, R * 0.08).fill({ color: 0xffffff, alpha: 0.45 });
  twinkle(g, -R * 0.52, -R * 0.12, R * 0.07, 0xffffff, 0.7);
  star.addChild(g, icon(res, r * 0.92, ICON_DARK[res] ?? 0xffffff));
  const glint = twinkle(new Graphics(), 0, 0, R * 0.22, mine ? GOLD : CREAM);
  glint.position.set(R * 0.78, -R * 0.62);
  box.addChild(star, glint);
  if (pile.cards > 1) {
    const bx = R * 0.62;
    const by = R * 0.6;
    const badge = new Graphics().roundRect(bx - r * 0.42, by - r * 0.26, r * 0.84, r * 0.52, r * 0.26)
      .fill(P.OUTLINE).stroke({ width: 2, color: 0xffffff });
    const t = new Text({ text: `×${pile.cards}`, style: { fontFamily: "system-ui, sans-serif", fontSize: r * 0.42,
      fontWeight: "800", fill: 0xffffff } });
    t.anchor.set(0.5);
    t.position.set(bx, by);
    box.addChild(badge, t);
  }
  return { box, star, glint, phase };
}

/** A short pop-in, then a gentle sway and breath; the twinkle comes and goes. */
export function animatePile(s: PileSprite, now: number, born: number, scale: number): void {
  const t = Math.max(0, Math.min(1, (now - born) / POP_MS));
  const pop = t < 1 ? 1 + 0.18 * Math.sin(Math.PI * t) - (1 - t) ** 3 : 1;
  s.box.scale.set(scale * Math.max(0.05, pop) * (1 + 0.03 * Math.sin(now / 220 + s.phase)));
  s.star.rotation = 0.09 * Math.sin(now / 520 + s.phase);
  const tw = (Math.sin(now / 300 + s.phase * 2) + 1) / 2;
  s.glint.alpha = tw * tw;
  s.glint.scale.set(0.5 + 0.6 * tw);
  s.glint.rotation = now / 900;
}

/** Where the ``index``-th of ``count`` piles on one hex sits, as an offset in pile radii. */
export function stackOffset(index: number, count: number): { dx: number; dy: number } {
  if (count <= 1) return { dx: 0, dy: 0 };
  const a = -Math.PI / 2 + (Math.PI * 2 * index) / count;
  return { dx: Math.cos(a) * STACK_STEP, dy: Math.sin(a) * STACK_STEP };
}

/** A few little stars out of a grabbed pile, and "+n" rising in the taker's colour. */
export class ConfettiBurst {
  readonly label: Text;

  constructor(readonly x: number, readonly y: number, readonly start: number, r: number,
              colour: number, cards: number, private readonly spark: number) {
    this.label = new Text({ text: `+${cards}`, style: { fontFamily: "system-ui, sans-serif", fontSize: r * 0.85,
      fontWeight: "800", fill: colour, stroke: { color: 0xffffff, width: r * 0.12 } } });
    this.label.anchor.set(0.5);
  }

  /** Draw at ``now``; false once it is over. */
  draw(g: Graphics, now: number, r: number): boolean {
    const t = (now - this.start) / BURST_MS;
    if (t >= 1) return false;
    const alpha = 1 - t;
    const d = r * (0.9 + 1.1 * (1 - (1 - t) ** 2));
    for (let i = 0; i < 8; i++) {
      const a = (Math.PI * 2 * i) / 8;
      const px = this.x + Math.cos(a) * d;
      const py = this.y + Math.sin(a) * d;
      starPath(g, px, py, r * 0.16 * (1 - t * 0.5), 0.3).fill({ color: i % 2 ? this.spark : 0xffffff, alpha });
    }
    this.label.position.set(this.x, this.y - r * (0.5 + 1.6 * t));
    this.label.alpha = alpha;
    return true;
  }
}
