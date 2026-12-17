"""``GameSettings``: every game number, with its default, bounds and stage.

Each field carries ``json_schema_extra={"label": "settings.<path>", "stage": N}``.
``stage`` is the design stage in which the feature arrives. A root validator
rejects non-default values of fields (and enum values) from stages above the
implemented stage; see :func:`stage_violations`.
"""

from __future__ import annotations

from collections.abc import Iterator
from enum import Enum
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator
from pydantic_core import PydanticCustomError, PydanticUndefined

from .enums import (
    AdjacencyTiming, BoardLayout, BoardShape, BuilderRequired, BuildKind, ConflictMode, ConflictRule, Cooldown, DevCardKind,
    DiceMode, InfoVisibility, IslandLayout, Landing, MapVisibility, MoveOnSeven, PartyLoot, ProductionLog, Resource,
    Rounding,
    RobberStart, ScoreVisibility, SeatOrder, SevenMover, SetupMode, ShortageRule, SpawnAt, StartTrigger, Terrain,
    TradeOffers, value_stage,
)
from .resolve import STANDARD_NUMBER_TOKENS, archipelago_sizes, resolve_board_counts

__all__ = [
    "IMPLEMENTED_STAGE", "EARLY_FEATURES", "feature_stage", "CURRENT_SCHEMA_VERSION", "GameSettings", "stage_violations",
    "PlayersSettings", "BoardSettings", "FishingGroundSettings", "HarborSettings", "ClockSettings",
    "EconomySettings", "CostSettings", "ProductionSettings", "StartingResourcesSettings",
    "BankSettings", "TradeRatioSettings", "PieceSettings", "BuildSettings", "BuildTimeSettings",
    "SetupSettings", "RobberSettings", "SettlerSettings", "ShelterSettings", "VisibilitySettings", "SightSettings",
    "VictorySettings", "LongestRoadSettings", "LongestSeaRouteSettings", "LargestArmySettings", "TradingSettings", "DevCardSettings",
    "AgesSettings", "IslandSettings", "NavigationSettings", "PartySettings", "AgeStep", "Age2Step", "Age3Step", "LargestPopulationSettings", "ConflictSettings",
]

IMPLEMENTED_STAGE = 2
"""Highest design stage the engine implements. Context key ``implemented_stage`` overrides it."""

EARLY_FEATURES: frozenset[str] = frozenset({
    "visibility.sight", "visibility.hidden_numbers", "visibility.map=growing",   # WP21/WP22
    "visibility.map=explored", "visibility.map=live_fog",                        # WP24
    "settlers.start_count", "settlers.max", "settlers.per_settlement", "settlers.per_city",
    "settlers.leave_after_setup",        # WP23
    "settlers.gather", "settlers.gather_rolls", "settlers.gather_cards", "settlers.block_robber",
    "settlers.largest_population",
    "economy.costs.settler", "settlers.builder_required=always",
    "robber.fish_ransom", "robber.friendly_min_points", "robber.stolen_to_bank",
    "robber.may_enter_fishing", "victory.time_limit_ms",                         # WP25
    "clock.dice_mode=deck", "clock.deck_reshuffle_at", "clock.pause_after_seven_ms",
    "visibility.scores=hidden_until_end", "robber.steal_rounding=ceil",
    "robber.move_on_seven=player", "robber.seven_mover", "robber.seven_move_ms", "robber.seven_steal",
    "robber.adjacency_timing=after_move", "trading.private_offers", "visibility.trade_offers=private",
    "settlers.build_reach_edges", "clock.host_pause", "clock.max_pause_ms",
    "settlers.shelter",                                                          # war WP47
    "conflict", "conflict.mode=raid", "economy.costs.soldier",                  # war WP48 (raid)
    "conflict.mode=war", "economy.costs.wall",                                   # war WP49
    "ages",                                                                      # WP26
    "board.islands", "navigation", "economy.costs.route", "pieces.routes",
    "build.time_ms.route",                                                       # islands WP40/WP41
    "economy.costs.boat", "pieces.boats", "build.time_ms.boat",                  # fishing boats WP42
    "party",                                                                     # party mode
})
"""Later-stage settings (``path``) and enum values (``path=value``) already available,
as the packages implementing them land. Emptied when ``IMPLEMENTED_STAGE`` reaches their stage."""

CURRENT_SCHEMA_VERSION = 2


def feature_stage(path: str, stage: int, value: str | None = None) -> int:
    """The stage at which setting ``path`` (or its enum ``value``) is available:
    ``stage``, or the implemented stage for an entry of :data:`EARLY_FEATURES`."""
    key = path if value is None else f"{path}={value}"
    return min(stage, IMPLEMENTED_STAGE) if key in EARLY_FEATURES else stage

_MAX_MS = 3_600_000
_MAX_COUNT = 1000

Count = Annotated[int, Field(ge=0, le=_MAX_COUNT)]
"""Non-negative bounded int used in resource / piece / card maps."""
Token = Annotated[int, Field(ge=1, le=80)]
"""A number-token value; checked against the dice range in ``GameSettings``."""
ResourceMap = dict[Resource, Count]


def setting(
    default: Any = PydanticUndefined,
    *,
    label: str,
    stage: int = 1,
    factory: Any = None,
    later_stage_above: tuple[int, int] | None = None,
    **constraints: Any,
) -> Any:
    """``Field`` with the label/stage metadata every setting needs.

    ``later_stage_above=(limit, stage)``: values greater than ``limit`` need ``stage``.
    """
    extra: dict[str, Any] = {"label": label, "stage": stage}
    if later_stage_above is not None:
        extra["later_stage_above"] = {"value": later_stage_above[0], "stage": later_stage_above[1]}
    if factory is not None:
        return Field(default_factory=factory, json_schema_extra=extra, **constraints)
    return Field(default, json_schema_extra=extra, **constraints)


def _error(code: str, message: str, **params: Any) -> PydanticCustomError:
    return PydanticCustomError(code, message, params)


class _Group(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)


# --------------------------------------------------------------------- players
class PlayersSettings(_Group):
    min: int = setting(2, label="settings.players.min", ge=2, le=12)
    max: int = setting(4, label="settings.players.max", ge=2, le=12)
    seat_order: SeatOrder = setting(SeatOrder.RANDOM, label="settings.players.seat_order")
    sized_for: int = setting(4, label="settings.players.sized_for", ge=2, le=12)
    """Player count the board size and bank are written for."""
    scale_for_more: bool = setting(True, label="settings.players.scale_for_more")
    """Bigger games scale the island and bank up (see ``settings.scaling``)."""
    min_land_per_player: int = setting(4, label="settings.players.min_land_per_player", ge=0, le=20)
    """Games with more than ``sized_for`` players need this many land hexes per player."""

    @model_validator(mode="after")
    def _min_le_max(self) -> Self:
        if self.min > self.max:
            raise _error("settings.players.min_gt_max", "players.min ({min}) > players.max ({max})",
                         min=self.min, max=self.max)
        return self


# ----------------------------------------------------------------------- board
class FishingGroundSettings(_Group):
    count: int | None = setting(None, label="settings.board.fishing_grounds.count", ge=0, le=250)
    """None = auto (6 at 19 land hexes, scaled)."""
    tokens: tuple[Token, ...] = setting((4, 5, 6, 8, 9, 10), label="settings.board.fishing_grounds.tokens",
                                        max_length=250)
    """Token values, cycled in order when the count differs from their number."""
    min_gap: int = setting(1, label="settings.board.fishing_grounds.min_gap", ge=0, le=5)
    """Minimum number of hexes between two fishing grounds."""

    @model_validator(mode="after")
    def _tokens_present(self) -> Self:
        if not self.tokens and self.count != 0:
            raise _error("settings.board.fishing_tokens_empty", "fishing_grounds.tokens is empty")
        return self


