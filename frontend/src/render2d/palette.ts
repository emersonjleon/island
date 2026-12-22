import type { Resource, Terrain } from "../protocol/types";

export const SEA = 0x1f5f8b;
export const SEA_EDGE = 0x2a6e9b;
/** Sea routes: a light-blue lane with a darker rim. */
export const ROUTE_WATER = 0x9fd8f2;
export const ROUTE_EDGE = 0x15496d;
export const WAVE = 0xbfe3f2;
export const SHALLOWS = 0x3f97b5;
export const SAND = 0xead6a0;
export const SAND_EDGE = 0xc9ad6e;
export const FISHING = 0x2f7aa6;
export const OUTLINE = 0x1d2a2e;
export const TOKEN_BG = 0xfbf3dc;
export const TOKEN_RING = 0xc9a86a;
export const TOKEN_TEXT = 0x1d2a2e;
export const TOKEN_RED = 0xb3261e;
export const SHADOW = 0x08202e;
export const PIER = 0x8a5a33;
export const PIER_DARK = 0x4e301a;
export const PIER_LIGHT = 0xa8733f;
export const ROPE = 0xd8b77a;
export const RIBBON_DARK = 0xb08a4a;
export const HIGHLIGHT = 0xffe066;
/** War: what soldiers may attack. */
export const ATTACK = 0xd63a2f;
export const RAIDER_CLOAK = 0x2b2f2a;
export const RAIDER_HOOD = 0x23271f;
export const RAIDER_OUTLINE = 0x0e100e;
export const RAIDER_SKIN = 0xb98a62;
export const RAIDER_SCARF = 0x6b1414;
export const RAIDER_EYES = 0x0b0b0b;
export const RAIDER_SACK = 0x9c7a4c;
export const RAIDER_LEATHER = 0x4a2e1a;
export const RAIDER_BLADE = 0xc8ccd0;
export const RAIDER_BLADE_EDGE = 0x55585c;

export const TERRAIN: Record<Terrain, number> = {
  forest: 0x3f8f45,
  pasture: 0xa5d16a,
  fields: 0xf0c94f,
  hills: 0xcd6f45,
  mountains: 0x9a9da3,
  desert: 0xecd9a6,
};

/** A darker shade of the terrain for each hex's rim. */
export const TERRAIN_EDGE: Record<Terrain, number> = {
  forest: 0x235b28,
  pasture: 0x6f9a3c,
  fields: 0xb68d1f,
  hills: 0x8f4425,
  mountains: 0x63666c,
  desert: 0xb89e62,
};

export const RESOURCE: Record<Resource, number> = {
  lumber: 0x2e7d32, brick: 0xc0603a, wool: 0x9ccc65, grain: 0xf2c94c, ore: 0x8d8f94, fish: 0x3f86b8,
};

export const PLAYER: Record<string, number> = {
  red: 0xc8372d, blue: 0x2f5fb3, white: 0xf4f1e8, orange: 0xe58a1f, green: 0x3c8a3f, brown: 0x7a5232,
  purple: 0x7b3fa0, teal: 0x1f9e93, pink: 0xe06aa8, yellow: 0xf2d43a, black: 0x262626, navy: 0x1d2f6b,
};

export function playerColour(name: string): number {
  return PLAYER[name] ?? 0x888888;
}

/** Number of pips under a dice number (probability out of 36). */
export function pips(token: number): number {
  return 6 - Math.abs(7 - token);
}

/** Unexplored land and sea under Growing sight. */
export const CLOUD = 0xdfe6ea;
export const CLOUD_LIGHT = 0xf7fafb;
