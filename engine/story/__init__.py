"""Story mode: missions with a fixed map, objectives and star times (docs/STORY_PLAN.md).

A mission is a JSON file in ``engine/story/missions/`` (``c1m1.json`` = chapter 1,
mission 1). Like the presets, the files are data: every number of a mission lives there,
and the rules of its game are overrides on top of the Settlers preset (settlers always
stay; Emerson, Dec 22, 2026). Fields:

* ``map``: rows of tiles, drawn as they lie on the island. A tile is three characters and
  a space, and neighbouring rows are half a tile (two characters) apart. ``F06`` is a forest with
  the number 6 (F forest, H hills, P pasture, G fields, M mountains, D desert ``D--``),
  ``~05`` a fishing ground, ``...`` nothing. The sea around the land is added by itself.
* ``places``: name -> list of ``[row, tile]`` (every land corner of that tile) and
  ``[row, tile, corner]``; tiles are counted from 0 within the row, ``...`` included.
* ``harbors``: ``{"at": [row, tile, side], "resource": name or null}``.
* ``robber``: ``[row, tile]`` where the raider starts (with ``robber.enabled``).
* ``landing``: ``[row, tile, corner]`` where each of the player's settlers lands, in order.
* ``objectives``: ``{"id", "kind", ...}``; the kinds are in :mod:`engine.rules.mission`.
  With ``ordered`` (default) they come one after another.
* ``bots``: levels of the rivals (seats 1, 2, ...); the player is always seat 0.
* ``seed``: the game seed, the same for everyone.
* ``star_ms``: finishing within the first time gives 3 stars, within the second 2, else 1.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

from engine.board import coords
from engine.board.model import GeneratedBoard, Harbor
from engine.board.topology import Board, sea_around
from engine.settings import GameSettings, load_preset
from engine.settings.enums import Resource, Terrain

__all__ = ["BASE_PRESET", "PLAYER_SEAT", "Mission", "available_missions", "load_mission", "build_mission"]

BASE_PRESET = "settlers"
PLAYER_SEAT = 0
_ID = re.compile(r"^c([1-9])m([1-9])$")
_TILE, _ROW_SHIFT = 4, 2            # characters per tile, and the shift of each row
_BLANK, _DESERT = "...", "D--"
_TERRAIN = {"F": Terrain.FOREST, "H": Terrain.HILLS, "P": Terrain.PASTURE, "G": Terrain.FIELDS,
            "M": Terrain.MOUNTAINS, "D": Terrain.DESERT}
_FISHING = "~"


@dataclass(frozen=True)
class Mission:
    id: str
    chapter: int
    number: int
    seed: int
    overrides: dict[str, Any]            # rules on top of BASE_PRESET
    settings: GameSettings
    board: GeneratedBoard
    bots: tuple[str, ...]
    ordered: bool
    objectives: tuple[dict[str, Any], ...]   # places already turned into vertex ids ("at")
    landing: tuple[int, ...]
    star_ms: tuple[int, int]


def available_missions() -> list[str]:
    """Ids of the bundled missions, in the order they are played."""
    files = resources.files(__package__).joinpath("missions").iterdir()
    return sorted(p.name[:-5] for p in files if p.name.endswith(".json"))


@lru_cache(maxsize=None)
def load_mission(mission_id: str) -> Mission:
    """The bundled mission ``mission_id``; ``KeyError`` when there is none."""
    if not _ID.match(mission_id):
        raise KeyError(mission_id)
    path = resources.files(__package__).joinpath("missions", f"{mission_id}.json")
    if not path.is_file():
        raise KeyError(mission_id)
    return build_mission(mission_id, json.loads(path.read_text(encoding="utf-8")))


def build_mission(mission_id: str, data: dict[str, Any]) -> Mission:
    match = _ID.match(mission_id)
    if match is None:
        raise KeyError(mission_id)
    bots = tuple(data.get("bots", ()))
    overrides = data.get("settings", {})
    settings = load_preset(BASE_PRESET, overrides, players=1 + len(bots))
    grid = _tiles(data["map"])
    board = _board(grid, data, settings)
    places = {name: sorted({v for ref in refs for v in _corners(grid, board.board, ref)})
              for name, refs in data.get("places", {}).items()}
    return Mission(
        id=mission_id, chapter=int(match[1]), number=int(match[2]), seed=int(data["seed"]), overrides=overrides,
        settings=settings, board=board, bots=bots, ordered=bool(data.get("ordered", True)),
        objectives=tuple(_objective(o, places) for o in data["objectives"]),
        landing=tuple(_corners(grid, board.board, ref)[0] for ref in data["landing"]),
        star_ms=(int(data["star_ms"][0]), int(data["star_ms"][1])),
    )


# --------------------------------------------------------------------- map
def _tiles(rows: list[str]) -> list[list[tuple[coords.Hex, str]]]:
    """Per row, its tiles with their hexes (``...`` included, so tiles can be counted)."""
    grid = []
    for r, row in enumerate(rows):
        line = []
        for m in re.finditer(r"\S+", row):
            at, text = m.start(), m.group()
            if len(text) != _TILE - 1 or (at - r * _ROW_SHIFT) % _TILE:
                raise ValueError(f"map row {r}: {text!r} at column {at} is not on the grid")
            line.append((((at - r * _ROW_SHIFT) // _TILE, r), text))
        grid.append(line)
    return grid


def _board(grid: list[list[tuple[coords.Hex, str]]], data: dict[str, Any], settings: GameSettings) -> GeneratedBoard:
    tiles = {h: text for line in grid for h, text in line if text != _BLANK}
    land = {h for h, text in tiles.items() if text[0] != _FISHING}
    board = Board(land, sea_around(land, settings.board.sea_margin))
    terrain: list[Terrain | None] = [None] * len(board.hexes)
    token: list[int | None] = [None] * len(board.hexes)
    for h, text in tiles.items():
        i = board.hex_id[h]
        if text[0] != _FISHING:
            terrain[i] = _TERRAIN[text[0]]
        if text != _DESERT:
            token[i] = int(text[1:])
    ratios = settings.board.harbors
    harbors = []
    for hb in data.get("harbors", ()):
        r, k, side = hb["at"]
        edge = board.edge_id[coords.canon_edge(*grid[r][k][0], side)]
        res = None if hb["resource"] is None else Resource(hb["resource"])
        harbors.append(Harbor(edge=edge, vertices=board.edge_vertices[edge], resource=res,
                              ratio=ratios.generic_ratio if res is None else ratios.specific_ratio))
    robber = data.get("robber")
    return GeneratedBoard(
        board=board, terrain=tuple(terrain), token=tuple(token),
        fishing=frozenset(board.hex_id[h] for h, text in tiles.items() if text[0] == _FISHING), harbors=tuple(harbors),
        robber_start=board.hex_id[grid[robber[0]][robber[1]][0]] if robber and settings.robber.enabled else None)


def _corners(grid: list[list[tuple[coords.Hex, str]]], board: Board, ref: list[Any]) -> list[int]:
    h = grid[ref[0]][ref[1]][0]
    if len(ref) == 2:
        return [v for v in board.hex_vertices[board.hex_id[h]] if board.land_vertex(v)]
    return [board.vertex_id[coords.canon_vertex(*h, ref[2])]]


def _objective(raw: dict[str, Any], places: dict[str, list[int]]) -> dict[str, Any]:
    o = dict(raw)
    if "place" in o:
        o["at"] = places[o.pop("place")]
    return o