class HarborSettings(_Group):
    generic: int | None = setting(None, label="settings.board.harbors.generic", ge=0, le=250)
    """Generic (3:1) harbors. None = auto (4 at 19 land hexes, scaled)."""
    specific: dict[Resource, Annotated[int, Field(ge=0, le=50)]] = setting(
        {Resource.LUMBER: 1, Resource.WOOL: 1, Resource.GRAIN: 1, Resource.BRICK: 1, Resource.ORE: 1,
         Resource.FISH: 0},
        label="settings.board.harbors.specific")
    """Resource-specific (2:1) harbors per resource; never auto-scaled; missing = 0."""
    generic_ratio: int = setting(3, label="settings.board.harbors.generic_ratio", ge=1, le=10)
    specific_ratio: int = setting(2, label="settings.board.harbors.specific_ratio", ge=1, le=10)


MIN_MAIN_ISLAND = 7
"""Smallest starting island, the same as the smallest ``board.land_hexes``."""
MIN_ARCHIPELAGO_ISLAND = 3
"""Smallest island of an archipelago."""


class IslandSettings(_Group):
    layout: IslandLayout = setting(IslandLayout.SINGLE, label="settings.board.islands.layout")
    """``single``: one island (as always). ``mother``: a starting island and ``count`` islets.
    ``archipelago``: ``count`` islands of about the same size sharing ``board.land_hexes``."""
    count: int = setting(4, label="settings.board.islands.count", ge=1, le=12)
    """Islets around the starting island (``mother``); islands of the archipelago (``archipelago``)."""
    size: int = setting(4, label="settings.board.islands.size", ge=1, le=19)
    """Land hexes of each islet; they come out of ``board.land_hexes`` (``mother`` only)."""
    gap_min: int = setting(2, label="settings.board.islands.gap_min", ge=1, le=6)
    """Fewest sea hexes between two islands."""
    gap_max: int = setting(4, label="settings.board.islands.gap_max", ge=1, le=8)
    """Most sea hexes between an islet and the starting island."""
    dominion_points: int = setting(1, label="settings.board.islands.dominion_points", ge=0, le=5)
    """Island dominion (WP41): points for the player with the biggest building on each island
    other than a starting one. A tie keeps the holder."""
    separate_starts: bool = setting(False, label="settings.board.islands.separate_starts")
    """``archipelago`` only: each player starts on an island of their own (seat ``k`` on
    island ``k % count``, biggest first); off, everyone starts on the biggest island."""

    @model_validator(mode="after")
    def _gaps_ordered(self) -> Self:
        if self.gap_min > self.gap_max:
            raise _error("settings.board.islands.gap_min_gt_max", "islands.gap_min ({gap_min}) > gap_max ({gap_max})",
                         gap_min=self.gap_min, gap_max=self.gap_max)
        return self


class BoardSettings(_Group):
    land_hexes: int = setting(19, label="settings.board.land_hexes", ge=7, le=250)
    shape: BoardShape = setting(BoardShape.SPIRAL, label="settings.board.shape")
    layout: BoardLayout = setting(BoardLayout.RANDOM, label="settings.board.layout")
    seed: int | None = setting(None, label="settings.board.seed", ge=0, le=2**63 - 1)
    """Board seed for ``layout=seeded``. None = derived from the game seed."""
    terrain_counts: dict[Terrain, Annotated[int, Field(ge=0, le=250)]] | None = setting(
        None, label="settings.board.terrain_counts")
    """None = auto (see ``resolve``); explicit counts must sum to ``land_hexes`` (missing = 0)."""
    number_tokens: dict[Token, Annotated[int, Field(ge=0, le=250)]] | None = setting(
        None, label="settings.board.number_tokens")
    """token -> count. None = auto; explicit total must equal producing land hexes."""
    red_numbers: tuple[Token, ...] = setting((6, 8), label="settings.board.red_numbers", max_length=20)
    red_may_touch: bool = setting(False, label="settings.board.red_may_touch")
    red_rule_includes_fishing: bool = setting(True, label="settings.board.red_rule_includes_fishing")
    fishing_grounds: FishingGroundSettings = setting(label="settings.board.fishing_grounds",
                                                     factory=FishingGroundSettings)
    harbors: HarborSettings = setting(label="settings.board.harbors", factory=HarborSettings)
    robber_start: RobberStart = setting(RobberStart.DESERT, label="settings.board.robber_start")
    """``desert``: a random desert; on a board without deserts, a random land hex."""
    sea_margin: int = setting(2, label="settings.board.sea_margin", ge=1, le=6)
    """Rings of sea drawn around the island."""
    islands: IslandSettings = setting(label="settings.board.islands", stage=3, factory=IslandSettings)
    """Several islands (islands design, WP40). Hidden until the islands presets land."""

    @property
    def main_island_hexes(self) -> int:
        """Land hexes of the starting island (all of them with a single island)."""
        if self.islands.layout == IslandLayout.MOTHER:
            return self.land_hexes - self.islands.count * self.islands.size
        if self.islands.layout == IslandLayout.ARCHIPELAGO:
            return archipelago_sizes(self.land_hexes, self.islands.count)[0]
        return self.land_hexes

    @model_validator(mode="after")
    def _counts_consistent(self) -> Self:
        if self.islands.layout == IslandLayout.MOTHER:
            main = self.main_island_hexes
            if main < MIN_MAIN_ISLAND or main <= self.islands.size:
                raise _error("settings.board.islands.main_too_small",
                             "starting island of {main} hexes is too small (islets: {count} x {size})",
                             main=main, count=self.islands.count, size=self.islands.size)
        if self.islands.layout == IslandLayout.ARCHIPELAGO:
            smallest = archipelago_sizes(self.land_hexes, self.islands.count)[-1]
            if self.islands.count < 2 or smallest < MIN_ARCHIPELAGO_ISLAND:
                raise _error("settings.board.islands.archipelago_too_small",
                             "an archipelago needs 2 or more islands of {least} hexes or more "
                             "({land_hexes} hexes in {count} islands)",
                             least=MIN_ARCHIPELAGO_ISLAND, land_hexes=self.land_hexes, count=self.islands.count)
        if self.terrain_counts is not None:
            total = sum(self.terrain_counts.values())
            if total != self.land_hexes:
                raise _error("settings.board.terrain_sum",
                             "terrain_counts sum to {total}, land_hexes is {land_hexes}",
                             total=total, land_hexes=self.land_hexes)
        resolved = resolve_board_counts(self)
        producing = resolved.producing_land_hexes
        if producing < 1:
            raise _error("settings.board.no_producing_hexes", "the board has no producing land hex")
        if self.number_tokens is not None and len(resolved.number_tokens) != producing:
            raise _error("settings.board.token_count",
                         "number_tokens total {tokens} != producing land hexes {producing}",
                         tokens=len(resolved.number_tokens), producing=producing)
        if len(set(self.red_numbers)) != len(self.red_numbers):
            raise _error("settings.board.red_duplicates", "red_numbers has duplicates")
        token_values = set(self.number_tokens or STANDARD_NUMBER_TOKENS)
        unknown = sorted(set(self.red_numbers) - token_values)
        if unknown:
            raise _error("settings.board.red_not_token", "red_numbers {unknown} are not number token values",
                         unknown=unknown)
        return self


