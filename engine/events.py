"""Server -> client events (protocol §4.3), as Pydantic v2 models.

Every event has ``k`` (discriminator) and ``at`` (game ms when it happened) and
carries resulting values, never text. Events are frozen; build them with keyword
arguments, e.g. ``DiceRolled(at=now, dice=[3, 4], sum=7, next_roll_at=now + iv)``.
Resource maps are ``dict[Resource, int]``; seat-keyed maps are ``dict[int, ...]``
(serialised with string keys, e.g. ``{"2": {...}}``).

Audience (used by ``views.filter_events``):

* ``audience = "public"``: everyone gets :meth:`Event.public` (the full event,
  except :class:`Produced` with ``visibility.production_log = own``);
* ``audience = "private"``: the event's ``seat`` gets the full event; everyone
  else (other seats and spectators, ``viewer=None``) gets :meth:`Event.redacted`,
  which may return ``None`` (event not sent).

Hand-related redaction follows ``settings.visibility.hands``: ``open`` -> full
event, ``counts`` -> the resource map replaced by its total (``<field>_count``),
``hidden`` -> not sent.
"""
from __future__ import annotations

from typing import Annotated, Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from engine.settings.enums import BuildKind, DevCardKind, InfoVisibility, ProductionLog, Resource, ScoreVisibility, TradeOffers
from engine.settings.models import VisibilitySettings

__all__ = [
    "Event", "AnyEvent", "EVENT_TYPES", "parse_event", "event_json_schema",
    "ClockStarted", "DiceRolled", "Produced", "RobberStole", "RobberMoved", "RobberChoice", "RobberPlaced", "Hand", "SettlerLanded",
    "SettlerPath", "SettlerStepEvent", "SettlerArrived", "SettlerBoarded", "SettlerAshore", "SettlerSheltered", "SettlerLeft",
    "BoatLaunched", "BoatPath", "BoatStep", "BoatArrived", "ConstructionStarted",
    "ConstructionCancelled", "Built", "PieceRemoved", "Guard", "SoldierTraining", "SoldierReady", "SoldierOrders", "AttackStarted", "AttackWarning", "WallBuilt", "Combat", "UnitFell", "Plundered", "SetupComplete", "StartingResources", "StartingMaterials", "Traded",
    "Points", "LongestRoad", "LongestSeaRoute", "DevCardBought", "DevCardPlayed", "LargestArmy", "OfferPosted", "OfferClosed", "Buildable", "Resigned", "GameOver", "Revealed", "NumbersRevealed", "SettlersGathered", "Sight",
    "AgeAdvanceStarted", "AgeAdvanceCancelled", "AgeReached", "LargestPopulation", "IslandDominion", "GamePaused", "GameResumed",
    "PartyCards", "PartyTaken", "PartyGone", "MissionProgress",
]

ResMap = dict[Resource, int]
_DEFAULT_VIS = VisibilitySettings()


