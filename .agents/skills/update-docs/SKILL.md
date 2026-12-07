---
name: update-docs
description: "Update README.md and CHANGELOG.md with a code change. Use when a change touches a public name, CLI command or flag, a supported model family or product, pricing behaviour, or the release process."
---

# Update the docs

`README.md` is the only user documentation and is rendered on PyPI and GitHub. `CHANGELOG.md` follows Keep a Changelog.

## README

1. Before changing code, search the README for the names, flags and models you are about to touch; every hit is a candidate.
2. Edit the section that owns the topic: Quick start, Integrations, Regions, Deployment tiers, Long-context billing, Images/pages/megapixels, Redis sync, CLI, How prices are sourced, Limitations.
3. Verify every example and number against the current code and the bundled snapshot: run the snippet, or `uv run azure-genai-prices price …` for a price. Prices and counts quoted in the README go stale with each snapshot refresh; recheck the ones near your change.
4. Describe the current state. No "previously" or dated notes.
5. Use plausible public examples only: no real endpoints, keys or customer deployment names.

## CHANGELOG

- One line per user-visible change under `## [Unreleased]`, in `Added`, `Changed`, `Fixed`, `Removed` or `Documentation`.
- Say what a user would notice: the price that was wrong, the error that now appears, the new name to call.
- Internal refactors and test-only changes need no entry.

## Agent guidance

A changed command, path or procedure also changes `AGENTS.md` or the skill that describes it (`.agents/skills/`).
