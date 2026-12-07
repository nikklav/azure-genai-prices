---
name: commit
description: "Review, stage and commit a change in azure-genai-prices. Use when asked to commit, amend, or prepare work for a push or pull request."
---

# Commit a change

Commit only when the user asked for it. Small changes may go straight to `main`; use a short-lived branch (`feat/…`, `fix/…`, `docs/…`, `chore/…`) when the user wants a pull request.

## 1. Before staging

- `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` all pass. CI runs the same on every supported Python.
- Every changed symbol has its existing tests updated, not only new tests added.
- User-visible change → README section and a CHANGELOG line under `## [Unreleased]` (`update-docs` skill).
- Run the `review-change` skill on the diff and fix or justify every finding.

## 2. Stage

- Stage explicit paths. Never `git add -A`: the checkout can hold scratch files and `.DS_Store`.
- A refreshed `snapshot.json` is a ~2 MB diff: commit it on its own unless it belongs to a parser change.
- No secrets, private hostnames, customer names or local paths in the diff; this repository is public.

## 3. Message

- Conventional commits: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`; subject under 72 characters, imperative, lower case after the type.
- The body says what changed and why, in prose, as the existing history does (`git log -5`): which Azure quirk caused it and what a user would have seen (a wrong price, a $0 cost, an exception).
- No `Co-Authored-By` line and no AI or tool attribution.
- Write the message to a file and use `git commit -F <file>`, so backticks in it are not run by the shell.

## 4. After

- `git show --stat HEAD`: exactly the intended files.
- Push only when asked. Releasing is a separate step (`release` skill).