class Event(BaseModel):
    """Base class. Subclasses set ``k`` (Literal) and their fields."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    audience: ClassVar[Literal["public", "private"]] = "public"
    k: str
    at: int

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def public(self, viewer: int | None, vis: VisibilitySettings) -> dict[str, Any] | None:
        """Form sent to ``viewer`` for public events."""
        return self.to_dict()

    def redacted(self, vis: VisibilitySettings) -> dict[str, Any] | None:
        """Form of a private event for non-owners. Default: not sent."""
        return None

    def view_for(self, viewer: int | None, vis: VisibilitySettings | None = None) -> dict[str, Any] | None:
        """The JSON dict ``viewer`` (seat, or None = spectator) receives, or None."""
        vis = vis or _DEFAULT_VIS
        if self.audience == "public":
            return self.public(viewer, vis)
        if viewer is not None and viewer == getattr(self, "seat"):
            return self.to_dict()
        return self.redacted(vis)

    def _hand_redacted(self, field_name: str) -> dict[str, Any]:
        d = self.to_dict()
        d[f"{field_name}_count"] = sum(d.pop(field_name).values())
        return d

    def _by_hands(self, vis: VisibilitySettings, field_name: str) -> dict[str, Any] | None:
        if vis.hands is InfoVisibility.OPEN:
            return self.to_dict()
        if vis.hands is InfoVisibility.COUNTS:
            return self._hand_redacted(field_name)
        return None


def _offer_seen(seat: int, to: list[int] | None, viewer: int | None, vis: VisibilitySettings) -> bool:
    """Whether ``viewer`` hears of an offer of ``seat`` addressed ``to`` (None: everyone)."""
    if to is None or vis.trade_offers is TradeOffers.PUBLIC:
        return True
    return viewer is not None and (viewer == seat or viewer in to)


# ------------------------------------------------------------------ clock
class ClockStarted(Event):
    k: Literal["clock_started"] = "clock_started"
    next_roll_at: int


class DiceRolled(Event):
    """``deck_left``: cards left in the dice deck after this roll (None when the game rolls dice)."""
    k: Literal["dice_rolled"] = "dice_rolled"
    dice: list[int]
    sum: int
    next_roll_at: int | None
    deck_left: int | None = None


class Produced(Event):
    """``gains``: seat -> resources received; ``skipped``: resource -> reason code
    (e.g. ``"bank_shortage"``, ``"robber"``)."""
    k: Literal["produced"] = "produced"
    roll: int
    gains: dict[int, ResMap]
    skipped: dict[Resource, str] = Field(default_factory=dict)

    def public(self, viewer: int | None, vis: VisibilitySettings) -> dict[str, Any] | None:
        d = self.to_dict()
        if vis.production_log is ProductionLog.OWN:
            d["gains"] = {k: v for k, v in d["gains"].items() if viewer is not None and k == str(viewer)}
        return d


# ----------------------------------------------------------------- robber
class RobberStole(Event):
    k: Literal["robber_stole"] = "robber_stole"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    lost: ResMap

    def redacted(self, vis: VisibilitySettings) -> dict[str, Any] | None:
        return self._by_hands(vis, "lost")


class RobberMoved(Event):
    """Under fog a player gets ``None`` for a hex they have not seen (and nothing
    when neither hex is seen)."""
    k: Literal["robber_moved"] = "robber_moved"
    from_hex: int | None
    to_hex: int


class RobberChoice(Event):
    """On a 7 with ``robber.move_on_seven = player``: ``seat`` places the robber before ``until``
    (else it moves by itself, with a ``RobberMoved``)."""
    k: Literal["robber_choice"] = "robber_choice"
    seat: int
    until: int


class RobberPlaced(Event):
    """``seat`` placed the robber (a ``RobberMoved`` follows) and stole ``stolen`` cards from
    ``victim`` (None: nobody; the kinds go only to the two players, in ``Hand``)."""
    k: Literal["robber_placed"] = "robber_placed"
    seat: int
    victim: int | None = None
    stolen: int = 0


# ------------------------------------------------------------------- hand
class Hand(Event):
    """A player's full hand after a change (resulting values)."""
    k: Literal["hand"] = "hand"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    hand: ResMap

    def redacted(self, vis: VisibilitySettings) -> dict[str, Any] | None:
        return self._by_hands(vis, "hand")


# --------------------------------------------------------------- settlers
class SettlerLanded(Event):
    k: Literal["settler_landed"] = "settler_landed"
    settler: int
    seat: int
    vertex: int


class SettlerPath(Event):
    """The vertices still queued after the current step (empty = path cleared)."""
    k: Literal["settler_path"] = "settler_path"
    settler: int
    path: list[int]


class SettlerStepEvent(Event):
    k: Literal["settler_step"] = "settler_step"
    settler: int
    edge: int
    from_v: int
    to_v: int
    t0: int
    t1: int


class SettlerArrived(Event):
    k: Literal["settler_arrived"] = "settler_arrived"
    settler: int
    vertex: int


class SettlerBoarded(Event):
    """The settler went aboard a fishing boat (its vertex follows the boat from now on)."""
    k: Literal["settler_boarded"] = "settler_boarded"
    settler: int
    seat: int
    boat: int
    vertex: int


class SettlerAshore(Event):
    """The settler left its boat for the land corner ``vertex``."""
    k: Literal["settler_ashore"] = "settler_ashore"
    settler: int
    seat: int
    boat: int
    vertex: int


class SettlerSheltered(Event):
    """The settler went into (``inside``) or came out of its own building at ``vertex``
    (war design, WP47). Inside it does not work or guard."""
    k: Literal["settler_sheltered"] = "settler_sheltered"
    settler: int
    seat: int
    vertex: int
    inside: bool


