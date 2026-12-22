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
- **WP49 Siege and War** (done): `conflict.mode = war` is open. `soldier_target` kind
  `siege` (War only) strikes a building's life (`conflict.settlement_life` 100,
  `city_life` 200, `megacity_life` 300, key `bld:<vertex>`); at 0 it loses a level through
  `removal.downgrade_building` (reason `siege`), comes back at full life and gets a truce
  (`conflict.truce_ms`, `conflict.truce`). A siege never destroys one of the owner's last
  `conflict.protected_buildings` (2) buildings (`conflict.protected`; a city may still
  fall to a settlement). `build_wall` {vertex} (War, Golden Age, `economy.costs.wall`
  2 brick 1 ore, built at once): `wall_life` 150 more life and `wall_armour` 2 less per
  blow; the Wall falls with the level (`wall_built` built false). Megacities shoot
  `arrow_damage` (4) a tick at the nearest enemy soldier within `arrow_reach` (1), in Raid
  too; soldiers sheltered in a building strike out together (`shelter_defence`). Every
  order to attack sends `attack_warning` {by, seat, kind, target, arrive_ms}, seen by the
  defender even under fog; the client shows a countdown on the piece. Repair per roll also
  heals buildings. Preset `combat`: settlers, ages, War, Golden Age after 25 s and 1 city
  (any map in Custom). Client: siege and Wall in the right-click menu, building life bars,
  a ring of stones for the Wall, the countdown pill.
- **WP50 Bots at war and balance** (done): `engine/sim/war.py` (`WarMixin`, in every
  `GreedyBot`). Every level defends: idle soldiers walk to enemy soldiers within 2 edges of
  its pieces, settlers next to an enemy soldier shelter in an own city and come out once
  none is within 3, and in War a threatened building gets a Wall when the bot can pay.
  Once it may attack it keeps `war_army` soldiers (never fewer than 2 settlers), training
  them in a city when it has nothing else to build, and attacks with `war_attack_min` idle
  soldiers at `war_attack_pct` per look: the strongest player it may attack, siege of the
  nearest building that may fall (settlements first) in War, else plunder (3+ cards) or the
  nearest road. Levels (`engine/ai/levels.py`): easy 1 soldier and 2 %, medium 3 and 30 %,
  hard and extra hard 4 and 100 %. Knights no longer aim at guarded hexes.

  Balance batches (seeds 1–30, preset `combat`, bots hard, hard, medium; "leader" = the
  only leader at 12 game minutes, games capped at 4 hours, all finished):

  | Setting | Peace: minutes, leader wins | War: minutes, leader wins |
  |---|---|---|
  | `combat` as it is | 25.3, 20/30 | 25.4, 20/30 (war in 4 games, no attack) |
  | attacks from age I, 3 starting settlers | 26.4, 18/30 | 26.2, 19/30 (62 attacks) |
  | same, 4 bots easy, medium, hard, hard (20 games) | 25.9, 12/18 | 29.0 (+12 %), 10/19; Raid 28.5, 10/19 |

  So war keeps games under +20 % and does not help the leader. But with the bots, the
  Golden Age comes near the end of a 16 to 18 point game (fish is short), so in `combat`
  as it is there is hardly any war.

  Emerson (Dec 19): the war keeps starting in the Golden Age and Combat is won at 20
  points; the other options are presets of their own, all also starting points in Custom:
  `combat_sea` (attacks from the Age of the Sea), `combat_quick` (age II 1 fish and no
  city, age III 2 fish) and `combat_raid` (Raid, no sieges). Batches (seeds 1–20, hard,
  hard, medium; peace 29.0 minutes, leader wins 15/20): `combat` 28.9, 15/20, no attack;
  `combat_raid` the same; `combat_sea` 30.2 (+4 %), 14/20, 23 attacks; `combat_quick` 22.2,
  19/20, 33 attacks (the cheap ages shorten the game and help the leader).

- **War by touch** (done): every war order works with taps alone. The War button (hand bar,
  `frontend/src/ui/War.tsx`) opens a panel: train (the free settler nearest a city walks there
  and trains), attack (pick mode `attack`: what may be attacked in red, `state/conflict.ts`
  `warTargets`), Wall (pick mode `wall`) and the rules with this game's numbers (also in the
  help). Tapping a chosen unit again opens the menu of the corner it stands on; a unit on a
  building no longer hides it. An attack on you shows an alert with See it and Defend; the
  guide gives a war tip every other time. War orders in the menu say what they cost or why
  they are not possible now.

Later: war boats and combat at sea; siege weapons.