# ----------------------------------------------------------------------- clock
class ClockSettings(_Group):
    roll_interval_ms: int = setting(20000, label="settings.clock.roll_interval_ms", ge=5000, le=120000)
    dice_mode: DiceMode = setting(DiceMode.TWO_DICE, label="settings.clock.dice_mode")
    dice_count: int = setting(2, label="settings.clock.dice_count", stage=3, ge=1, le=4)
    dice_sides: int = setting(6, label="settings.clock.dice_sides", stage=3, ge=2, le=20)
    deck_reshuffle_at: int = setting(5, label="settings.clock.deck_reshuffle_at", stage=3, ge=0, le=30)
    """Dice deck: the deck is shuffled again when this many cards are left."""
    start_trigger: StartTrigger = setting(StartTrigger.FIRST_SETTLEMENT, label="settings.clock.start_trigger")
    pause_after_seven_ms: int = setting(0, label="settings.clock.pause_after_seven_ms", stage=3, ge=0, le=60000)
    allow_vote_pause: bool = setting(False, label="settings.clock.allow_vote_pause", stage=3)
    host_pause: bool = setting(True, label="settings.clock.host_pause", stage=3)
    """The person who created the game may pause it (and resume it); game time stops meanwhile."""
    max_pause_ms: int = setting(120000, label="settings.clock.max_pause_ms", stage=3, ge=10000, le=_MAX_MS)
    """With other people in the game, a pause ends by itself after this long (real time)."""
    setup_pick_timer_ms: int | None = setting(None, label="settings.clock.setup_pick_timer_ms", stage=3,
                                              ge=1000, le=600000)

    @property
    def min_roll(self) -> int:
        return self.dice_count

    @property
    def max_roll(self) -> int:
        return self.dice_count * self.dice_sides

    @property
    def robber_roll(self) -> int:
        """The roll that triggers the robber: the most likely sum (7 with two six-sided dice)."""
        return self.dice_count * (self.dice_sides + 1) // 2


# --------------------------------------------------------------------- economy
class CostSettings(_Group):
    road: ResourceMap = setting({Resource.BRICK: 1, Resource.LUMBER: 1}, label="settings.economy.costs.road")
    settlement: ResourceMap = setting(
        {Resource.BRICK: 1, Resource.LUMBER: 1, Resource.WOOL: 1, Resource.GRAIN: 1},
        label="settings.economy.costs.settlement")
    city: ResourceMap = setting({Resource.GRAIN: 2, Resource.ORE: 3}, label="settings.economy.costs.city")
    # Emerson (25 nov 2026): lumber, brick, 2 grain, ore and fish.
    megacity: ResourceMap = setting(
        {Resource.LUMBER: 1, Resource.BRICK: 1, Resource.GRAIN: 2, Resource.ORE: 1, Resource.FISH: 1},
        label="settings.economy.costs.megacity")
    dev_card: ResourceMap = setting({Resource.WOOL: 1, Resource.GRAIN: 1, Resource.ORE: 1},
                                    label="settings.economy.costs.dev_card", stage=2)
    dev_card_tier2: ResourceMap = setting({Resource.WOOL: 1, Resource.GRAIN: 1, Resource.ORE: 1, Resource.FISH: 1},
                                          label="settings.economy.costs.dev_card_tier2")
    """A tier II development (ages with ``ages.dev_tiers``)."""
    dev_card_tier3: ResourceMap = setting({Resource.WOOL: 1, Resource.GRAIN: 1, Resource.ORE: 1, Resource.FISH: 2},
                                          label="settings.economy.costs.dev_card_tier3")
    """A tier III development (ages with ``ages.dev_tiers``)."""
    settler: ResourceMap = setting(
        {Resource.WOOL: 1, Resource.GRAIN: 1, Resource.FISH: 2},
        label="settings.economy.costs.settler", stage=3)
    route: ResourceMap = setting({Resource.LUMBER: 1, Resource.WOOL: 1},
                                 label="settings.economy.costs.route", stage=3)
    """A sea route (hull and sail)."""
    boat: ResourceMap = setting({Resource.LUMBER: 1, Resource.WOOL: 1, Resource.FISH: 1},
                                label="settings.economy.costs.boat", stage=3)
    wall: ResourceMap = setting({Resource.BRICK: 2, Resource.ORE: 1},
                                label="settings.economy.costs.wall", stage=3)
    """The Wall (War, from ``conflict.attack_age``): more life and armour for a building."""
    """A fishing boat (``navigation.enabled``)."""
    soldier: ResourceMap = setting({Resource.ORE: 1, Resource.WOOL: 1, Resource.FISH: 1},
                                   label="settings.economy.costs.soldier", stage=3)
    """Turning a settler into a soldier (war; Emerson, Dec 4, 2026: ore, wool, fish)."""


class ProductionSettings(_Group):
    settlement: int = setting(1, label="settings.economy.production_per.settlement", ge=0, le=10)
    city: int = setting(2, label="settings.economy.production_per.city", ge=0, le=10)
    megacity: int = setting(4, label="settings.economy.production_per.megacity", ge=0, le=20)


class StartingResourcesSettings(_Group):
    granting_settlements: int = setting(2, label="settings.economy.starting_resources.granting_settlements",
                                        ge=0, le=10)
    """How many of a player's first settlements grant starting resources."""
    cards_per_hex: int = setting(1, label="settings.economy.starting_resources.cards_per_hex", ge=0, le=10)
    include_fishing: bool = setting(True, label="settings.economy.starting_resources.include_fishing")


class BankSettings(_Group):
    per_resource: dict[Resource, Count] = setting({r: 19 for r in Resource},
                                                  label="settings.economy.bank.per_resource")
    """Cards per resource. Input may be a single int applied to every resource."""
    shortage_rule: ShortageRule = setting(ShortageRule.CLASSIC, label="settings.economy.bank.shortage_rule")

    @field_validator("per_resource", mode="before")
    @classmethod
    def _int_to_map(cls, value: Any) -> Any:
        if isinstance(value, int) and not isinstance(value, bool):
            return {r: value for r in Resource}
        return value

    @field_validator("per_resource")
    @classmethod
    def _all_resources(cls, value: dict[Resource, int]) -> dict[Resource, int]:
        missing = [r.value for r in Resource if r not in value]
        if missing:
            raise _error("settings.economy.bank_missing", "bank.per_resource lacks {missing}", missing=missing)
        return {r: value[r] for r in Resource}


class TradeRatioSettings(_Group):
    bank_ratio: int = setting(4, label="settings.economy.trade.bank_ratio", ge=1, le=10)


class EconomySettings(_Group):
    costs: CostSettings = setting(label="settings.economy.costs", factory=CostSettings)
    production_per: ProductionSettings = setting(label="settings.economy.production_per",
                                                 factory=ProductionSettings)
    starting_materials: ResourceMap = setting(
        {Resource.BRICK: 4, Resource.LUMBER: 4, Resource.WOOL: 2, Resource.GRAIN: 2},
        label="settings.economy.starting_materials")
    starting_materials_from_bank: bool = setting(True, label="settings.economy.starting_materials_from_bank")
    starting_resources: StartingResourcesSettings = setting(label="settings.economy.starting_resources",
                                                            factory=StartingResourcesSettings)
    bank: BankSettings = setting(label="settings.economy.bank", factory=BankSettings)
    trade: TradeRatioSettings = setting(label="settings.economy.trade", factory=TradeRatioSettings)