class SettlerLeft(Event):
    """The settler is removed from the map."""
    k: Literal["settler_left"] = "settler_left"
    settler: int
    seat: int


# ------------------------------------------------------------------ boats
class BoatLaunched(Event):
    """A finished fishing boat is on the water (right after its ``built`` event)."""
    k: Literal["boat_launched"] = "boat_launched"
    boat: int
    seat: int
    vertex: int


class BoatPath(Event):
    """The sea corners a boat still sails to after the current edge (empty = stops there)."""
    k: Literal["boat_path"] = "boat_path"
    boat: int
    seat: int
    path: list[int]


class BoatStep(Event):
    k: Literal["boat_step"] = "boat_step"
    boat: int
    seat: int
    edge: int
    from_v: int
    to_v: int
    t0: int
    t1: int


class BoatArrived(Event):
    k: Literal["boat_arrived"] = "boat_arrived"
    boat: int
    seat: int
    vertex: int


# ----------------------------------------------------------- construction
class ConstructionStarted(Event):
    k: Literal["construction_started"] = "construction_started"
    id: int
    seat: int
    kind: BuildKind
    target: int
    builder: int | None
    t0: int
    t1: int
    paid: ResMap


class ConstructionCancelled(Event):
    """``reason``: code such as ``"conflict"``, ``"builder_left"``, ``"cancelled"``."""
    k: Literal["construction_cancelled"] = "construction_cancelled"
    id: int
    seat: int
    reason: str
    refund: ResMap


class Built(Event):
    k: Literal["built"] = "built"
    seat: int
    kind: BuildKind
    target: int
    points_after: int

    def public(self, viewer: int | None, vis: VisibilitySettings) -> dict[str, Any] | None:
        """With hidden scores, other players get it without ``points_after``."""
        d = self.to_dict()
        if vis.scores is not ScoreVisibility.SHOWN and viewer != self.seat:
            del d["points_after"]
        return d


class PieceRemoved(Event):
    """A finished piece of ``seat`` lost a level (war design, WP47): a road or sea route
    (``target`` an edge) or a settlement left the board (``now_kind`` None); a city became
    a settlement, a megacity a city (``now_kind``). ``reason``: what did it (a code such as
    ``"raid"`` or ``"siege"``)."""
    k: Literal["piece_removed"] = "piece_removed"
    seat: int
    kind: BuildKind
    target: int
    now_kind: BuildKind | None = None
    reason: str
    points_after: int

    def public(self, viewer: int | None, vis: VisibilitySettings) -> dict[str, Any] | None:
        """With hidden scores, other players get it without ``points_after``."""
        d = self.to_dict()
        if vis.scores is not ScoreVisibility.SHOWN and viewer != self.seat:
            del d["points_after"]
        return d


class SoldierTraining(Event):
    """War: ``settler`` started turning into a soldier (``soldier`` true) or back into a
    settler; it is ready at ``done_ms`` unless it walks away (``soldier_ready`` never comes)."""
    k: Literal["soldier_training"] = "soldier_training"
    settler: int
    seat: int
    soldier: bool
    done_ms: int


class SoldierReady(Event):
    """War: ``settler`` is now a soldier (``soldier`` true) or a settler again; ``cancelled``:
    it walked away first and stays as it was (a soldier's price is given back)."""
    k: Literal["soldier_ready"] = "soldier_ready"
    settler: int
    seat: int
    soldier: bool
    cancelled: bool = False


class SoldierOrders(Event):
    """War: the soldiers' target (``kind`` road / route / plunder with ``target``; none)."""
    k: Literal["soldier_orders"] = "soldier_orders"
    seat: int
    soldiers: list[int]
    kind: str
    target: int | None = None


class AttackStarted(Event):
    """War: ``by`` started striking ``seat``'s piece (``kind`` road / route / plunder, the
    edge or vertex ``target``), so the defender can answer."""
    k: Literal["attack_started"] = "attack_started"
    by: int
    seat: int
    kind: str
    target: int


class AttackWarning(Event):
    """War: ``by``'s soldiers are on their way to strike ``seat``'s piece (``kind`` road /
    route / plunder / siege, the edge or vertex ``target``); the first arrives at ``arrive_ms``."""
    k: Literal["attack_warning"] = "attack_warning"
    by: int
    seat: int
    kind: str
    target: int
    arrive_ms: int


