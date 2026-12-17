"""Player intentions (client -> server), as Pydantic v2 models.

The wire envelope is ``{"t": "intent", "cid": "...", "a": "<action>", ...fields}``;
:func:`parse_command` drops ``t`` and ``cid`` and validates the rest. Models are
frozen and forbid unknown fields. Ids are strict non-negative ints (no strings,
no bools). Gameplay legality is checked only by the rule handlers.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from engine.errors import RuleError
from engine.settings.enums import BuildKind, DevCardKind, Resource

__all__ = [
    "MoveSettler", "MoveBoat", "BoardBoat", "LeaveBoat", "Build", "CancelBuild", "BankTrade", "BuyDevCard", "PlayDevCard", "PostOffer", "CancelOffer", "AcceptOffer", "BuySettler", "AdvanceAge", "CancelAge", "MoveRobber", "Pause", "Resume", "Resign", "ClaimCards", "ShelterSettler", "TrainSoldier", "SoldierTarget", "BuildWall", "Command", "COMMAND_TYPES",
    "parse_command", "command_json_schema", "ENVELOPE_KEYS",
]

Id = Annotated[int, Field(strict=True, ge=0)]
Amount = Annotated[int, Field(strict=True, ge=1, le=1000)]
ENVELOPE_KEYS = ("t", "cid")


class _Cmd(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MoveSettler(_Cmd):
    """Walk ``settler`` to ``to_vertex``. ``replace`` re-paths (after the current
    edge); ``append`` queues the path after the already-queued one."""
    a: Literal["move_settler"] = "move_settler"
    settler: Id
    to_vertex: Id
    mode: Literal["replace", "append"] = "replace"


class MoveBoat(_Cmd):
    """Sail ``boat`` over open sea to the sea corner ``to_vertex`` (after the current edge)."""
    a: Literal["move_boat"] = "move_boat"
    boat: Id
    to_vertex: Id


class BoardBoat(_Cmd):
    """``settler``, at rest on a corner next to ``boat`` (stopped), goes aboard."""
    a: Literal["board_boat"] = "board_boat"
    settler: Id
    boat: Id


class LeaveBoat(_Cmd):
    """``settler``, aboard a stopped boat, goes ashore at ``vertex``, a land corner next to it."""
    a: Literal["leave_boat"] = "leave_boat"
    settler: Id
    vertex: Id


class Build(_Cmd):
    """Start building. Settlement/city/fishing boat need ``vertex``; road and sea route need ``edge``.
    ``settler`` names the builder when one is required (setup / Settlers variation)."""
    a: Literal["build"] = "build"
    kind: BuildKind
    vertex: Id | None = None
    edge: Id | None = None
    settler: Id | None = None

    @model_validator(mode="after")
    def _target(self) -> Self:
        if self.kind in (BuildKind.ROAD, BuildKind.ROUTE):
            if self.edge is None or self.vertex is not None:
                raise ValueError(f"{self.kind.value} needs edge and no vertex")
        elif self.vertex is None or self.edge is not None:
            raise ValueError(f"{self.kind.value} needs vertex and no edge")
        return self

    @property
    def target(self) -> int:
        """The vertex (settlement/city) or edge (road, sea route) id."""
        return self.edge if self.kind in (BuildKind.ROAD, BuildKind.ROUTE) else self.vertex  # type: ignore[return-value]


class CancelBuild(_Cmd):
    a: Literal["cancel_build"] = "cancel_build"
    construction: Id


class BankTrade(_Cmd):
    """Trade with the bank (or a harbor the player owns; the rule picks the best ratio).

    Stage 1: exactly one ``give`` resource and one different ``get`` resource,
    positive amounts. Whether ``give`` amount == ratio * ``get`` amount is a rule check
    (``trade.*`` codes), not a schema check.
    """
    a: Literal["bank_trade"] = "bank_trade"
    give: dict[Resource, Amount]
    get: dict[Resource, Amount]

    @model_validator(mode="after")
    def _one_each(self) -> Self:
        if len(self.give) != 1 or len(self.get) != 1:
            raise ValueError("give and get must each name exactly one resource")
        if set(self.give) == set(self.get):
            raise ValueError("give and get must differ")
        return self


class BuyDevCard(_Cmd):
    """Buy the top card of a development deck (stage 2). ``tier`` 2 or 3: an advanced
    development (ages with ``ages.dev_tiers``, from that age on)."""
    a: Literal["buy_dev_card"] = "buy_dev_card"
    tier: int = Field(default=1, ge=1, le=3)


class PlayDevCard(_Cmd):
    """Play a development card (stage 2). Fields by card:

    * ``knight`` / ``veteran_knight`` / ``elite_knight``: ``hex`` (where the robber
      goes) and, when several players could be robbed there, ``victim``;
    * ``year_of_plenty`` / ``bountiful_harvest``: ``resources`` (one entry per card
      taken, repeats allowed);
    * ``architect``: ``resources``, the cards taken off the next city or megacity;
    * ``monopoly``: ``resource``;
    * any other card: nothing else.

    Whether the right fields are given for the card is a rule check (``dev.*`` codes).
    """
    a: Literal["play_dev_card"] = "play_dev_card"
    card: DevCardKind
    hex: Id | None = None
    victim: Id | None = None
    resources: list[Resource] | None = Field(default=None, max_length=20)
    resource: Resource | None = None


class PostOffer(_Cmd):
    """Put an offer on the trade board (stage 2): the poster gives ``give`` and gets
    ``get`` from whoever accepts. Both name at least one resource, never the same one.
    ``to`` (stage 3, ``trading.private_offers``): only these seats may accept it."""
    a: Literal["post_offer"] = "post_offer"
    give: dict[Resource, Amount]
    get: dict[Resource, Amount]
    to: list[Id] | None = Field(default=None, min_length=1, max_length=20)

    @model_validator(mode="after")
    def _sides(self) -> Self:
        if not self.give or not self.get:
            raise ValueError("give and get must each name at least one resource")
        if set(self.give) & set(self.get):
            raise ValueError("give and get must not share a resource")
        return self


class CancelOffer(_Cmd):
    """Take one's own offer off the trade board."""
    a: Literal["cancel_offer"] = "cancel_offer"
    offer: Id


