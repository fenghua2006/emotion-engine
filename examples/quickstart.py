"""Minimal Emotion Engine quickstart: one event, ten channels.

Run from the repository root:
    python examples/quickstart.py

No third-party dependencies, no network, no API keys.
"""

from __future__ import annotations

import sys
from pathlib import Path

# The repository uses flat top-level modules; make the repo root importable
# when this file is run directly as a script.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import (  # noqa: E402
    Appraisal,
    EmotionEngine,
    EmotionalState,
    MemoryStore,
    Personality,
    SensitizationStore,
    respond,
)


def main() -> None:
    persona = Personality(
        extraversion=0.7, neuroticism=0.6,
        agreeableness=0.7, openness=0.8,
    )
    engine = EmotionEngine(
        state=EmotionalState(),
        personality=persona,
        memory=MemoryStore(),
        scars=SensitizationStore(),
    )

    # Event: a close friend publicly blames you for something you did not do.
    appraisal = Appraisal(
        goal_relevance=0.8,
        goal_conduciveness=-0.7,
        expectedness=0.2,
        other_agency=0.9,
        coping_potential=0.2,
        social_evaluation=-0.3,
    )

    # respond() ticks the engine once and returns expression, action tendency,
    # a local template utterance and the raw channel values. Use engine.tick()
    # directly when you only need the dynamics.
    reply = respond(engine, "betrayal", appraisal)
    state = reply["_state"]

    print("Raw channels (10 independent channels, sorted):")
    for name, value in sorted(state.items(), key=lambda kv: kv[1], reverse=True):
        print(f"  {name:<9} {value:.3f}")

    print("Blends:        ", reply["blends"])
    print("Shock channels:", reply["shock_channels"])
    print("Atmosphere:    ", reply["atmosphere"])
    tolerance = reply["tolerance"]
    print(
        "Tolerance:     ",
        f"zone={tolerance['zone']} load={tolerance['load']:.3f} "
        f"capacity={tolerance['capacity']:.3f}",
    )
    print("Dominant:      ", reply["_dominant"])
    print("Expression:    ", reply["expression"])
    print("Action:        ", reply["action"])
    print("Utterance:     ", reply["utterance"])


if __name__ == "__main__":
    main()