class WallBuilt(Event):
    """War: ``seat`` put a Wall around its building on ``vertex`` (``built``), or it fell
    with the building's level (``built`` false)."""
    k: Literal["wall_built"] = "wall_built"
    seat: int
    vertex: int
    built: bool = True


class Combat(Event):
    """War, every tick with blows: the life now of the settlers and soldiers struck
    (``units``: settler id -> life) and of the pieces struck or repaired (``pieces``:
    ``"road:<edge>"`` / ``"route:<edge>"`` / ``"bld:<vertex>"`` -> life; full life when
    repaired). ``arrows``: settler id -> vertex of the megacity or sheltered soldiers that
    shot it this tick."""
    k: Literal["combat"] = "combat"
    units: dict[int, int] = Field(default_factory=dict)
    pieces: dict[str, int] = Field(default_factory=dict)
    arrows: dict[int, int] = Field(default_factory=dict)


class UnitFell(Event):
    """War: a settler or soldier of ``seat`` fell (``by`` struck the last blow); ``settler_left`` follows."""
    k: Literal["unit_fell"] = "unit_fell"
    settler: int
    seat: int
    by: int
    soldier: bool


class Plundered(Event):
    """War: ``by``'s soldiers plundered ``seat``'s building on ``vertex`` and took ``lost``.
    Private to the two players; others get the count (``visibility.hands``)."""
    k: Literal["plundered"] = "plundered"
    audience: ClassVar[Literal["public", "private"]] = "public"
    seat: int
    by: int
    vertex: int
    lost: ResMap

    def public(self, viewer: int | None, vis: VisibilitySettings) -> dict[str, Any] | None:
        if viewer is not None and viewer in (self.seat, self.by):
            return self.to_dict()
        return self._by_hands(vis, "lost")


class Guard(Event):
    """The hexes the robber may not enter now because a settler stands guard on one of
    their corners (``settlers.block_robber``); sent whenever the set changes."""
    k: Literal["guard"] = "guard"
    hexes: list[int]


# ------------------------------------------------------------------ setup
class SetupComplete(Event):
    k: Literal["setup_complete"] = "setup_complete"
    seat: int


class StartingResources(Event):
    k: Literal["starting_resources"] = "starting_resources"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    gained: ResMap

    def redacted(self, vis: VisibilitySettings) -> dict[str, Any] | None:
        return self._by_hands(vis, "gained")


class StartingMaterials(Event):
    k: Literal["starting_materials"] = "starting_materials"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    materials: ResMap

    def redacted(self, vis: VisibilitySettings) -> dict[str, Any] | None:
        return self._by_hands(vis, "materials")


# ------------------------------------------------------------------ trade
class Traded(Event):
    k: Literal["traded"] = "traded"
    seat: int
    give: ResMap
    get: ResMap
    ratio: int
    via: Literal["bank", "harbor"]


# ---------------------------------------------------------------- victory
class Points(Event):
    """With ``visibility.scores = hidden_until_end`` only the player gets their own score
    (everyone sees all scores in ``GameOver``)."""
    k: Literal["points"] = "points"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    points: int

    def redacted(self, vis: VisibilitySettings) -> dict[str, Any] | None:
        return self.to_dict() if vis.scores is ScoreVisibility.SHOWN else None


class LongestRoad(Event):
    """Road lengths or the Longest Road holder changed (``seat`` None: nobody holds it)."""
    k: Literal["longest_road"] = "longest_road"
    seat: int | None
    previous: int | None
    lengths: dict[int, int]


class LongestSeaRoute(Event):
    """Sea route lengths (roads and sea routes, crossing the sea) or the Longest Sea Route
    holder changed (``seat`` None: nobody holds it)."""
    k: Literal["longest_sea_route"] = "longest_sea_route"
    seat: int | None
    previous: int | None
    lengths: dict[int, int]


