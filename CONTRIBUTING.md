# Contributing to Emotion Engine

Thanks for taking the time to contribute. Bug reports, design discussions, documentation fixes and pull requests are all welcome. You can write in English or Chinese.

## Ground rules

A few invariants keep the engine reproducible. Please respect them in every change:

1. **Golden fixtures are behaviour contracts.** `fixtures/l1_golden*.json`, `l2_golden*.json` and `l5_tolerance_golden*.json` lock the reference lines. Changing formulas in `core.py`, L1/L2 slow-channel behaviour or tolerance math requires regenerating the affected fixture and reviewing every diff line. Legacy fixtures are immutable unless the legacy path itself is intentionally changed.
2. **New layers ship off by default.** Trace keys, result keys and default curves must stay identical when a new switch is off. If a feature changes behaviour, add an explicit switch, keep it off by default, and add an A/B test.
3. **Layer boundaries are enforced by tests.** `core.py` must not import `engine`, `atmosphere`, `tolerance`, `memory` or any LLM client. `meta_emotion.py` imports only the standard library and `core`. `mcp_server.py` must not import `dashboard`.
4. **Never persist personality.** Memory, meta-emotion, contagion, scenes and proactive scheduling must not write `Personality` or `baseline()`.
5. **No secrets in the repository.** API keys come from environment variables or the local DPAPI-encrypted store (`llm_config_store.py`); `llm_config.json`, `*.db`, save files and logs are git-ignored. Never commit them.

## Development setup

Requirements: Python 3.10+ (CI runs 3.12). The runtime has **zero third-party dependencies**.

```bash
git clone https://github.com/fenghua2006/emotion-engine
cd emotion-engine

# any of these environments works
python -m venv .venv
# or: uv venv

# dev tools (lint + coverage)
uv pip install ruff coverage            # or: pip install ruff coverage
```

## Running checks locally

```bash
python -m unittest discover                          # full suite (632 tests)
ruff check .                                         # lint (CI gate)
coverage run -m unittest discover && coverage report # coverage, fail_under = 80

# six golden checks (current + legacy for each layer)
python scripts/generate_l1_golden.py --check
python scripts/generate_l1_golden.py --legacy --check
python scripts/generate_l2_golden.py --check
python scripts/generate_l2_golden.py --legacy --check
python scripts/generate_l5_tolerance_golden.py --check
python scripts/generate_l5_tolerance_golden.py --legacy --check
```

All of the above run in CI on every push and pull request. Please run at least the full test suite and `ruff check .` before opening a PR.

## Making a change

- **Small, focused commits.** Commit messages follow the existing style, e.g. `v0.8.6: add ...` or `fix: ...`.
- **Tests next to the feature.** New layers add their own `test_*.py` file and are listed in `pyproject.toml` coverage sources when they contain runtime code.
- **Docs stay in sync.** If a contract, API endpoint or layer boundary changes, update the matching document under `docs/` and the summary in `README.md` / `README.en.md`.
- **Default-off switches.** Public entry points that could change results are constructor parameters or `engine.tick(...)` keyword arguments; do not change default behaviour silently.
- **Style.** `ruff` selects `E` and `F` with `E501` ignored. Comments and docstrings may be Chinese or English. Keep the flat module layout; modules are imported by top-level name.

## Pull request checklist

- [ ] Full test suite passes (`python -m unittest discover`)
- [ ] `ruff check .` is clean
- [ ] All six golden checks pass
- [ ] Coverage stays at or above the 80% gate
- [ ] Tests cover the new behaviour (and failure / fallback paths)
- [ ] Docs and `README` / `README.en.md` updated when needed
- [ ] No API keys, databases, logs or local config files added

## Reporting bugs

Open an issue with:

- what you expected and what happened;
- a minimal script or event sequence that reproduces it (the `Appraisal` fields or input text);
- Python version and commit hash;
- whether any optional switch (`legacy_*`, `meta_emotion_enabled`, `llm.enabled`, …) was on.

## Security

Please report security issues privately to the maintainer rather than opening a public issue. Do not include API keys or personal chat logs in reports.

## License

By contributing you agree that your contributions are licensed under the MIT License.