# ---------------------------------------------------------------------- pieces
class PieceSettings(_Group):
    roads: int = setting(15, label="settings.pieces.roads", ge=0, le=200)
    settlements: int = setting(5, label="settings.pieces.settlements", ge=1, le=100)
    cities: int = setting(4, label="settings.pieces.cities", ge=0, le=100)
    megacities: int = setting(4, label="settings.pieces.megacities", ge=0, le=100)
    """Megacities upgrade an own city (the city piece returns). 0 disables them."""
    routes: int = setting(30, label="settings.pieces.routes", stage=3, ge=0, le=200)
    """Sea routes (``navigation.enabled``)."""
    boats: int = setting(3, label="settings.pieces.boats", stage=3, ge=0, le=50)
    """Fishing boats (``navigation.enabled``). 0 disables them."""


# ----------------------------------------------------------------------- build
class BuildTimeSettings(_Group):
    road: int = setting(3000, label="settings.build.time_ms.road", ge=0, le=600000)
    settlement: int = setting(8000, label="settings.build.time_ms.settlement", ge=0, le=600000)
    city: int = setting(10000, label="settings.build.time_ms.city", ge=0, le=600000)
    megacity: int = setting(15000, label="settings.build.time_ms.megacity", ge=0, le=600000)
    route: int = setting(4500, label="settings.build.time_ms.route", stage=3, ge=0, le=600000)
    boat: int = setting(6000, label="settings.build.time_ms.boat", stage=3, ge=0, le=600000)


class BuildSettings(_Group):
    time_ms: BuildTimeSettings = setting(label="settings.build.time_ms", factory=BuildTimeSettings)
    network_builds_timed: bool = setting(True, label="settings.build.network_builds_timed")
    refund_pct: int = setting(100, label="settings.build.refund_pct", ge=0, le=100)
    conflict: ConflictRule = setting(ConflictRule.FIRST_TO_FINISH, label="settings.build.conflict")


# ----------------------------------------------------------------------- setup
class SetupSettings(_Group):
    mode: SetupMode = setting(SetupMode.SETTLERS, label="settings.setup.mode")
    settlements: int = setting(2, label="settings.setup.settlements", ge=1, le=10)
    roads: int = setting(2, label="settings.setup.roads", ge=0, le=10)
    road_touches_new_settlement: bool = setting(True, label="settings.setup.road_touches_new_settlement")
    network_build_during_setup: bool = setting(False, label="settings.setup.network_build_during_setup")
    """False: a player builds on the network only after finishing their own setup."""
    bank_trade_during_setup: bool = setting(True, label="settings.setup.bank_trade_during_setup")


# ---------------------------------------------------------------------- robber
class RobberSettings(_Group):
    enabled: bool = setting(True, label="settings.robber.enabled")
    card_limit: int = setting(7, label="settings.robber.card_limit", ge=0, le=100)
    steal_pct: int = setting(50, label="settings.robber.steal_pct", ge=0, le=100)
    steal_rounding: Rounding = setting(Rounding.FLOOR, label="settings.robber.steal_rounding")
    require_over_limit: bool = setting(True, label="settings.robber.require_over_limit")
    require_adjacent: bool = setting(False, label="settings.robber.require_adjacent")
    adjacency_timing: AdjacencyTiming = setting(AdjacencyTiming.BEFORE_MOVE, label="settings.robber.adjacency_timing")
    stolen_to_bank: bool = setting(True, label="settings.robber.stolen_to_bank", stage=3)
    move_on_seven: MoveOnSeven = setting(MoveOnSeven.RANDOM_NEIGHBOUR, label="settings.robber.move_on_seven")
    seven_mover: SevenMover = setting(SevenMover.FEWEST_POINTS, label="settings.robber.seven_mover", stage=3)
    """With ``move_on_seven = player``: who places the robber on a 7 (ties among the fewest
    points: a random one of them)."""
    seven_move_ms: int = setting(20000, label="settings.robber.seven_move_ms", stage=3, ge=1000, le=_MAX_MS)
    """Time that player has to choose; then the robber moves by itself as usual."""
    seven_steal: int = setting(1, label="settings.robber.seven_steal", stage=3, ge=0, le=20)
    """Cards that player steals from a player beside the chosen hex (0 = none)."""
    stay_pct: int = setting(25, label="settings.robber.stay_pct", ge=0, le=100)
    """Chance (int %) that the robber stays where it is on a 7 instead of moving (Emerson, Nov 28, 2026)."""
    may_enter_fishing: bool = setting(False, label="settings.robber.may_enter_fishing", stage=3)
    may_enter_desert: bool = setting(True, label="settings.robber.may_enter_desert")
    knight_max_distance: int = setting(3, label="settings.robber.knight_max_distance", stage=2, ge=1, le=20)
    knight_steal: int = setting(1, label="settings.robber.knight_steal", stage=2, ge=0, le=20)
    friendly_min_points: int = setting(0, label="settings.robber.friendly_min_points", stage=3, ge=0, le=20)
    fish_ransom: int = setting(0, label="settings.robber.fish_ransom", stage=3, ge=0, le=20)
    """On a seven, a target holding at least this many fish loses exactly that many fish
    instead of the usual steal (0 = off). Meant for the Age of the Sea."""
    spare_setup: bool = setting(True, label="settings.robber.spare_setup")
    """Players still building their setup settlements and roads are never robbed (sevens, knights or monopoly)."""
    spare_setup_ms: int | None = setting(300000, label="settings.robber.spare_setup_ms", ge=0, le=_MAX_MS)
    """How long ``spare_setup`` lasts, from the start of the game (None = until the player finishes
    their setup). Afterwards a player who never finished their setup is robbed like anyone else,
    so an absent player cannot hoard the bank's cards forever."""


# --------------------------------------------------------------------- settlers
class LargestPopulationSettings(_Group):
    """With settlers that stay after setup: an award, like the Longest Road, for the
    player with the most settlers."""
    points: int = setting(2, label="settings.settlers.largest_population.points", ge=0, le=10)
    min: int = setting(3, label="settings.settlers.largest_population.min", ge=1, le=20)
    """Settlers needed to claim the award."""


class ShelterSettings(_Group):
    """Settlers a building of each kind can shelter (war design, WP47; Emerson, Dec 4, 2026:
    none in a settlement unless the host gives it room, 2 in a city, 3 in a megacity).
    A sheltered settler does not work, guard or gather, and cannot be attacked."""
    settlement: int = setting(0, label="settings.settlers.shelter.settlement", ge=0, le=10)
    city: int = setting(2, label="settings.settlers.shelter.city", ge=0, le=10)
    megacity: int = setting(3, label="settings.settlers.shelter.megacity", ge=0, le=10)