# -------------------------------------------------------------- dev cards
class DevCardBought(Event):
    """``seat`` bought ``card``. Others see it per ``visibility.dev_cards``: ``open``
    the card, ``counts`` the purchase without the card, ``hidden`` nothing."""
    k: Literal["dev_card_bought"] = "dev_card_bought"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    card: DevCardKind
    deck_left: int
    tier: int = 1

    def redacted(self, vis: VisibilitySettings) -> dict[str, Any] | None:
        if vis.dev_cards is InfoVisibility.OPEN:
            return self.to_dict()
        if vis.dev_cards is InfoVisibility.COUNTS:
            d = self.to_dict()
            del d["card"]
            return d
        return None


class DevCardPlayed(Event):
    """``seat`` played ``card``. Knight: ``hex`` and ``victim`` (None: nobody to rob),
    ``stolen`` cards taken (the kinds go only to the two players, in ``Hand``); the
    veteran and elite knights the same. Year of plenty and bountiful harvest: ``took``
    (from the bank, public). Monopoly: ``resource`` and ``taken`` (seat -> count).
    Tribute: ``taken`` (seat -> count). Road building and causeway: ``roads`` free roads.
    Fishing fleet, merchant, great market and architect: ``rolls`` left of the effect;
    architect also ``discount`` (cards off the next city or megacity)."""
    k: Literal["dev_card_played"] = "dev_card_played"
    seat: int
    card: DevCardKind
    hex: int | None = None
    victim: int | None = None
    stolen: int = 0
    took: ResMap = Field(default_factory=dict)
    resource: Resource | None = None
    taken: dict[int, int] = Field(default_factory=dict)
    roads: int = 0
    rolls: int = 0
    discount: ResMap = Field(default_factory=dict)


class LargestArmy(Event):
    """Knights played or the Largest Army holder changed (``seat`` None: nobody)."""
    k: Literal["largest_army"] = "largest_army"
    seat: int | None
    previous: int | None
    knights: dict[int, int]


# ---------------------------------------------------------------- trade board
class OfferPosted(Event):
    """``seat`` put offer ``offer`` on the trade board: they give ``give`` for ``get``.
    ``expires_at``: game ms when it is taken down, or None (stays until taken).
    ``to``: the only seats that may accept it (None: anyone). With ``visibility.trade_offers
    = private`` nobody else hears of it."""
    k: Literal["offer_posted"] = "offer_posted"
    offer: int
    seat: int
    give: ResMap
    get: ResMap
    expires_at: int | None = None
    to: list[int] | None = None

    def public(self, viewer: int | None, vis: VisibilitySettings) -> dict[str, Any] | None:
        return self.to_dict() if _offer_seen(self.seat, self.to, viewer, vis) else None


class OfferClosed(Event):
    """Offer ``offer`` of ``seat`` left the board. ``reason``: ``"accepted"`` (``by``
    took it; the cards moved, see ``Hand``), ``"cancelled"``, ``"expired"`` or
    ``"resigned"`` (its poster left the game)."""
    k: Literal["offer_closed"] = "offer_closed"
    offer: int
    seat: int
    reason: Literal["accepted", "cancelled", "expired", "resigned"]
    by: int | None = None
    give: ResMap = Field(default_factory=dict)
    get: ResMap = Field(default_factory=dict)
    to: list[int] | None = None

    def public(self, viewer: int | None, vis: VisibilitySettings) -> dict[str, Any] | None:
        return self.to_dict() if _offer_seen(self.seat, self.to, viewer, vis) else None


class Buildable(Event):
    """Legal build spots of ``seat`` (sent only to that seat, when they change)."""
    k: Literal["buildable"] = "buildable"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    roads: list[int]
    settlements: list[int]
    cities: list[int]
    megacities: list[int] = Field(default_factory=list)
    routes: list[int] = Field(default_factory=list)
    """Sea routes (only with ``navigation.enabled``)."""
    free_routes: int = 0
    boats: list[int] = Field(default_factory=list)
    """Fishing boat corners (only with ``navigation.enabled``)."""
    """Sea routes ``seat`` may still start at no cost (``navigation.segments_per_purchase``)."""


class GamePaused(Event):
    """The game's creator (``seat``) paused the game: game time stands still. ``limit_ms``: the
    pause ends by itself after this much real time (None: only when they resume it)."""
    k: Literal["game_paused"] = "game_paused"
    seat: int
    limit_ms: int | None = None


class GameResumed(Event):
    """The game goes on. ``reason``: ``"host"`` (the creator resumed it), ``"time"`` (the
    pause reached its limit) or ``"left"`` (the creator left the game)."""
    k: Literal["game_resumed"] = "game_resumed"
    seat: int
    reason: Literal["host", "time", "left"] = "host"


