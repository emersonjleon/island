# Story mode

A single-player campaign, "The Clock of the Island": 4 chapters of 7 missions, played in order
(winning one opens the next), always with the Settlers rules. Asked for by Emerson, Dec 22, 2026.
Chapter 1 ("Castaways", the tutorial) is built; chapters 2 to 4 show as "coming soon".

## How it fits together

| Part | Where |
| --- | --- |
| Missions (map, rules, objectives, star times) | `engine/story/missions/c<chapter>m<number>.json`, read by `engine/story/__init__.py` (the file format is described there) |
| Objectives, progress, winning and losing | `engine/rules/mission.py` (state in `state.ext["mission"]`, event `mission_progress`, view `state.mission`) |
| Proof that every mission can be won in time | `engine/tests/test_story.py` with the bot in `engine/tests/story_pilot.py` |
| Order, starting a mission, saved progress | Django app `story` (`StoryProgress`; `lobby.Game.mission` marks a mission's game) |
| Words (scenes, objectives, hints, endings) | `story/texts/{en,es,zh}.json`, same keys in all (tested); sent to the game page in `config.story` |
| Game page: scene, objectives, map marks, ending | `frontend/src/ui/Story.tsx`, `frontend/src/state/mission.ts`, `PixiRenderer.drawTargets` |

A mission is an ordinary game with one person (and bots as rivals): the game host, snapshots,
replay and pause work as always. It starts paused, so the opening scene can be read calmly.

## Adding a mission

1. Write `engine/story/missions/cXmY.json`. A new kind of objective goes in `KINDS` in `engine/rules/mission.py`.
2. Add its words to the three files in `story/texts/`, with one `steps` entry per objective id.
3. Run `engine.tests.test_story`. The pilot bot must win it with at least two stars; teach it the
   new objective if it needs to act differently. Set `star_ms` from its times, with room for people.
4. If the mission comes after the last one of a finished chapter, players who had finished the story
   find it open: progress is kept by mission id, so never rename or reorder released missions.