class SettlerSettings(_Group):
    start_count: int = setting(1, label="settings.settlers.start_count", stage=3, ge=1, le=10)
    max: int = setting(20, label="settings.settlers.max", stage=3, ge=1, le=20)
    """Hard cap of settlers per player (on top of the per-building allowance)."""
    per_settlement: int = setting(1, label="settings.settlers.per_settlement", stage=3, ge=0, le=10)
    per_city: int = setting(2, label="settings.settlers.per_city", stage=3, ge=0, le=10)
    """Settlers a player may have: per_settlement per settlement plus per_city per city
    (megacities count as cities), at least 1, at most ``max``. Both 0: just ``max``."""
    landing: Landing = setting(Landing.EVEN_COAST, label="settings.settlers.landing")
    ms_per_edge: int = setting(1500, label="settings.settlers.ms_per_edge", ge=100, le=60000)
    road_speed_pct: int = setting(200, label="settings.settlers.road_speed_pct", ge=100, le=1000)
    """Walking speed on the player's own roads, in percent of normal speed."""
    build_reach_edges: int = setting(0, label="settings.settlers.build_reach_edges", stage=3, ge=0, le=3)
    leave_after_setup: bool = setting(True, label="settings.settlers.leave_after_setup", stage=3)
    builder_required: BuilderRequired = setting(BuilderRequired.SETUP_ONLY, label="settings.settlers.builder_required")
    spawn_at: SpawnAt = setting(SpawnAt.OWN_BUILDING, label="settings.settlers.spawn_at")
    gather: bool = setting(False, label="settings.settlers.gather", stage=3)
    """A settler at rest gathers from the hexes around it when one of its numbers is rolled."""
    gather_rolls: list[Annotated[list[Token], Field(min_length=1, max_length=4)]] = setting(
        [[3], [11], [2, 12]], label="settings.settlers.gather_rolls", stage=3, min_length=1, max_length=6)
    """Numbers of the 1st, 2nd, 3rd... settler of a player (repeating)."""
    gather_cards: int = setting(1, label="settings.settlers.gather_cards", stage=3, ge=0, le=5)
    largest_population: LargestPopulationSettings = setting(
        label="settings.settlers.largest_population", stage=3, factory=LargestPopulationSettings)
    block_robber: bool = setting(False, label="settings.settlers.block_robber", stage=3)
    """Guard: the robber cannot move onto a hex with a settler standing still on one of its
    corners (a settler walking, aboard a boat or sheltered does not guard)."""
    shelter: ShelterSettings = setting(label="settings.settlers.shelter", stage=3, factory=ShelterSettings)

    @model_validator(mode="after")
    def _start_le_max(self) -> Self:
        if self.start_count > self.max:
            raise _error("settings.settlers.start_gt_max", "settlers.start_count ({start}) > settlers.max ({max})",
                         start=self.start_count, max=self.max)
        return self


# ------------------------------------------------------------------- visibility
class SightSettings(_Group):
    road: int = setting(1, label="settings.visibility.sight.road", ge=0, le=10)
    settlement: int = setting(1, label="settings.visibility.sight.settlement", ge=0, le=10)
    city: int = setting(2, label="settings.visibility.sight.city", ge=0, le=10)
    megacity: int = setting(3, label="settings.visibility.sight.megacity", ge=0, le=10)
    route: int = setting(1, label="settings.visibility.sight.route", ge=0, le=10)
    settler: int = setting(1, label="settings.visibility.sight.settler", ge=0, le=10)


class VisibilitySettings(_Group):
    map: MapVisibility = setting(MapVisibility.OPEN, label="settings.visibility.map")
    sight: SightSettings = setting(label="settings.visibility.sight", stage=3, factory=SightSettings)
    hidden_numbers: bool = setting(False, label="settings.visibility.hidden_numbers", stage=3)
    hands: InfoVisibility = setting(InfoVisibility.COUNTS, label="settings.visibility.hands")
    dev_cards: InfoVisibility = setting(InfoVisibility.COUNTS, label="settings.visibility.dev_cards", stage=2)
    scores: ScoreVisibility = setting(ScoreVisibility.SHOWN, label="settings.visibility.scores")
    production_log: ProductionLog = setting(ProductionLog.ALL, label="settings.visibility.production_log")
    trade_offers: TradeOffers = setting(TradeOffers.PUBLIC, label="settings.visibility.trade_offers", stage=2)


# ---------------------------------------------------------------------- victory
class LongestRoadSettings(_Group):
    min: int = setting(5, label="settings.victory.longest_road.min", ge=1, le=50)
    """Minimum road length (segments) to claim the award."""
    points: int = setting(2, label="settings.victory.longest_road.points", ge=0, le=10)


class LongestSeaRouteSettings(_Group):
    """The Longest Sea Route (Emerson, Dec 14, 2026): the longest trail of own roads and sea
    routes together that crosses the sea at least once. The Royal Road counts roads only."""
    min: int = setting(5, label="settings.victory.longest_sea_route.min", ge=1, le=50)
    """Minimum length (road and sea route segments) to claim the award."""
    points: int = setting(1, label="settings.victory.longest_sea_route.points", ge=0, le=10)


class LargestArmySettings(_Group):
    min: int = setting(3, label="settings.victory.largest_army.min", ge=1, le=50)
    """Minimum knights played to claim the award."""
    points: int = setting(2, label="settings.victory.largest_army.points", ge=0, le=10)


class BuildingPointsSettings(_Group):
    settlement: int = setting(1, label="settings.victory.building_points.settlement", ge=0, le=10)
    city: int = setting(2, label="settings.victory.building_points.city", ge=0, le=10)
    """Total points of a city (it replaces the settlement's points)."""
    megacity: int = setting(3, label="settings.victory.building_points.megacity", ge=0, le=20)
    """Total points of a megacity (it replaces the city's points)."""


class VictorySettings(_Group):
    target: int = setting(10, label="settings.victory.target", ge=5, le=40)
    building_points: BuildingPointsSettings = setting(label="settings.victory.building_points",
                                                      factory=BuildingPointsSettings)
    longest_road: LongestRoadSettings = setting(label="settings.victory.longest_road", stage=2,
                                                factory=LongestRoadSettings)
    longest_sea_route: LongestSeaRouteSettings = setting(label="settings.victory.longest_sea_route", stage=2,
                                                         factory=LongestSeaRouteSettings)
    largest_army: LargestArmySettings = setting(label="settings.victory.largest_army", stage=2,
                                                factory=LargestArmySettings)
    time_limit_ms: int | None = setting(None, label="settings.victory.time_limit_ms", stage=3,
                                        ge=60000, le=4 * _MAX_MS)


# ---------------------------------------------------------------------- trading
class TradingSettings(_Group):
    harbor_trade: bool = setting(True, label="settings.trading.harbor_trade")
    player_trades: bool = setting(True, label="settings.trading.player_trades", stage=2)
    offer_expiry_ms: int | None = setting(None, label="settings.trading.offer_expiry_ms", stage=2,
                                          ge=1000, le=600000)
    max_open_offers: int = setting(3, label="settings.trading.max_open_offers", stage=2, ge=1, le=20)
    private_offers: bool = setting(False, label="settings.trading.private_offers", stage=3)


# ------------------------------------------------------------------------ ages
def _age_step(slot: str, cost: dict[Resource, int], time_ms: int, cities: int, points: int,
              build_time_pct: int, extra_per_settlement: int, extra_per_city: int) -> type[_Group]:
    """The settings of advancing to one age (``ages.age2`` / ``ages.age3``): cost, research
    time, requirements and bonuses. One model per slot so every label is its own path."""
    pre = f"settings.ages.{slot}"
    title = slot.capitalize()

    def model(name: str, fields: dict[str, tuple[Any, Any]]) -> type[_Group]:
        ns: dict[str, Any] = {"__annotations__": {k: t for k, (t, _f) in fields.items()}, "__module__": __name__}
        ns.update({k: f for k, (_t, f) in fields.items()})
        return type(f"{title}{name}", (_Group,), ns)

    requires = model("Requires", {
        # cities (megacities count) and points needed to start the advance
        "cities": (int, setting(cities, label=f"{pre}.requires.cities", ge=0, le=20)),
        "points": (int, setting(0, label=f"{pre}.requires.points", ge=0, le=30)),
    })
    bonus = model("Bonus", {
        "points": (int, setting(points, label=f"{pre}.bonus.points", ge=0, le=10)),
        # extra fish per own building on a producing fishing ground (adds up over the ages)
        "fish_per_fishing_building": (int, setting(1, label=f"{pre}.bonus.fish_per_fishing_building", ge=0, le=5)),
        # extra cards per own settlement / city (megacities too) on every producing hex
        # (add up over the ages)
        "extra_per_settlement": (int, setting(extra_per_settlement, label=f"{pre}.bonus.extra_per_settlement",
                                              ge=0, le=5)),
        "extra_per_city": (int, setting(extra_per_city, label=f"{pre}.bonus.extra_per_city", ge=0, le=5)),
        # raises the safe hand size on a 7 (adds up over the ages)
        "card_limit": (int, setting(1, label=f"{pre}.bonus.card_limit", ge=0, le=10)),
        # build times in percent from this age on (the highest age reached counts)
        "build_time_pct": (int, setting(build_time_pct, label=f"{pre}.bonus.build_time_pct", ge=10, le=100)),
    })
    return model("Step", {
        "cost": (ResourceMap, setting(cost, label=f"{pre}.cost")),
        "time_ms": (int, setting(time_ms, label=f"{pre}.time_ms", ge=0, le=_MAX_MS)),
        "requires": (requires, setting(label=f"{pre}.requires", factory=requires)),
        "bonus": (bonus, setting(label=f"{pre}.bonus", factory=bonus)),
    })


