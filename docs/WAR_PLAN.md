# War plan (Golden Age): packages WP47–WP50

Design: the Claude Doc "Islas, navegación y Edad del Mar — diseño", section "Edad Dorada:
la guerra", with Emerson's answers of Dec 3–4, 2026. This file is the short version the
code follows. Every number is a `GameSettings` field with the default given here.

## Rules decided with Emerson

- **Variations** (`conflict.mode`): Peace (default, as today), Raid (cut roads and sea
  routes, plunder a building, no building is destroyed) and War (Raid plus sieges that
  destroy settlements and lower cities and megacities one level). War only starts once a
  player reaches the Golden Age; attacking needs the Golden Age, and nobody below the Age
  of the Sea can be attacked (`conflict.min_target_age`, 2).
- **One soldier**, made from a settler in an own city or megacity: 1 ore, 1 wool, 1 fish,
  10 s; it can become a settler again in a city, free, 10 s. A soldier does not build or
  gather, but counts for the Largest Population and, with the knights played, for the
  Largest Army. At most `conflict.army_max` (8) per player, within the settler cap. No
  archers or riders; megacities shoot arrows at enemy soldiers within 1 vertex (4 damage a
  tick). Siege weapons and war boats come later.
- **Combat like Age of Empires**, without dice: every `conflict.tick_ms` (1000) each soldier
  hits the nearest enemy in reach for its attack (5) minus armour; settlers have 20 life,
  soldiers 50; settlements 100, cities 200, megacities 300; the Wall (Golden Age) adds 150
  life and 2 armour. A building not under attack repairs `conflict.repair_per_roll` (20) a
  roll. Every attack is announced to the defender with a countdown on the map.
- **Actions**: cut a road or sea route (50 life; it goes back to its owner, the Royal Road
  is measured again); plunder (soldiers stay 10 s beside an enemy building: 1 random card
  per soldier, at most 3); siege (War only: at 0 life a settlement is destroyed, a city
  becomes a settlement, a megacity a city, each level back at full life).
- **Protections**: attack only players with at least your points (`conflict.attack_up_only`,
  optional, off); a player's last 2 settlements or cities cannot be destroyed
  (`conflict.protected_buildings`, 2); a building that just lost a level has a truce of
  `conflict.truce_ms` (60 s); points from ages, Discoverer and played cards are never lost.
- **Guard** (from the Golden Age with ages, `ages.settler_guard_age`): a settler or soldier
  standing still on a corner guards its hexes, so on a 7 or a knight the raider cannot go
  there. Walking stops the guard until it stops again, with no limit. A settler does not
  chase away a raider already there; a soldier that stops on a corner of the raider's hex
  sends it to a random unguarded neighbour (it stays when there is none). The hexes the
  raider may go to light up; the guarded ones show a shield.
- **Shelter**: a settler or soldier may go inside an own building: 2 in a city, 3 in a
  megacity, none in a settlement unless the host gives room (`settlers.shelter.*`). Inside
  it does not work or guard and cannot be attacked; a sheltered soldier adds its attack to
  the building's defence.
- **Rivals' buildings**: a settler or soldier may walk over another player's settlement or
  city, but not stop there.

## Packages

- **WP47 Ground work** (done): `engine/rules/removal.py` (take roads and sea routes off,
  lower or destroy buildings: pieces back to the supply, points, Royal Road and Longest Sea
  Route measured again through `SIG_REMOVED`, constructions that are no longer legal
  cancelled, sheltered settlers that no longer fit come out; event `piece_removed`), the
  guard only while standing still (event `guard`, state `guard.hexes`, shields in the
  client), no stopping on rivals' buildings (`movement.foreign_building`,
  `boat.foreign_building`) and shelter (`shelter_settler`, `settlers.shelter.*`, event
  `settler_sheltered`, key H or the right-click menu). No war yet: it also serves the
  Settlers variation.
- **WP48 Soldiers and Raid** (done): `engine/rules/conflict.py`, settings `conflict.*`
  and `economy.costs.soldier`; `train_soldier` (in an own city or megacity, timer
  `soldier_train`), `soldier_target` (road, sea route, plunder, none), combat on the
  `conflict_tick` timer (events `combat`, `attack_started`, `unit_fell`, `plundered`),
  repair per roll, soldiers count for the Largest Army, a soldier chases the raider.
  Client: soldier token, life and training bars, key K and right-click orders. Cut roads
  that leave others stranded keep those (the network invariant is skipped with war).
  `conflict.mode = war` stays locked until WP49.
- **WP49 Siege and War**: the Wall, sieges, truces, warnings to the defender, megacity
  arrows, the soldier's defence from inside, a Combat preset (all map shapes) with an
  earlier Golden Age.
- **WP50 Bots at war and balance**: bots defend (every level) and attack (medium and hard;
  easy almost never). Simulation batches: war must not make games more than 20 % longer,
  and the leader must not win more often than in peace.

Later: war boats and combat at sea; siege weapons.
