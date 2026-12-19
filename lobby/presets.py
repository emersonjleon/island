"""The game types offered when creating a game, and the settings a host may change.

Each game type is an engine preset (``engine/settings/presets``). The lobby shows a
short summary of each one ("stats") for every table size, and the "custom" type
lets the host change the settings listed in ``KNOBS``.
"""
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from django.utils.translation import gettext, gettext_lazy as _

from engine.settings import GameSettings, IslandLayout, Resource, available_presets, load_preset

CUSTOM = "custom"
MS_PER_SECOND = 1000
MIN_TABLE = 2
MAX_TABLE = 12

# Shown in this order; presets not listed here follow, under their own name.
PRESET_INFO = {
    "blitz": (_("Blitz"), _("Fast dice, quicker builds and fewer points to win.")),
    "classic": (_("Classic"), _("The standard island. Choose more players and the island and bank grow with them.")),
    "ages": (_("Ages"), _("The classic island with ages: pay fish to reach the Age of the Sea and the Golden Age for points, a bigger safe hand, faster builds and the megacity. 16 points.")),
    CUSTOM: (_("Custom"), _("Start from another game type or map and change the rules yourself.")),
}

# Other game types: not shown as cards, only as starting points at the top of Custom.
EXPERIMENTAL_INFO = {
    "islands": (_("Islands"), _("A mother island with small islets around it, with ages: from the Age of the Sea, build sea routes to reach the islets. The biggest building on each islet is worth 1 point. 16 points.")),
    "expanded": (_("Big"), _("A bigger island, bank and set of pieces for 5 or 6 players, and more points to win.")),
    "huge": (_("Huge"), _("A very big island for 7 or more players, and a long game.")),
    "ages_big": (_("Big with ages"), _("The big island for 5 or 6 players, with ages. 20 points.")),
    "ages_blitz": (_("Quick ages"), _("Fast dice and builds with ages: the Age of the Sea needs no city and research is shorter. 12 points.")),
    "ages_epic": (_("Epic ages"), _("A long game on a very big island with ages and many pieces, for up to 6 players. 30 points.")),
    "ages_settlers": (_("Settlers with ages"), _("Settlers stay on the island; they gather from the Age of the Sea and keep the raider away from the Golden Age. 16 points.")),
    "ages_explorer": (_("Explorers of the ages"), _("Settlers and ages on a hidden island: explore to find land and fishing grounds. 16 points.")),
    "settlers": (_("Settlers"), _("Settlers stay after the first settlements: every building needs one on the spot. Buy more, let them gather on 3, 11 and 2 or 12, and use them to keep the raider away.")),
    "explorer": (_("Explorer"), _("Settlers, and the island is hidden: you see only the land you have explored.")),
    "party": (_("Party"), _("Each roll puts cards on the hexes with that number: whoever clicks them first takes them, and your buildings still produce for you. Start with nothing. People only, no computer players.")),
    "party_settlers": (_("Party with settlers"), _("Party, but settlers stay on the island: click the cards and your fastest settler runs to fetch them. People only.")),
    "combat": (_("Combat"), _("Settlers and ages at war: an earlier Golden Age, then soldiers cut roads, plunder and besiege buildings. Choose any map. 20 points.")),
    "combat_sea": (_("Combat from the Age of the Sea"), _("Combat, but soldiers and attacks start in the Age of the Sea instead of the Golden Age. 20 points.")),
    "combat_quick": (_("Quick-ages combat"), _("Combat with cheaper ages (less fish, no city for the Age of the Sea), so the Golden Age and war come sooner. 20 points.")),
    "combat_raid": (_("Raid combat"), _("Combat without sieges: soldiers cut roads and sea routes and plunder, but no building is destroyed. 20 points.")),
    "friendly": (_("Friendly raider"), _("The classic island, but the raider leaves alone anyone with fewer than 4 points, what it takes goes back to the bank, and the bank holds 40 cards of each resource.")),
}