# Costs from the WP28 bot batches (docs/AGES_DESIGN.md, "Balance"); Emerson (23 nov
# 2026): Age II needs a city and Age III gives 3 points. Extra production per age is a
# setting, off by default (buildings produce as in the classic game).
# Emerson (25 nov 2026): the Golden Age gives 2 points.
# Emerson (24 nov 2026): advancing costs one of each land resource plus 2 fish (Age of
# the Sea) or 3 fish (Golden Age).
_ONE_OF_EACH = {Resource.LUMBER: 1, Resource.BRICK: 1, Resource.WOOL: 1, Resource.GRAIN: 1, Resource.ORE: 1}
Age2Step = _age_step("age2", {**_ONE_OF_EACH, Resource.FISH: 2},
                     30000, cities=1, points=1, build_time_pct=85, extra_per_settlement=0, extra_per_city=0)
Age3Step = _age_step("age3", {**_ONE_OF_EACH, Resource.FISH: 3},
                     45000, cities=2, points=2, build_time_pct=70, extra_per_settlement=0, extra_per_city=0)


AgeStep = Age2Step | Age3Step


class AgesSettings(_Group):
    """Ages (docs/AGES_DESIGN.md): each player advances on their own, paying (always
    with fish) and waiting a research time, for points and bonuses."""
    enabled: bool = setting(False, label="settings.ages.enabled")
    unlock: dict[BuildKind, Annotated[int, Field(ge=1, le=3)]] = setting(
        {BuildKind.ROAD: 1, BuildKind.SETTLEMENT: 1, BuildKind.CITY: 1, BuildKind.MEGACITY: 3,
         BuildKind.ROUTE: 2, BuildKind.BOAT: 2},
        label="settings.ages.unlock")
    """The age each construction needs (missing kinds: age I)."""
    dev_tiers: bool = setting(True, label="settings.ages.dev_tiers")
    """Advanced developments: tier II and III decks (``dev_cards.deck_tier2`` / ``deck_tier3``),
    bought from the matching age on."""
    age2: Age2Step = setting(label="settings.ages.age2", factory=Age2Step)  # type: ignore[valid-type]
    age3: Age3Step = setting(label="settings.ages.age3", factory=Age3Step)  # type: ignore[valid-type]
    fish_ransom_age: int = setting(2, label="settings.ages.fish_ransom_age", ge=1, le=3)
    """With ages on, ``robber.fish_ransom`` only protects players in this age or later."""
    settler_gather_age: int = setting(2, label="settings.ages.settler_gather_age", ge=1, le=3)
    """With ages on, settlers only gather (``settlers.gather``) for players in this age or later."""
    settler_guard_age: int = setting(3, label="settings.ages.settler_guard_age", ge=1, le=3)
    """With ages on, settlers only keep the robber away (``settlers.block_robber``) for players
    in this age or later."""


# ------------------------------------------------------------------- navigation
class NavigationSettings(_Group):
    """Sailing (islands design, WP41). With ages on, sea routes also need
    ``ages.unlock.route`` (the Age of the Sea)."""
    enabled: bool = setting(False, label="settings.navigation.enabled")
    """Sea routes may be built (off by default, also with ages)."""
    segments_per_purchase: int = setting(2, label="settings.navigation.segments_per_purchase", ge=1, le=5)
    """Segments one paid sea route gives (Emerson, Dec 9, 2026: two): the first is built
    now, the others are free routes to build later."""
    boat_fish: int = setting(1, label="settings.navigation.boat_fish", ge=0, le=5)
    """Fish a fishing boat at rest gets each time the number of a hex around its sea corner
    is rolled (a fishing ground; and the robber is not on that hex)."""
    boat_ms_per_edge: int = setting(1000, label="settings.navigation.boat_ms_per_edge", ge=100, le=60000)
    """Game ms a fishing boat takes to sail one edge between two sea corners."""
    boat_capacity: int = setting(2, label="settings.navigation.boat_capacity", ge=0, le=10)
    """Settlers one fishing boat carries at a time (0: boats carry nobody)."""
    settler_founds_coast: bool = setting(False, label="settings.navigation.settler_founds_coast")
    """A settler standing on the coast of an island other than the starting one may build a
    settlement there without a road reaching it (Emerson, Dec 14, 2026: optional, off by default)."""


# ------------------------------------------------------------------------- war
class ConflictSettings(_Group):
    """War (docs/WAR_PLAN.md). Peace: nothing new. Raid: soldiers cut roads and sea routes
    and plunder buildings. War: sieges and Walls too. Needs settlers that stay after setup."""
    mode: ConflictMode = setting(ConflictMode.PEACE, label="settings.conflict.mode")
    attack_age: int = setting(3, label="settings.conflict.attack_age", ge=1, le=3)
    """With ages on, making soldiers and attacking need this age (the Golden Age)."""
    min_target_age: int = setting(2, label="settings.conflict.min_target_age", ge=1, le=3)
    """With ages on, players below this age cannot be attacked."""
    attack_up_only: bool = setting(False, label="settings.conflict.attack_up_only")
    """A player may only attack players with at least as many points."""
    army_max: int = setting(8, label="settings.conflict.army_max", ge=1, le=20)
    """Most soldiers per player (they count against the settler cap too)."""
    train_ms: int = setting(10000, label="settings.conflict.train_ms", ge=0, le=_MAX_MS)
    """Time a settler needs in an own city or megacity to become a soldier, and back."""
    tick_ms: int = setting(1000, label="settings.conflict.tick_ms", ge=100, le=60000)
    """Combat time step: every tick each soldier strikes once."""
    reach: int = setting(1, label="settings.conflict.reach", ge=0, le=3)
    """Edges a soldier reaches: enemies on its corner or this many edges away."""
    soldier_life: int = setting(50, label="settings.conflict.soldier_life", ge=1, le=1000)
    soldier_attack: int = setting(5, label="settings.conflict.soldier_attack", ge=0, le=1000)
    settler_life: int = setting(20, label="settings.conflict.settler_life", ge=1, le=1000)
    road_life: int = setting(50, label="settings.conflict.road_life", ge=1, le=1000)
    route_life: int = setting(50, label="settings.conflict.route_life", ge=1, le=1000)
    repair_per_roll: int = setting(20, label="settings.conflict.repair_per_roll", ge=0, le=1000)
    """Life a damaged piece gets back each roll in which nobody struck it."""
    plunder_ms: int = setting(10000, label="settings.conflict.plunder_ms", ge=0, le=_MAX_MS)
    """Time soldiers stay beside an enemy building to plunder it."""
    plunder_max: int = setting(3, label="settings.conflict.plunder_max", ge=0, le=20)
    """Cards one plunder takes at most (one per soldier there)."""
    # Sieges (War only, WP49)
    settlement_life: int = setting(100, label="settings.conflict.settlement_life", ge=1, le=5000)
    city_life: int = setting(200, label="settings.conflict.city_life", ge=1, le=5000)
    megacity_life: int = setting(300, label="settings.conflict.megacity_life", ge=1, le=5000)
    wall_life: int = setting(150, label="settings.conflict.wall_life", ge=0, le=5000)
    """Life a Wall adds to its building."""
    wall_armour: int = setting(2, label="settings.conflict.wall_armour", ge=0, le=1000)
    """Each blow on a building with a Wall does this much less."""
    truce_ms: int = setting(60000, label="settings.conflict.truce_ms", ge=0, le=_MAX_MS)
    """A building that just lost a level cannot be besieged for this long."""
    protected_buildings: int = setting(2, label="settings.conflict.protected_buildings", ge=0, le=10)
    """A siege never destroys a player's last buildings: this many always stay."""
    arrow_damage: int = setting(4, label="settings.conflict.arrow_damage", ge=0, le=1000)
    """Each tick a megacity shoots the nearest enemy soldier in ``arrow_reach`` for this much."""
    arrow_reach: int = setting(1, label="settings.conflict.arrow_reach", ge=0, le=3)
    shelter_defence: bool = setting(True, label="settings.conflict.shelter_defence")
    """Soldiers sheltered in a building strike the nearest enemy soldier in reach."""


