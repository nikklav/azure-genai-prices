---
name: release
description: "Cut a new azure-genai-prices version and publish it to PyPI. Use when asked to release, bump the version, tag, or publish."
---

# Release

Publishing goes through `.github/workflows/release.yml` with PyPI Trusted Publishing: no token exists anywhere. It runs when a GitHub Release is published (or by hand), re-runs lint and tests, builds, checks metadata and uploads. Pushing a tag alone publishes nothing.

Only release when the user asked to. Publishing to PyPI cannot be undone: a version number can never be reused.

## Steps

1. On an up-to-date `main` with CI green.
2. Refresh the snapshot if it is from before the last first-of-month (`refresh-snapshot` skill).
3. Choose the version (Semantic Versioning; while `0.x`, a breaking change bumps the minor). Set it in `pyproject.toml` `version` only (`__version__` is read from the installed metadata; run `uv sync` after the bump); check with `uv run azure-genai-prices --version`.
4. CHANGELOG: rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` and open a new empty `## [Unreleased]` above it.
5. Verify locally:

   ```bash
   uv run ruff check . && uv run ruff format --check . && uv run pytest -q
   uv build && uvx twine check dist/*
   ```

6. Commit `chore: release X.Y.Z` (or fold it into the last change, as the history does), push `main`.
7. With the user's go-ahead, create the release, which tags and triggers the publish:

   ```bash
   gh release create vX.Y.Z --title vX.Y.Z --notes-file <the version's changelog section>
   ```

8. Watch the `Release` run (`gh run list --workflow release.yml`) and confirm the version on <https://pypi.org/project/azure-genai-prices/>.