# ------------------------------------------------------------------- maps
@dataclass(frozen=True)
class IslandMap:
    """A map a custom game can choose: one island, a starting island with islets, or an
    archipelago of islands of about the same size.

    A map with several islands turns sailing (sea routes) on, since the other islands can
    only be reached by sea. Islets come on top of the starting island's land hexes; an
    archipelago shares that land plus ``extra_hexes`` among its ``islands``."""

    name: str
    label: Any
    description: Any
    islets: int = 0
    islet_size: int = 0
    islands: int = 0
    extra_hexes: int = 0

    @property
    def islet_hexes(self) -> int:
        """Land hexes the map adds to the starting island."""
        return self.islets * self.islet_size + self.extra_hexes

    @property
    def navigation(self) -> bool:
        return bool(self.islets or self.islands)

    def overrides(self, main_hexes: int) -> dict[str, Any]:
        """Settings for this map around a starting island of ``main_hexes`` land hexes."""
        if self.islands:
            return {"board": {"land_hexes": main_hexes + self.extra_hexes,
                              "islands": {"layout": IslandLayout.ARCHIPELAGO.value, "count": self.islands}},
                    "navigation": {"enabled": True}}
        if not self.islets:
            return {"board": {"islands": {"layout": IslandLayout.SINGLE.value}}, "navigation": {"enabled": False}}
        return {"board": {"land_hexes": main_hexes + self.islet_hexes,
                          "islands": {"layout": IslandLayout.MOTHER.value, "count": self.islets,
                                      "size": self.islet_size}},
                "navigation": {"enabled": True}}


MAPS = [
    IslandMap("single", _("One island"), _("The classic island, with no sea routes.")),
    IslandMap("mother", _("Mother island and islets"),
              _("A big starting island with 4 small islets around it. Sea routes are on to reach them."), 4, 4),
    IslandMap("archipelago", _("Archipelago"),
              _("5 islands of about the same size in a ring around a lagoon, each with the same mix of land. "
                "Everyone starts on one of them, or each player on their own. Sea routes are on to reach the others."),
              islands=5, extra_hexes=26),
]
MAPS_BY_NAME = {m.name: m for m in MAPS}


def map_of(settings: GameSettings) -> str:
    """The name of the map ``settings`` use ("" for islets that match no map)."""
    islands = settings.board.islands
    if islands.layout == IslandLayout.ARCHIPELAGO:
        return "archipelago"
    if islands.layout != IslandLayout.MOTHER:
        return "single"
    return next((m.name for m in MAPS if m.islets and (m.islets, m.islet_size) == (islands.count, islands.size)), "")


def experimental_names() -> list[str]:
    bundled = available_presets()
    return [p for p in EXPERIMENTAL_INFO if p in bundled]


def preset_names() -> list[str]:
    """The game types shown as cards (experimental ones are left out)."""
    bundled = available_presets()
    return [p for p in PRESET_INFO if p in bundled] + [
        p for p in bundled if p not in PRESET_INFO and p not in EXPERIMENTAL_INFO]


def _info(name: str):
    return PRESET_INFO.get(name) or EXPERIMENTAL_INFO.get(name)


def preset_label(name: str):
    info = _info(name)
    return info[0] if info else name.replace("_", " ").title()


def preset_description(name: str):
    info = _info(name)
    return info[1] if info else ""


# ------------------------------------------------------------------ knobs
@dataclass(frozen=True)
class Knob:
    """One setting the host can change in a custom game.

    ``path`` is where it lives in the settings; the form shows the value divided by
    ``factor`` (milliseconds as seconds). ``per_resource`` knobs set one number for
    every resource of a resource map.
    """

    name: str
    path: tuple[str, ...]
    group: str
    label: Any
    min: int = 0
    max: int = 0
    factor: int = 1
    boolean: bool = False
    per_resource: bool = False
    help: Any = ""

    def read(self, settings: GameSettings) -> int | bool:
        value: Any = settings
        for part in self.path:
            value = getattr(value, part)
        if self.per_resource:
            value = min(value[r] for r in Resource)
        if self.boolean:
            return bool(value)
        return int(value) // self.factor

    def override(self, value: int | bool) -> dict[str, Any]:
        """The overrides dict that sets this knob to ``value``."""
        leaf: Any = bool(value) if self.boolean else int(value) * self.factor
        if self.per_resource:
            leaf = {r.value: leaf for r in Resource}
        for part in reversed(self.path):
            leaf = {part: leaf}
        return leaf


