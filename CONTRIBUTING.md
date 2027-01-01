# Contributing to FormatPhoto

Thank you for your interest in FormatPhoto.

FormatPhoto is licensed under the [Apache License 2.0](LICENSE). You are welcome
to fork the repository, report issues, propose improvements via pull requests,
and build open-source or commercial derivative products under the terms of the
license.

## Branch and commit conventions

- Use branch `main` as the base branch (do not open PRs targeting `master`).
- Follow [Conventional Commits](https://www.conventionalcommits.org/):
  `<type>: <short summary in the imperative>` (for example, `feat: add RAW
  decoder`, `fix: handle EXIF orientation tag`, `docs: update README`).
- Do not commit secrets, local runtime caches, or unrelated large binaries.
- Keep pull requests focused and include unit or integration tests for behavior
  changes.

## Local development checks

FormatPhoto uses `uv` with Python 3.11+ (3.12 recommended). Before opening a
pull request, run:

```bash
uv sync --extra dev
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
```

## Licensing of contributions

Unless you explicitly state otherwise, any contribution intentionally
submitted for inclusion in FormatPhoto is licensed under the Apache License 2.0,
as described in Section 5 of `LICENSE`.
