import { describe, expect, it } from "vitest";

import type { BoardMsg } from "../protocol/types";
import { fixture } from "../testing/fixtures";
import { landIslands } from "./geometry";

describe("landIslands", () => {
  it("finds one island on the classic board and splits land that does not touch", () => {
    const board = fixture<BoardMsg>("board.json");
    const land = board.hexes.filter((h) => h.land).length;
    expect(landIslands(board).map((i) => i.length)).toEqual([land]);
    // cut a far hex off: move it out to sea, two rings away from everything
    const far = { ...board.hexes.find((h) => h.land)!, q: 40, r: 40 };
    const split = { ...board, hexes: board.hexes.map((h) => (h.id === far.id ? far : h)) };
    expect(landIslands(split).map((i) => i.length)).toEqual([land - 1, 1]);
    expect(landIslands(split)[1]).toEqual([far.id]);
  });
});
