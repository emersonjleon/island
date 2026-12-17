from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext_lazy as _

from engine.settings import BuildKind, PlayersSettings, Resource, load_preset

# Resource names for the rules page (the game screen has its own catalogue).
RESOURCE_NAMES = {
    Resource.LUMBER: _("lumber"),
    Resource.BRICK: _("brick"),
    Resource.WOOL: _("wool"),
    Resource.GRAIN: _("grain"),
    Resource.ORE: _("ore"),
    Resource.FISH: _("fish"),
}
MS_PER_SECOND = 1000


def home(request: HttpRequest) -> HttpResponse:
    return render(request, "home.html")


def _cost(cost: dict) -> str:
    return ", ".join(f"{n} {RESOURCE_NAMES[r]}" for r, n in cost.items() if n)


def how_to_play(request: HttpRequest) -> HttpResponse:
    """The rules for new players. Every number comes from the Classic preset's settings."""
    s = load_preset("classic")
    costs, points, build = s.economy.costs, s.victory.building_points, s.build.time_ms
    buildings = [
        {"name": _("Road"), "cost": _cost(costs.road), "points": 0, "seconds": build.road // MS_PER_SECOND},
        {"name": _("Settlement"), "cost": _cost(costs.settlement), "points": points.settlement,
         "seconds": build.settlement // MS_PER_SECOND},
        {"name": _("City"), "cost": _cost(costs.city), "points": points.city, "seconds": build.city // MS_PER_SECOND},
    ]
    if s.pieces.megacities:      # Classic has no megacities (Emerson, 2026-11-28); a game type may add them
        buildings.append({"name": _("Megacity"), "cost": _cost(costs.megacity), "points": points.megacity,
                          "seconds": build.megacity // MS_PER_SECOND})
    context = {
        "s": s,
        "buildings": buildings,
        "dev_card_cost": _cost(costs.dev_card),
        "roll_seconds": s.clock.roll_interval_ms // MS_PER_SECOND,
        "max_players": PlayersSettings.model_fields["max"].metadata[-1].le,
    }
    return render(request, "how_to_play.html", context)


def how_to_play_variations(request: HttpRequest) -> HttpResponse:
    """The second rules page: what each variation adds to the classic game."""
    return render(request, "how_to_play_variations.html", _variant_rules())


def _variant_rules() -> dict:
    """Numbers for the variations page (ages, settlers, hidden island, friendly
    robber), each from the game type that introduces it."""
    ages = load_preset("ages")
    a = ages.ages
    steps = []
    for name, step in ((_("Age of the Sea (II)"), a.age2), (_("Golden Age (III)"), a.age3)):
        steps.append({"name": name, "cost": _cost(step.cost), "seconds": step.time_ms // MS_PER_SECOND,
                      "cities": step.requires.cities, "points": step.bonus.points,
                      "fish": step.bonus.fish_per_fishing_building, "card_limit": step.bonus.card_limit,
                      "build_pct": step.bonus.build_time_pct})
    settlers = load_preset("settlers")
    ss = settlers.settlers
    both = load_preset("ages_settlers")
    explorer = load_preset("explorer")
    war = load_preset("settlers", {"conflict": {"mode": "war"}})
    return {
        "ages": ages,
        "age_steps": steps,
        "megacity_age": a.unlock.get(BuildKind.MEGACITY, 1),
        "dev_tier2_cost": _cost(ages.economy.costs.dev_card_tier2),
        "dev_tier3_cost": _cost(ages.economy.costs.dev_card_tier3),
        "settlers": settlers,
        "settler_cost": _cost(settlers.economy.costs.settler),
        "gather_rolls": ", ".join(" / ".join(str(n) for n in rolls) for rolls in ss.gather_rolls),
        "population": settlers.settlers.largest_population,
        "both": both,
        "explorer": explorer,
        "friendly": load_preset("friendly"),
        "soldier_cost": _cost(war.economy.costs.soldier),
        "war": {"train_seconds": war.conflict.train_ms // MS_PER_SECOND, "soldier_life": war.conflict.soldier_life,
                "soldier_attack": war.conflict.soldier_attack, "settlement_life": war.conflict.settlement_life,
                "city_life": war.conflict.city_life, "megacity_life": war.conflict.megacity_life,
                "wall_life": war.conflict.wall_life, "wall_armour": war.conflict.wall_armour,
                "truce_seconds": war.conflict.truce_ms // MS_PER_SECOND,
                "protected": war.conflict.protected_buildings, "arrows": war.conflict.arrow_damage},
        "wall_cost": _cost(war.economy.costs.wall),
    }