class AcceptOffer(_Cmd):
    """Accept another player's offer: the trade happens at once."""
    a: Literal["accept_offer"] = "accept_offer"
    offer: Id


class BuySettler(_Cmd):
    """Buy a settler (Settlers variation, stage 3). It appears at ``vertex``, one of the
    player's buildings, or at their first building when left out."""
    a: Literal["buy_settler"] = "buy_settler"
    vertex: Id | None = None


class AdvanceAge(_Cmd):
    """Start researching the next age (ages, WP26): pay its cost and wait its time."""
    a: Literal["advance_age"] = "advance_age"


class CancelAge(_Cmd):
    """Stop the age research in progress (refunded like a construction)."""
    a: Literal["cancel_age"] = "cancel_age"


class MoveRobber(_Cmd):
    """Place the robber on ``hex`` after a 7, when this player was chosen to move it
    (``robber.move_on_seven = player``); ``victim`` when several players could be robbed there."""
    a: Literal["move_robber"] = "move_robber"
    hex: Id
    victim: Id | None = None


class Pause(_Cmd):
    """The game's creator stops the game clock (stage 3, ``clock.host_pause``)."""
    a: Literal["pause"] = "pause"


class Resume(_Cmd):
    """The game's creator starts the clock again. ``auto``: the game host ends a pause that
    reached ``clock.max_pause_ms``."""
    a: Literal["resume"] = "resume"
    auto: bool = False


class Resign(_Cmd):
    """Give up: the player leaves the game for good (see :mod:`engine.rules.resign`)."""
    a: Literal["resign"] = "resign"


class ShelterSettler(_Cmd):
    """``settler`` goes into its own building where it stands (``inside``) or comes out of it
    (war design, WP47: a sheltered settler does not work or guard)."""
    a: Literal["shelter_settler"] = "shelter_settler"
    settler: Id
    inside: bool = True


class TrainSoldier(_Cmd):
    """War: ``settler``, standing in an own city or megacity, becomes a soldier (``soldier``
    true, paid with ``economy.costs.soldier``) or a soldier becomes a settler again (false, free)."""
    a: Literal["train_soldier"] = "train_soldier"
    settler: Id
    soldier: bool = True