class Resigned(Event):
    """``seat`` gave up. Their pieces stay on the board but no longer produce; ``returned``
    is what went back to the bank (their hand and unfinished builds)."""
    k: Literal["resigned"] = "resigned"
    seat: int
    returned: ResMap


class GameOver(Event):
    """``reason``: ``"target"`` (someone reached the victory target), ``"resign"``
    (too few players left after a resignation) or ``"time"`` (the game time limit,
    ``victory.time_limit_ms``, ran out: the leader wins) or ``"mission"`` (a story mission
    with every objective done). ``winner`` is None when a story mission is lost to the clock."""
    k: Literal["game_over"] = "game_over"
    winner: int | None
    points: dict[int, int]
    reason: Literal["target", "resign", "time", "mission"] = "target"


class MissionProgress(Event):
    """Story mode: the mission's objectives after a change, as in ``state.mission``."""
    k: Literal["mission_progress"] = "mission_progress"
    mission: dict[str, Any]


class SettlersGathered(Event):
    """Settlers at rest gathered from the hexes around them on ``roll`` (Settlers
    variation). ``gains``: seat -> resources; like :class:`Produced`, others' gains are
    left out with ``visibility.production_log = own``."""
    k: Literal["settlers_gathered"] = "settlers_gathered"
    roll: int
    gains: dict[int, ResMap]
    settlers: list[int] = Field(default_factory=list)          # ids of the settlers that gathered

    def public(self, viewer: int | None, vis: VisibilitySettings) -> dict[str, Any] | None:
        d = self.to_dict()
        if vis.production_log is ProductionLog.OWN:
            d["gains"] = {k: v for k, v in d["gains"].items() if viewer is not None and k == str(viewer)}
        return d


class Revealed(Event):
    """``seat`` saw new land (Growing sight). ``board`` holds the newly seen hexes
    and the vertices, edges, fishing grounds and harbors on them, shaped like the
    ``board`` message (vertices and edges already known come again with their seen
    hexes). ``pieces`` holds what stands there now (``buildings``, ``roads``,
    ``settlers``, ``constructions``, ``robber``), shaped like the ``state`` message;
    a client replaces what it had at those places."""
    k: Literal["revealed"] = "revealed"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    board: dict[str, Any]
    pieces: dict[str, Any]


class Sight(Event):
    """``seat``'s land in sight now changed (any fog). ``in_sight``: hex ids, ascending.
    Under Live fog, outside them a client keeps buildings and roads as last seen and
    drops other players' settlers, constructions and the robber; under the other fogs
    it only marks which seen land is in sight now."""
    k: Literal["sight"] = "sight"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    in_sight: list[int]


class NumbersRevealed(Event):
    """Number tokens ``seat`` now sees because it discovered their hexes: one of its
    buildings stands next to them or one of its settlers on a corner
    (``visibility.hidden_numbers``). ``tokens``: hex id -> token, only of hexes the
    seat has seen. Only that seat gets it."""
    k: Literal["numbers_revealed"] = "numbers_revealed"
    audience: ClassVar[Literal["public", "private"]] = "private"
    seat: int
    tokens: dict[int, int]


class AgeAdvanceStarted(Event):
    """A player started researching ``age`` (public: everyone sees who is advancing)."""
    k: Literal["age_advance_started"] = "age_advance_started"
    seat: int
    age: int
    t0: int
    t1: int
    paid: ResMap


class AgeAdvanceCancelled(Event):
    """``reason``: ``"cancelled"`` or ``"resigned"``."""
    k: Literal["age_advance_cancelled"] = "age_advance_cancelled"
    seat: int
    age: int
    reason: str
    refund: ResMap


class AgeReached(Event):
    k: Literal["age_reached"] = "age_reached"
    seat: int
    age: int


class LargestPopulation(Event):
    """Settler counts or the Largest Population holder changed (settlers that stay;
    ``population``: settlers per seat; ``seat`` None: nobody)."""
    k: Literal["largest_population"] = "largest_population"
    seat: int | None
    previous: int | None
    population: dict[int, int]