KNOBS = [
    Knob("land_hexes", ("board", "land_hexes"), "island", _("Island size (land hexes)"), 7, 250,
         help=_("Blank grows the island with the number of players.")),
    Knob("red_may_touch", ("board", "red_may_touch"), "island", _("6 and 8 may be next to each other"), boolean=True),
    Knob("separate_starts", ("board", "islands", "separate_starts"), "island",
         _("Archipelago: each player starts on an island of their own"), boolean=True,
         help=_("Off, everyone starts on the same island.")),
    Knob("harbor_ratio", ("board", "harbors", "generic_ratio"), "island", _("Generic harbor trade (cards for 1)"), 1, 10),
    Knob("special_harbor_ratio", ("board", "harbors", "specific_ratio"), "island",
         _("Special harbor trade (cards for 1)"), 1, 10),
    Knob("roll_interval", ("clock", "roll_interval_ms"), "pace", _("Seconds between dice rolls"), 5, 120,
         factor=MS_PER_SECOND),
    Knob("road_time", ("build", "time_ms", "road"), "pace", _("Seconds to build a road"), 0, 600,
         factor=MS_PER_SECOND),
    Knob("settlement_time", ("build", "time_ms", "settlement"), "pace", _("Seconds to build a settlement"), 0, 600,
         factor=MS_PER_SECOND),
    Knob("city_time", ("build", "time_ms", "city"), "pace", _("Seconds to build a city"), 0, 600,
         factor=MS_PER_SECOND),
    Knob("bank_cards", ("economy", "bank", "per_resource"), "economy", _("Bank cards of each resource"), 0, 1000,
         per_resource=True, help=_("Blank grows the bank with the number of players.")),
    Knob("bank_ratio", ("economy", "trade", "bank_ratio"), "economy", _("Bank trade (cards for 1)"), 1, 10),
    Knob("settlement_yield", ("economy", "production_per", "settlement"), "economy",
         _("Resources a settlement produces"), 0, 10),
    Knob("city_yield", ("economy", "production_per", "city"), "economy", _("Resources a city produces"), 0, 10),
    Knob("roads", ("pieces", "roads"), "pieces", _("Roads"), 0, 200),
    Knob("settlements", ("pieces", "settlements"), "pieces", _("Settlements"), 1, 100),
    Knob("cities", ("pieces", "cities"), "pieces", _("Cities"), 0, 100),
    Knob("robber", ("robber", "enabled"), "robber", _("Raider on a 7"), boolean=True),
    Knob("card_limit", ("robber", "card_limit"), "robber", _("Safe hand size on a 7"), 0, 100,
         help=_("Players holding more cards than this lose some on a 7.")),
    Knob("steal_pct", ("robber", "steal_pct"), "robber", _("Share of the hand lost on a 7 (%)"), 0, 100),
    Knob("stay_pct", ("robber", "stay_pct"), "robber", _("Chance the raider stays put on a 7 (%)"), 0, 100),
    Knob("spare_setup", ("robber", "spare_setup"), "robber",
         _("Spare players still placing their first settlements"), boolean=True),
    Knob("target", ("victory", "target"), "victory", _("Points to win"), 5, 40),
]
KNOBS_BY_NAME = {k.name: k for k in KNOBS}

# Values shown in the summary that the host does not set with a quick rule.
INFO: dict[str, Any] = {
    "ages": lambda s: s.ages.enabled,
    "settlers_stay": lambda s: not s.settlers.leave_after_setup,
    "hidden_island": lambda s: s.visibility.map.value != "open",
    "longest_road_points": lambda s: s.victory.longest_road.points,
    "largest_army_points": lambda s: s.victory.largest_army.points,
    "largest_population_points": lambda s: (s.settlers.largest_population.points
                                          if not s.settlers.leave_after_setup else 0),
    "fish_ransom": lambda s: s.robber.fish_ransom,
    "friendly_robber": lambda s: s.robber.friendly_min_points,
    "robber_fishing": lambda s: s.robber.may_enter_fishing,
    "islets": lambda s: s.board.islands.count if s.board.islands.layout == IslandLayout.MOTHER else 0,
    "archipelago": lambda s: s.board.islands.count if s.board.islands.layout == IslandLayout.ARCHIPELAGO else 0,
    "navigation": lambda s: s.navigation.enabled,
    "party": lambda s: s.party.enabled,
    # Not a summary row: the custom form adds a map's islets to it.
    "main_hexes": lambda s: s.board.main_island_hexes,
}

