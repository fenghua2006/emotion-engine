# Emotion Engine

[中文](README.md) | English

[![CI](https://github.com/fenghua2006/emotion-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/fenghua2006/emotion-engine/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/emotion-dynamics.svg)](https://pypi.org/project/emotion-dynamics/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)

A dependency-free Python engine for **multi-channel emotion dynamics** in AI companions, NPCs and role-play.

## Why not PAD?

PAD (Pleasure–Arousal–Dominance, 1974) squeezes emotion into one point in a 3-D space. Real emotion does not work like that:

> You can feel angry and sad at the same time. They do not cancel each other out — they modulate each other.

Emotion Engine gives every emotion its own channel. `joy=0.6` and `sadness=0.5` coexist as a "bittersweet smile" instead of collapsing into a single coordinate.

## Features

- **10 independent channels, no hard ceiling** — joy, sadness, anger, fear, disgust, surprise (fast); trust, love (slow); longing (absence-driven); guilt (self-blame). Elastic decay: the further from baseline, the faster it returns; `log10` perception compression instead of a clamp.
- **Six-dimension appraisal** — every event is scored on goal relevance / goal conduciveness / expectedness / agency / coping potential / social evaluation; channels are gated and mixed rather than triggered one at a time.
- **Dual clock** — `tick()` advances frame by frame; `wake()` settles offline time in one pass (anger mostly fades overnight, sadness persists, love barely decays).
- **Tolerance window** — a control layer (`tolerance.py`) that reads state after every tick and decides whether the next tick is `regulated`, `hyper` (more sensitive, harder to calm) or `hypo` (shutdown); capacity is split into anger / fear / intimacy / criticism domains.
- **Relationship memory (L4)** — per-`(character_id, user_id)` SQLite store with FTS5 + CJK bigrams, compressed cards, facts, relationship summaries, open loops and episode cards; hygiene rules keep hearsay, questions and reassurances out of facts; audit / soft-delete API.
- **Meta-emotion (L3.5)** — a second-order layer: shame about anger, guilt about joy, pride in calm. Computed from the final state and `StepTrace`, bounded, default trace-only; an optional L5 switch lets `tolerance_load_bias` feed the tolerance window.
- **Text entry (L6)** — `jev.py` turns free text into a 6-D appraisal (rules first, optional LLM fallback), `noul.py` provides boundary signals (intimacy / command / insult / coercion / threat), and `mcp_server.py` exposes `tick` / `recall` / `state` over stdio MCP for Claude Code, Codex and other agents.
- **Multi-character contagion (L7)** — bounded appraisal transfer between isolated engines: pairs, bidirectional pairs, automatic relationship strength from trust/love, directed networks with multi-hop decay and directional relationships.
- **Social scene (L8)** — persistent directed peer relationships, turn orchestration and an optional LLM utterance layer (DeepSeek / Kimi, **off by default**, falls back to local templates; API keys are stored locally with Windows DPAPI encryption).
- **Proactive contact (L8.5)** — a deterministic scheduler that answers "who wants to reach out now?" without ticking the engine or writing memory.
- **Dashboard** — a localhost web panel for live channels, tolerance zones, memory audit, contagion lab and the friend scene.
- **Game interface v1** — an in-process `game_api.step()` or a localhost HTTP server (`game_server.py`) with a Godot 4 example; no plugin, no database, no network, no API key.
- **QQ bridge** — optional NapCat / OneBot v11 bridge that connects QQ group and private chat to the engine.
- **Zero runtime dependencies**, Python ≥ 3.10, MIT license.

## Quick start

```bash
pip install emotion-dynamics      # PyPI package name
# or run from a clone:
git clone https://github.com/fenghua2006/emotion-engine
cd emotion-engine
uv run python engine.py
uv run python characters/kokomi.py
```

Without `uv`, plain `python engine.py` works too (Python 3.10+, standard library only). See [`examples/quickstart.py`](examples/quickstart.py) for a minimal script.

### Basic usage

```python
from engine import (
    EmotionEngine, EmotionalState, Personality, Appraisal,
    MemoryStore, SensitizationStore,
)

persona = Personality(extraversion=0.7, neuroticism=0.6, agreeableness=0.7)
engine = EmotionEngine(
    state=EmotionalState(), personality=persona,
    memory=MemoryStore(), scars=SensitizationStore(),
)

result = engine.tick(Appraisal(
    goal_relevance=0.8, goal_conduciveness=-0.7,
    expectedness=0.2, other_agency=0.9,
    coping_potential=0.2, social_evaluation=-0.3,
))
# result["state"]       -> raw value of all 10 channels
# result["felt"]        -> log-compressed perceived values
# result["blends"]      -> coexisting blends, e.g. ["joy+sadness"]
# result["atmosphere"]  -> -1 relaxed .. +1 tense
# result["tolerance"]   -> load / capacity / zones / pending hysteresis
```

`engine.tick(..., trace=True)` returns a `StepTrace`; with `trace=False` the behaviour is unchanged.

### Dashboard

```bash
# single-character dashboard, default character -> http://localhost:9020
uv run python dashboard/server.py

# pick a character
uv run python dashboard/server.py --char furina

# persistent relationship memory (isolated per character_id, user_id)
uv run python dashboard/server.py --memory-db dashboard/_relationship_memory.db --user-id alice

# L7 multi-character lab -> http://localhost:9020/contagion
# L8 friend scene      -> http://localhost:9020/scene
# L4 memory audit      -> http://localhost:9020/memory
```

### MCP

```bash
python mcp_server.py --db memory.db --character-id furina --user-id player
```

Zero-dependency stdio MCP server exposing `tick`, `recall` and `state`. See [`docs/MCP.md`](docs/MCP.md).

### Game interface (Godot 4 / Python)

```bash
python game_server.py            # localhost HTTP server on 127.0.0.1:8765
# then import examples/godot_http/project.godot in Godot 4 and press F5
```

Python games can call `from game_api import step` directly. The event table, snapshot contract and build instructions are in [`docs/GAME_API.md`](docs/GAME_API.md).

## Architecture

```
                    ┌──────────────┐
                    │  Atmosphere  │  -1 relaxed ~ +1 tense
                    │  modifier    │  modulates gated appraisal before write
                    └──────┬───────┘
    ┌──────────────────────┼──────────────────────┐
    ▼                      ▼                      ▼
┌────────┐          ┌────────────┐         ┌──────────────┐
│  Fast  │◄─────────│   Slow     │         │   Absence    │
│  6 ch  │  gate    │  trust     │  couple │  longing     │
│ joy    │◄─────────│  love      │────────►│  guilt       │
│ sad    │  modulate│           │         │              │
│ anger  │          └────────────┘         └──────────────┘
│ fear   │
│ disgust│          ┌────────────┐
│surprise│          │ Interaction│  channels modulate, never cancel
└───┬────┘          │   Matrix   │
    │               └────────────┘
    ▼
┌─────────┐    ┌──────────┐    ┌──────────────┐
│ Elastic │───►│  Memory  │───►│ Sensitization │
│ Decay   │    │ Arousal  │    │ Kindling +    │
│no ceiling    │ consolidation│  │ Bayesian threat│
└─────────┘    └──────────┘    └──────────────┘
```

`core.py` holds channel definitions, elastic decay, 6-D appraisal, gating, the interaction matrix and slow-channel growth. `engine.py` composes memory, tolerance, atmosphere, scars and expression. Every layer added after L5 is **off by default** and leaves the default curve untouched.

### Layers

| Layer | What it adds | Status |
|---|---|---|
| L0 | core channels, 6-D appraisal, elastic decay, trace | done |
| L1 | six fast channels reference line + goldens | done |
| L2 | trust / love / longing / guilt slow channels + goldens | done |
| L3 | atmosphere and scar ordering fix | done |
| L3.5 | meta-emotion (second-order appraisal), trace-only | v0, default off |
| L4 | relationship memory, hygiene, episode cards, audit | v0.3 |
| L5 / L5.1 | tolerance window, four-domain capacity, expression consistency | done |
| L6 | JEV text appraisal, Noul boundary signals, MCP server | v0, default off |
| L7 | multi-character contagion: pairs, networks, directionality | v0 |
| L8 | friend scene, directed relationships, optional LLM utterances | v0 |
| L8.5 | proactive contact scheduler | v0 |
| Game API | HTTP + in-process interface for games | v1 |

## Repository layout

| Path | Contents |
|---|---|
| `core.py`, `engine.py` | pure dynamics and the composition root |
| `atmosphere.py`, `tolerance.py`, `meta_emotion.py` | bounded control layers |
| `memory.py`, `contagion.py`, `social.py`, `proactive.py` | relationship memory, multi-character and scene layers |
| `jev.py`, `noul.py`, `expression.py`, `llm_client.py`, `llm_config_store.py`, `text_cues.py` | text entry, expression and optional LLM |
| `mcp_server.py`, `game_api.py`, `game_server.py` | external interfaces (MCP, game v1) |
| `dashboard/` | localhost web UI (panel, contagion lab, scene, memory) |
| `characters/`, `bridge/`, `examples/` | persona distillations, QQ bridge, Godot example |
| `fixtures/`, `scripts/` | six golden fixtures and reference/verification scripts |
| `docs/` | design contracts and layer documents (Chinese) |

## Testing and CI

```bash
python -m unittest discover              # full suite: 632 tests
ruff check .                             # lint
coverage run -m unittest discover && coverage report   # fail_under = 80
python scripts/generate_l1_golden.py --check            # and L2 / L5, plus --legacy
```

GitHub Actions runs lint, the full suite with coverage and all six golden checks on every push and pull request. Golden fixtures are behaviour contracts: changes to `core.py` formulas or L1/L2 reference lines require regenerating the affected fixture and reviewing the diff.

## Design documents

The design documents are written in Chinese and shipped in [`docs/`](docs/):

- [`docs/CORE.md`](docs/CORE.md) — L0 contract and `StepTrace`
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — layer boundaries, maintainability guardrails
- [`docs/INCREMENTAL_PLAN.md`](docs/INCREMENTAL_PLAN.md) — L0–L8.5 plan and acceptance
- [`docs/META_EMOTION.md`](docs/META_EMOTION.md) — meta-emotion model and literature map
- [`docs/MEMORY_SYSTEM.md`](docs/MEMORY_SYSTEM.md) — relationship memory design
- [`docs/TOLERANCE.md`](docs/TOLERANCE.md) — tolerance window and domain capacity
- [`docs/JEV.md`](docs/JEV.md), [`docs/MCP.md`](docs/MCP.md) — text entry and MCP contract
- [`docs/L7_MULTI_CHARACTER.md`](docs/L7_MULTI_CHARACTER.md), [`docs/L8_SOCIAL_SCENE.md`](docs/L8_SOCIAL_SCENE.md), [`docs/L8_5_PROACTIVE_CONTACT.md`](docs/L8_5_PROACTIVE_CONTACT.md)
- [`docs/GAME_API.md`](docs/GAME_API.md) — game interface v1
- [`docs/CALIBRATION.md`](docs/CALIBRATION.md) — calibration notes

## Contributing

Issues and pull requests are welcome. Please read [`CONTRIBUTING.md`](CONTRIBUTING.md) first: it covers how to run the tests, lint and goldens, and which invariants (goldens, layer boundaries, default-off switches) must hold.

## License

MIT © 2026 枫骅 (scc2012 / fenghua2006)
