# Docker dev environment and multi-agent work plan

- Date: 2027-01-01
- Order: none
- Version: Unreleased (CHANGELOG)
- ADRs: 0006

## Goal

Rebuild the FormatPhoto work plan into a specialized multi-agent roadmap with
mandatory reviews and tests at every phase gate, and set up a reproducible
Docker environment (`dev` and `runtime`) running all core checks inside Linux
containers.

## What was done

- Created the interactive multi-agent work plan map (stored locally at
  `docs/planning/0001-build-plan.html`, gitignored) covering 11 specialized
  agent roles, mandatory task lifecycle, sequential Phase 0 contract freeze,
  disjoint-folder parallel waves (1A, 1B, 2), Gates 0/1/2/4, Docker scope,
  and multi-OS Phase 4 rollout.
- Added `.dockerignore`, multi-stage `Dockerfile` (`python:3.12-slim-bookworm`,
  `uv 0.14.0`, `libgomp1` for `rawpy`, non-root `app` user, isolated
  `/opt/venv`), and `docker-compose.yml` (`dev` default service with live
  mount and `format-photo-cache` volume, plus optional `runtime` profile).
- Recorded ADR `0006` (`0006-docker-dev-environment-and-agent-workflow.md`),
  updated `README.md` with Docker commands, and added an entry to
  `CHANGELOG.md`.

## Tested

- Verified GitHub Actions CI run `53180471924` on `main` (`chore: initial
  FormatPhoto repository...`): `completed success` in 30s.
- Started Docker Desktop (`29.8.2`), built `dev`, ran
  `docker compose up -d dev`: `format-photo-dev` reported
  `Up About a minute (healthy)`.
- Inside `format-photo-dev`:
  - Codec & MCP import check (`format_photo`, `PIL`, `pillow_heif`, `rawpy`,
    `pydantic`, `mcp`): `OK: 0.1.0 13.0.0 1.9.0 0.28.0`.
  - `docker compose exec -T dev ruff check .` — `All checks passed!`
  - `docker compose exec -T dev ruff format --check .` —
    `20 files already formatted`
  - `docker compose exec -T dev mypy src` —
    `Success: no issues found in 9 source files`
  - `docker compose exec -T dev pytest` — `2 passed in 0.54s`
- Built `runtime` target and ran
  `docker compose --profile runtime run --rm runtime` — printed
  `FormatPhoto 0.1.0 ready` (exit code 0; `mcp==2.4.1`).

## Left for later

- Phase 0C: freeze `format_photo.config` (`ImageConfig` + JSON Schema),
  event bus types, and module protocols (Gate 0).
- Phase 1A/1B: parallel implementation of `core/`, `thumbnails/`, `i18n/`,
  `queue/`, and `cli/` (Gate 1).
- Phase 2/3: Windows `PySide6` desktop panel and local Claude MCP server,
  followed by Mateus's validation on Windows (Gate 2).
- Phase 4: automated Windows/macOS/Linux release workflows and GitHub Pages
  deployment (`site/`).

## Open questions

None.