# ------------------------------------------------------------------------ party
class PartySettings(_Group):
    """Party mode (Emerson, Dec 14, 2026): each roll puts cards on the producing hexes and the
    first player to click them takes them (with settlers staying, a settler walks there).
    No computer players."""
    enabled: bool = setting(False, label="settings.party.enabled")
    loot: PartyLoot = setting(PartyLoot.EXTRA, label="settings.party.loot")
    free_cards: int = setting(1, label="settings.party.free_cards", ge=1, le=10)
    """Cards anyone may take that each producing hex (not the raider's) gets per roll."""
    token_ms: int = setting(5000, label="settings.party.token_ms", ge=1000, le=60000)
    """How long the cards stay on a hex before going back to the bank."""
    tie_window: int = setting(150, label="settings.party.tie_window", ge=0, le=2000)
    """Milliseconds: clicks (or settlers arriving) this close after the first one share the draw
    for the cards."""
    others_take: int = setting(1, label="settings.party.others_take", ge=1, le=10)
    """Shared loot: the most a player takes per click from a hex where they have no building."""
    city_direct: int = setting(1, label="settings.party.city_direct", ge=0, le=10)
    """Shared loot: cards a city or megacity pays straight to its owner; the rest of its
    production goes on the pile (a settlement puts all of its production on the pile)."""
    accumulate: bool = setting(False, label="settings.party.accumulate")
    """Cards a roll puts on a hex that still has cards join that pile (and its time starts
    again) instead of making a second pile."""
    grab_cooldown_ms: int = setting(0, label="settings.party.grab_cooldown_ms", ge=0, le=30000)
    """After taking cards, a player must wait this long before reaching for more (0: no wait)."""


# -------------------------------------------------------------------- dev cards
class DevCardSettings(_Group):
    deck: dict[DevCardKind, Annotated[int, Field(ge=0, le=100)]] = setting(
        {DevCardKind.KNIGHT: 14, DevCardKind.VICTORY_POINT: 5, DevCardKind.ROAD_BUILDING: 2,
         DevCardKind.YEAR_OF_PLENTY: 2, DevCardKind.MONOPOLY: 2},
        label="settings.dev_cards.deck")
    refill: bool = setting(True, label="settings.dev_cards.refill")
    """A fresh copy of ``deck`` is shuffled in when it runs out, so cards never run out."""
    cooldown: Cooldown = setting(Cooldown.PER_ROLL, label="settings.dev_cards.cooldown")
    cooldown_ms: int | None = setting(None, label="settings.dev_cards.cooldown_ms", ge=0, le=600000)
    vp_cards_must_be_played: bool = setting(True, label="settings.dev_cards.vp_cards_must_be_played")
    """Off: a victory point card counts as soon as it is bought (and is never played)."""
    victory_point_points: int = setting(1, label="settings.dev_cards.victory_point_points", ge=0, le=10)
    road_building_roads: int = setting(2, label="settings.dev_cards.road_building_roads", ge=0, le=10)
    year_of_plenty_cards: int = setting(2, label="settings.dev_cards.year_of_plenty_cards", ge=0, le=10)
    # Advanced developments (docs/AGES_DESIGN.md, "Desarrollos mejorados"): bought with
    # ages on and ``ages.dev_tiers``, up to the buyer's age. Each tier has its own deck.
    deck_tier2: dict[DevCardKind, Annotated[int, Field(ge=0, le=100)]] = setting(
        {DevCardKind.VETERAN_KNIGHT: 6, DevCardKind.FISHING_FLEET: 3, DevCardKind.MERCHANT: 3,
         DevCardKind.CAUSEWAY: 2, DevCardKind.BOUNTIFUL_HARVEST: 2, DevCardKind.VICTORY_POINT: 4},
        label="settings.dev_cards.deck_tier2")
    deck_tier3: dict[DevCardKind, Annotated[int, Field(ge=0, le=100)]] = setting(
        {DevCardKind.ELITE_KNIGHT: 4, DevCardKind.ARCHITECT: 2, DevCardKind.GREAT_MARKET: 2,
         DevCardKind.TRIBUTE: 2, DevCardKind.VICTORY_POINT: 5},
        label="settings.dev_cards.deck_tier3")
    tier1_vp_cards: int = setting(3, label="settings.dev_cards.tier1_vp_cards", ge=0, le=100)
    """Victory point cards in the first-tier deck (in place of the count in ``deck``) while
    advanced developments are on: with ages, most victory points move to tiers II and III."""
    veteran_max_distance: int = setting(4, label="settings.dev_cards.veteran_max_distance", ge=1, le=20)
    elite_max_distance: int = setting(5, label="settings.dev_cards.elite_max_distance", ge=1, le=20)
    strong_knight_steal: int = setting(1, label="settings.dev_cards.strong_knight_steal", ge=0, le=20)
    """Cards a veteran or elite knight steals."""
    strong_knight_hoard_steal: int = setting(2, label="settings.dev_cards.strong_knight_hoard_steal", ge=0, le=20)
    """Cards it steals instead from a player holding more than their robber card limit."""
    fleet_rolls: int = setting(3, label="settings.dev_cards.fleet_rolls", ge=1, le=50)
    fleet_fish: int = setting(1, label="settings.dev_cards.fleet_fish", ge=0, le=10)
    """Extra fish per own building on a producing fishing ground while a fishing fleet is on."""
    merchant_rolls: int = setting(3, label="settings.dev_cards.merchant_rolls", ge=1, le=50)
    great_market_rolls: int = setting(5, label="settings.dev_cards.great_market_rolls", ge=1, le=50)
    market_ratio: int = setting(2, label="settings.dev_cards.market_ratio", ge=1, le=10)
    """Bank trade ratio for any resource while a merchant or great market is on."""
    effect_max_pct: int = setting(200, label="settings.dev_cards.effect_max_pct", ge=100, le=1000)
    """Playing a card whose effect is still on adds its rolls, up to this percent of one card's."""
    causeway_roads: int = setting(3, label="settings.dev_cards.causeway_roads", ge=0, le=10)
    harvest_cards: int = setting(3, label="settings.dev_cards.harvest_cards", ge=0, le=10)
    harvest_max_fish: int = setting(1, label="settings.dev_cards.harvest_max_fish", ge=0, le=10)
    architect_rolls: int = setting(5, label="settings.dev_cards.architect_rolls", ge=1, le=50)
    architect_discount: int = setting(2, label="settings.dev_cards.architect_discount", ge=0, le=10)
    """Cards (never fish) taken off the next city or megacity while an architect is on."""
    tribute_cards: int = setting(3, label="settings.dev_cards.tribute_cards", ge=0, le=20)
    """Random cards each player with more points gives the tribute's player."""

    @model_validator(mode="after")
    def _cooldown_ms_given(self) -> Self:
        if self.cooldown is Cooldown.MS and self.cooldown_ms is None:
            raise _error("settings.dev_cards.cooldown_ms_missing", "cooldown 'ms' needs cooldown_ms")
        return self