class SoldierTarget(_Cmd):
    """War: the ``soldiers`` walk to ``target`` and strike it: a ``road`` or sea ``route``
    (an edge), a building to ``plunder`` or, in War, to ``siege`` (a vertex). ``none`` (no
    target) calls them off."""
    a: Literal["soldier_target"] = "soldier_target"
    soldiers: list[Id] = Field(min_length=1, max_length=20)
    kind: Literal["road", "route", "plunder", "siege", "none"]
    target: Id | None = None

    @model_validator(mode="after")
    def _target(self) -> Self:
        if (self.kind == "none") != (self.target is None):
            raise ValueError("target is needed unless kind is none")
        return self


class BuildWall(_Cmd):
    """War: put a Wall around the own building on ``vertex`` (more life and armour)."""
    a: Literal["build_wall"] = "build_wall"
    vertex: Id


class ClaimCards(_Cmd):
    """Party mode: take the cards of pile ``token`` (a click on them). With settlers staying
    on the island, the player's fastest free settler walks there and takes them on arrival."""
    a: Literal["claim_cards"] = "claim_cards"
    token: Id


Command = Annotated[MoveSettler | MoveBoat | BoardBoat | LeaveBoat | Build | CancelBuild | BankTrade | BuyDevCard | PlayDevCard | PostOffer | CancelOffer
                    | AcceptOffer | BuySettler | AdvanceAge | CancelAge | MoveRobber | Pause | Resume | Resign | ClaimCards
                    | ShelterSettler | TrainSoldier | SoldierTarget | BuildWall,
                    Field(discriminator="a")]
COMMAND_TYPES: dict[str, type[_Cmd]] = {
    "move_settler": MoveSettler, "move_boat": MoveBoat, "board_boat": BoardBoat, "leave_boat": LeaveBoat,
    "build": Build, "cancel_build": CancelBuild, "bank_trade": BankTrade,
    "buy_dev_card": BuyDevCard, "play_dev_card": PlayDevCard, "post_offer": PostOffer, "cancel_offer": CancelOffer,
    "accept_offer": AcceptOffer, "buy_settler": BuySettler, "advance_age": AdvanceAge, "cancel_age": CancelAge,
    "move_robber": MoveRobber, "pause": Pause, "resume": Resume, "resign": Resign,
    "claim_cards": ClaimCards, "shelter_settler": ShelterSettler,
    "train_soldier": TrainSoldier, "soldier_target": SoldierTarget, "build_wall": BuildWall,
}
_ADAPTER: TypeAdapter[Any] = TypeAdapter(Command)


def parse_command(raw: Any) -> (MoveSettler | MoveBoat | BoardBoat | LeaveBoat | Build | CancelBuild | BankTrade | BuyDevCard | PlayDevCard
                                | PostOffer | CancelOffer | AcceptOffer | BuySettler | MoveRobber | Pause | Resume
                                | Resign | ClaimCards | ShelterSettler | TrainSoldier | SoldierTarget | BuildWall):
    """Validate a raw intent dict. Raises ``RuleError("command.invalid", {...})``.

    params: ``{"action": <a or None>, "errors": [{"loc": "dotted.path", "type": "..."}]}``.
    """
    if isinstance(raw, _Cmd):
        return raw  # type: ignore[return-value]
    if not isinstance(raw, dict):
        raise RuleError("command.invalid", {"action": None, "errors": [{"loc": "", "type": "dict_type"}]})
    body = {k: v for k, v in raw.items() if k not in ENVELOPE_KEYS}
    action = body.get("a") if isinstance(body.get("a"), str) else None
    try:
        return _ADAPTER.validate_python(body)
    except ValidationError as exc:
        errors = []
        for e in exc.errors():
            loc = list(e["loc"])
            if loc and loc[0] == action:      # drop the union tag prefix
                loc = loc[1:]
            errors.append({"loc": ".".join(str(p) for p in loc), "type": e["type"]})
        raise RuleError("command.invalid", {"action": action, "errors": errors}) from None


def command_json_schema() -> dict[str, Any]:
    """JSON Schema of the ``Command`` union (for ``protocol/schema`` / TS generation)."""
    return _ADAPTER.json_schema()