class IslandDominion(Event):
    """The holder of an island's dominion changed (islands design, WP41): ``island`` is the
    index in :func:`engine.board.topology.land_islands` (0 is the starting island, never
    held); ``seat`` None: nobody holds it."""
    k: Literal["island_dominion"] = "island_dominion"
    island: int
    seat: int | None
    previous: int | None


class PartyCards(Event):
    """Party mode: a roll put ``cards`` of ``resource`` on ``hex`` for whoever takes them first
    (``token`` names the pile). ``stake``: seat -> cards of the pile that seat's buildings put
    there (shared loot; that seat may take its stake plus the free cards in one click).
    The cards go back to the bank at ``expires_at``."""
    k: Literal["party_cards"] = "party_cards"
    token: int
    hex: int
    resource: Resource
    cards: int
    stake: dict[int, int] = Field(default_factory=dict)
    expires_at: int


class PartyTaken(Event):
    """Party mode: ``seat`` took ``cards`` of the pile ``token`` (``left`` remain on the hex)."""
    k: Literal["party_taken"] = "party_taken"
    token: int
    seat: int
    resource: Resource
    cards: int
    left: int


class PartyGone(Event):
    """Party mode: nobody took the last ``cards`` of pile ``token`` in time; they went back to
    the bank (0 when the pile was emptied)."""
    k: Literal["party_gone"] = "party_gone"
    token: int
    cards: int


_EVENT_CLASSES: tuple[type[Event], ...] = (
    ClockStarted, DiceRolled, Produced, RobberStole, RobberMoved, RobberChoice, RobberPlaced, Hand, SettlerLanded, SettlerPath,
    SettlerStepEvent, SettlerArrived, SettlerBoarded, SettlerAshore, SettlerSheltered, SettlerLeft, BoatLaunched, BoatPath,
    BoatStep, BoatArrived, ConstructionStarted, ConstructionCancelled, Built, PieceRemoved, Guard,
    SoldierTraining, SoldierReady, SoldierOrders, AttackStarted, AttackWarning, WallBuilt, Combat, UnitFell, Plundered,
    SetupComplete, StartingResources, StartingMaterials, Traded, Points, LongestRoad, LongestSeaRoute, DevCardBought, DevCardPlayed, LargestArmy, OfferPosted, OfferClosed, Buildable, Resigned, GameOver,
    Revealed, NumbersRevealed, SettlersGathered, Sight, AgeAdvanceStarted, AgeAdvanceCancelled, AgeReached,
    LargestPopulation, IslandDominion, GamePaused, GameResumed, PartyCards, PartyTaken, PartyGone, MissionProgress,
)
EVENT_TYPES: dict[str, type[Event]] = {c.model_fields["k"].default: c for c in _EVENT_CLASSES}

AnyEvent = Annotated[
    ClockStarted | DiceRolled | Produced | RobberStole | RobberMoved | RobberChoice | RobberPlaced | Hand | SettlerLanded
    | SettlerPath
    | SettlerStepEvent | SettlerArrived | SettlerBoarded | SettlerAshore | SettlerSheltered | SettlerLeft | BoatLaunched
    | BoatPath | BoatStep | BoatArrived | ConstructionStarted | ConstructionCancelled | Built | PieceRemoved | Guard
    | SoldierTraining | SoldierReady | SoldierOrders | AttackStarted | AttackWarning | WallBuilt | Combat | UnitFell | Plundered
    | SetupComplete | StartingResources | StartingMaterials | Traded | Points | LongestRoad | LongestSeaRoute | DevCardBought | DevCardPlayed | LargestArmy
    | OfferPosted | OfferClosed | Buildable | Resigned | GameOver | Revealed | NumbersRevealed
    | SettlersGathered | Sight | AgeAdvanceStarted | AgeAdvanceCancelled | AgeReached | LargestPopulation
    | IslandDominion | GamePaused | GameResumed | PartyCards | PartyTaken | PartyGone | MissionProgress,
    Field(discriminator="k"),
]
_ADAPTER: TypeAdapter[Any] = TypeAdapter(AnyEvent)


def parse_event(raw: dict[str, Any]) -> Event:
    """Validate a full (unredacted) event dict back into its model."""
    return _ADAPTER.validate_python(raw)


def event_json_schema() -> dict[str, Any]:
    """JSON Schema of the full event union (serialization mode)."""
    return _ADAPTER.json_schema(mode="serialization")