# The setting each ``INFO`` value shows (so a lobby's "changed rules" list leaves it out).
INFO_PATHS = {
    "ages": "ages.enabled", "settlers_stay": "settlers.leave_after_setup", "hidden_island": "visibility.map",
    "longest_road_points": "victory.longest_road.points", "largest_army_points": "victory.largest_army.points",
    "largest_population_points": "settlers.largest_population.points", "fish_ransom": "robber.fish_ransom",
    "friendly_robber": "robber.friendly_min_points", "robber_fishing": "robber.may_enter_fishing",
    "islets": "board.islands.count", "archipelago": "board.islands.count", "navigation": "navigation.enabled", "party": "party.enabled",
}

# Summary values "This game" does not edit in place (the setting means the opposite, or
# the map stands for them).
NOT_EDITABLE = frozenset({"settlers_stay", "islets", "archipelago"})

# The summary shown for every game type: (label, knob or info names joined with " / ").
# The map (its islets and sea routes) is chosen above it, for every game type.
STATS = [
    (_("Island size (land hexes)"), ("land_hexes",)),
    (_("Points to win"), ("target",)),
    (_("Seconds between dice rolls"), ("roll_interval",)),
    (_("Bank cards of each resource"), ("bank_cards",)),
    (_("Roads / settlements / cities"), ("roads", "settlements", "cities")),
    (_("Seconds to build a road / settlement / city"), ("road_time", "settlement_time", "city_time")),
    (_("Bank trade (cards for 1)"), ("bank_ratio",)),
    (_("Raider on a 7"), ("robber",)),
    (_("Ages (Age of the Sea, Golden Age)"), ("ages",)),
    (_("Points for Royal Road / Biggest Militia / Largest Population"),
     ("longest_road_points", "largest_army_points", "largest_population_points")),
    (_("Settlers stay after the first settlements"), ("settlers_stay",)),
    (_("Hidden island to explore"), ("hidden_island",)),
    (_("Party: cards on the hexes for the fastest (no computer players)"), ("party",)),
    (_("Fish that buy off the raider (0 = off)"), ("fish_ransom",)),
    (_("Points before the raider can rob you (0 = always)"), ("friendly_robber",)),
    (_("The raider may enter fishing grounds"), ("robber_fishing",)),
]


@lru_cache(maxsize=None)
def preset_values(name: str, players: int) -> dict[str, int | bool]:
    """Every knob's value in preset ``name`` for a full table of ``players``."""
    settings = load_preset(name, {"players": {"max": players}}, players=players)
    return settings_values(settings)


def base_presets() -> list[str]:
    """The game types a custom game can start from: the new ones first, then every
    type shown as a card but Custom itself."""
    return experimental_names() + [p for p in preset_names() if p != CUSTOM]


def default_players(name: str) -> int:
    return load_preset(name).players.max


def presets_data() -> dict[str, Any]:
    """Everything the create-game page needs to show live summaries (JSON-ready)."""
    return {
        "presets": {
            name: {
                "players": default_players(name),
                "label": str(preset_label(name)),
                "map": map_of(load_preset(name)),
                "values": {n: preset_values(name, n) for n in range(MIN_TABLE, MAX_TABLE + 1)},
            }
            for name in preset_names() + experimental_names()
        },
        "stats": [{"label": str(label), "knobs": list(knobs)} for label, knobs in STATS],
        "custom": CUSTOM,
        # Maps every game type may choose; several islands turn sea routes on.
        # Maps every game type may choose; several islands turn sea routes on.
        "maps": {m.name: {"label": str(m.label), "islets": m.islets, "islands": m.islands,
                          "islet_hexes": m.islet_hexes, "navigation": m.navigation} for m in MAPS},
        # Where "This game" edits each value in Custom: a quick rule's field or a setting's input.
        "fields": {**{k.name: k.name for k in KNOBS},
                   **{name: "s:" + path for name, path in INFO_PATHS.items() if name not in NOT_EDITABLE}},
    }


def show(value: int | bool) -> str:
    if isinstance(value, bool):
        return gettext("Yes") if value else gettext("No")
    return str(value)


def stats_rows(values: dict[str, int | bool]) -> list[tuple[Any, str]]:
    """``STATS`` filled in with ``values``, as (label, text) for templates."""
    return [(label, " / ".join(show(values[k]) for k in knobs)) for label, knobs in STATS]


def settings_values(settings: GameSettings) -> dict[str, int | bool]:
    """Every knob's value, and the summary's other values (``INFO``)."""
    out = {k.name: k.read(settings) for k in KNOBS}
    for name, read in INFO.items():
        value = read(settings)
        out[name] = value if isinstance(value, bool) else int(value)
    return out