# ------------------------------------------------------------------------- root
class GameSettings(_Group):
    """All per-game settings. Validate raw input with ``parse_settings`` (runs migrations)."""

    schema_version: int = setting(CURRENT_SCHEMA_VERSION, label="settings.schema_version",
                                  ge=CURRENT_SCHEMA_VERSION, le=CURRENT_SCHEMA_VERSION)
    preset: str = setting("classic", label="settings.preset", pattern=r"^[a-z0-9_]{1,32}$")
    players: PlayersSettings = setting(label="settings.players", factory=PlayersSettings)
    board: BoardSettings = setting(label="settings.board", factory=BoardSettings)
    clock: ClockSettings = setting(label="settings.clock", factory=ClockSettings)
    economy: EconomySettings = setting(label="settings.economy", factory=EconomySettings)
    pieces: PieceSettings = setting(label="settings.pieces", factory=PieceSettings)
    build: BuildSettings = setting(label="settings.build", factory=BuildSettings)
    setup: SetupSettings = setting(label="settings.setup", factory=SetupSettings)
    robber: RobberSettings = setting(label="settings.robber", factory=RobberSettings)
    settlers: SettlerSettings = setting(label="settings.settlers", factory=SettlerSettings)
    visibility: VisibilitySettings = setting(label="settings.visibility", factory=VisibilitySettings)
    victory: VictorySettings = setting(label="settings.victory", factory=VictorySettings)
    trading: TradingSettings = setting(label="settings.trading", factory=TradingSettings)
    dev_cards: DevCardSettings = setting(label="settings.dev_cards", stage=2, factory=DevCardSettings)
    ages: AgesSettings = setting(label="settings.ages", stage=3, factory=AgesSettings)
    navigation: NavigationSettings = setting(label="settings.navigation", stage=3, factory=NavigationSettings)
    party: PartySettings = setting(label="settings.party", stage=3, factory=PartySettings)
    conflict: ConflictSettings = setting(label="settings.conflict", stage=3, factory=ConflictSettings)

    @model_validator(mode="after")
    def _check_stage(self, info: ValidationInfo) -> Self:
        implemented = IMPLEMENTED_STAGE
        if info.context and "implemented_stage" in info.context:
            implemented = int(info.context["implemented_stage"])
        violations = stage_violations(self, implemented)
        if violations:
            fields = ", ".join(
                f"{v['field']}" + (f"={v['value']}" if "value" in v else "") + f" (stage {v['stage']})"
                for v in violations)
            raise _error("settings.later_stage",
                         "not available before a later stage (implemented: {implemented}): {fields}",
                         implemented=implemented, fields=fields, violations=violations)
        return self

    @model_validator(mode="after")
    def _check_cross_fields(self) -> Self:
        self._check_tokens_in_dice_range()
        self._check_pieces_cover_setup()
        self._check_bank_covers_starting_materials()
        self._check_island_fits_players()
        self._check_war_has_settlers()
        return self

    def _check_war_has_settlers(self) -> None:
        if self.conflict.mode is not ConflictMode.PEACE and self.settlers.leave_after_setup:
            raise _error("settings.conflict.needs_settlers",
                         "conflict.mode {mode} needs settlers that stay (settlers.leave_after_setup = false)",
                         mode=self.conflict.mode.value)

    def _check_island_fits_players(self) -> None:
        players = self.players
        need = players.max * players.min_land_per_player
        if players.max > players.sized_for and self.board.land_hexes < need:
            raise _error("settings.board.too_small_for_players",
                         "{players} players need at least {need} land hexes, the island has {land}",
                         players=self.players.max, need=need, land=self.board.land_hexes)

    def _check_tokens_in_dice_range(self) -> None:
        clock = self.clock
        resolved = resolve_board_counts(self)
        values = set(resolved.number_tokens) | set(resolved.fishing_tokens) | set(self.board.red_numbers)
        if self.settlers.gather:
            values |= {v for group in self.settlers.gather_rolls for v in group}
        bad = sorted(v for v in values if not clock.min_roll <= v <= clock.max_roll or v == clock.robber_roll)
        if bad:
            raise _error("settings.board.token_out_of_range",
                         "token values {bad} are outside the dice range or equal the robber roll", bad=bad)

    def _check_pieces_cover_setup(self) -> None:
        if self.setup.settlements > self.pieces.settlements or self.setup.roads > self.pieces.roads:
            raise _error("settings.setup.exceeds_pieces", "setup needs more pieces than a player has")

    def _check_bank_covers_starting_materials(self) -> None:
        if not self.economy.starting_materials_from_bank:
            return
        bank = self.economy.bank.per_resource
        short = sorted(r.value for r, n in self.economy.starting_materials.items()
                       if n * self.players.max > bank[r])
        if short:
            raise _error("settings.economy.bank_too_small",
                         "bank cannot pay starting materials of {resources} to {players} players",
                         resources=short, players=self.players.max)


# ------------------------------------------------------------------ stage check
def _enum_values(value: Any) -> Iterator[Enum]:
    if isinstance(value, Enum):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _enum_values(k)
            yield from _enum_values(v)
    elif isinstance(value, (tuple, list)):
        for item in value:
            yield from _enum_values(item)


def _field_extra(model_cls: type[BaseModel], name: str) -> dict[str, Any]:
    extra = model_cls.model_fields[name].json_schema_extra
    return extra if isinstance(extra, dict) else {}


def _walk(model: BaseModel, default: BaseModel, path: str, parent_stage: int, implemented: int,
          out: list[dict[str, Any]]) -> None:
    cls = type(model)
    for name in cls.model_fields:
        extra = _field_extra(cls, name)
        field_path = f"{path}.{name}" if path else name
        stage = feature_stage(field_path, max(parent_stage, int(extra.get("stage", 1))))
        value, default_value = getattr(model, name), getattr(default, name)
        if isinstance(value, BaseModel):
            _walk(value, default_value, field_path, stage, implemented, out)
            continue
        if stage > implemented and value != default_value:
            out.append({"field": field_path, "stage": stage})
            continue
        for enum_value in _enum_values(value):
            v_stage = feature_stage(field_path, value_stage(enum_value), enum_value.value)
            if v_stage > implemented:
                out.append({"field": field_path, "value": enum_value.value, "stage": v_stage})
        above = extra.get("later_stage_above")
        if above and isinstance(value, int) and value > above["value"] and above["stage"] > implemented:
            out.append({"field": field_path, "value": value, "stage": above["stage"]})


def stage_violations(settings: GameSettings, implemented: int = IMPLEMENTED_STAGE) -> list[dict[str, Any]]:
    """Non-default later-stage fields and later-stage enum values, as ``{field, stage[, value]}``."""
    out: list[dict[str, Any]] = []
    _walk(settings, GameSettings.model_construct(), "", 1, implemented, out)
    return out
