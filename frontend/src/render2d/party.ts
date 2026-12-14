// Party mode: the cards lying on a hex after a roll. Each pile is a medallion in the
// resource's colour with its icon, on a soft star with rounded tips that turns slowly; more
// than one card shows as a small stack under it with a "×n" badge. It pops in, pulses gently,
// and a ring shows the time left. When someone grabs it, a few sparks fly and "+n" rises in
// the taker's colour.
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
export const STACK_STEP = 1.1;

const CREAM = 0xfff6d8;
const GOLD = 0xffd34d;

export interface PileSprite {
  box: Container;
  /** The star behind the medallion (turned every frame). */
  star: Graphics;
}

/** A star with ``points`` rounded tips, centred on (0, 0). */
function roundStar(r: number, points: number, colour: number, alpha: number): Graphics {
  const pts: number[] = [];
  for (let i = 0; i < points * 2; i++) {
    const a = (Math.PI * i) / points - Math.PI / 2;
    const rr = i % 2 === 0 ? r : r * 0.62;
    pts.push(Math.cos(a) * rr, Math.sin(a) * rr);
  }
  // The thick round-joined outline in the same colour rounds the tips off.
  return new Graphics().poly(pts).fill({ color: colour, alpha })
    .stroke({ width: r * 0.22, color: colour, alpha, join: "round" });
}

/** The pile's sprite, centred on (0, 0); ``u`` is the hex radius in pixels. */
export function drawPile(pile: PartyPile, u: number, mine: boolean): PileSprite {
  const box = new Container();
  const r = u * PILE_R;
  const res = pile.resource as Resource;
  const colour = P.RESOURCE[res] ?? 0xffffff;
  const star = roundStar(r * 1.42, 6, mine ? GOLD : 0xffffff, mine ? 0.7 : 0.5);
  const g = new Graphics().circle(2, 3, r * 1.05).fill({ color: P.SHADOW, alpha: 0.4 });
  // A small stack of cards under the medallion when it holds more than one.
  const under = Math.min(2, pile.cards - 1);
  for (let i = under; i >= 1; i--) {
    g.circle(i * r * 0.14, i * r * 0.16, r).fill(CREAM).stroke({ width: 2, color: P.OUTLINE, alpha: 0.7 });
  }
  g.circle(0, 0, r).fill(CREAM).stroke({ width: 3, color: mine ? GOLD : P.OUTLINE })
    .circle(0, 0, r * 0.8).fill(colour)
    .ellipse(-r * 0.25, -r * 0.38, r * 0.42, r * 0.18).fill({ color: 0xffffff, alpha: 0.3 });
  box.addChild(star, g, icon(res, r * 1.05, ICON_DARK[res] ?? 0xffffff));
  if (pile.cards > 1) {
    const badge = new Graphics().circle(r * 0.74, -r * 0.74, r * 0.42).fill(P.OUTLINE).stroke({ width: 2, color: 0xffffff });
    const t = new Text({ text: `×${pile.cards}`, style: { fontFamily: "system-ui, sans-serif", fontSize: r * 0.46,
      fontWeight: "700", fill: 0xffffff } });
    t.anchor.set(0.5);
    t.position.set(r * 0.74, -r * 0.74);
    box.addChild(badge, t);
  }
  return { box, star };
}

/** A short pop-in, then a gentle pulse; the star turns slowly. */
export function animatePile(s: PileSprite, now: number, born: number, scale: number): void {
  const t = Math.max(0, Math.min(1, (now - born) / POP_MS));
  const pop = 1 - (1 - t) ** 3;
  s.box.scale.set(scale * Math.max(0.05, pop) * (1 + 0.04 * Math.sin(now / 160)));
  s.star.rotation = now / 2400;
}

/** Where the ``index``-th of ``count`` piles on one hex sits, as an offset in pile radii. */
export function stackOffset(index: number, count: number): { dx: number; dy: number } {
  if (count <= 1) return { dx: 0, dy: 0 };
  const a = -Math.PI / 2 + (Math.PI * 2 * index) / count;
  return { dx: Math.cos(a) * STACK_STEP, dy: Math.sin(a) * STACK_STEP };
}

/** The time ring: the share of the pile's life still left, as an arc around it. */
export function drawPileRing(g: Graphics, x: number, y: number, r: number, left: number): void {
  const a0 = -Math.PI / 2;
  const R = r * 1.18;
  g.circle(x, y, R).stroke({ width: r * 0.14, color: 0x000000, alpha: 0.25 });
  if (left > 0) {
    g.moveTo(x + Math.cos(a0) * R, y + Math.sin(a0) * R)
      .arc(x, y, R, a0, a0 + Math.PI * 2 * left)
      .stroke({ width: r * 0.14, color: left > 0.3 ? 0xffffff : 0xff6b4a, cap: "round" });
  }
}

/** A few sparks out of a grabbed pile, and "+n" rising in the taker's colour. */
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
      g.circle(px, py, r * 0.09 * (1 - t * 0.5)).fill({ color: i % 2 ? this.spark : 0xffffff, alpha });
    }
    this.label.position.set(this.x, this.y - r * (0.5 + 1.6 * t));
    this.label.alpha = alpha;
    return true;
  }
}
