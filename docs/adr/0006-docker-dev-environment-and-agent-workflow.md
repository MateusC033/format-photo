# 0006. Docker Dev Environment and Multi-Agent Workflow

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

FormatPhoto combines native image codecs (`rawpy`/LibRaw, `pillow-heif`/libheif,
`Pillow`), multiprocessing queues, a local Claude MCP server, and a `PySide6`
desktop panel. Multiple specialized agents will work across separate phases
and parallel waves, so the project needs:

1. A reproducible Linux runtime environment where every agent and check runs
   against identical dependencies and system libraries without colliding with
   the host Windows `.venv`.
2. Clear parallel-work and review rules (mirroring `new-job`'s ADRs `0025` and
   `0026`) so agents stay focused, never collide on shared files, and never
   merge unreviewed or untested code to `main`.

## Decision

### Docker environment

A multi-stage `Dockerfile` (based on `python:3.12-slim-bookworm` with `uv`
`0.14.0` and `libgomp1` for `rawpy` OpenMP support) runs as a non-root `app`
user and isolates the container virtualenv at `/opt/venv`:

- **`dev` target** (default `docker compose up -d dev`, container
  `format-photo-dev`): installs `dev` and `mcp` extras, mounts the repository
  at `/app`, persists caches in the `format-photo-cache` named volume, and runs
  `ruff`, `mypy`, `pytest`, CLI, and MCP checks.
- **`runtime` target** (`profiles: ["runtime"]`): minimal runtime image with
  core dependencies plus the `mcp` extra and no development tooling.

Interactive native Windows `PySide6` window testing runs directly on Windows
during Phase 2/3, while all core engine, thumbnail, queue, i18n, CLI, MCP
protocol, lint, typing, and test checks run reproducibly inside Docker and
GitHub Actions CI.

### Multi-agent workflow

Work is split into specialized agents with short, clean contexts (Orchestrator,
Foundation/Docker/CI, Core Engine, Thumbnails, i18n & CLI, Resumable Queue &
Workers, Desktop `PySide6`, Claude MCP Server, QA & Tests, Read-only
Reviewer-Architect & Security/License Reviewer, and Phase 4 Multi-OS Release &
Site CD):

- **Sequential Phase 0**: repository setup, Docker/CI, and contract freeze
  (`config/` `ImageConfig`, event types, and module protocols) finish and pass
  Gate 0 before any parallel wave begins.
- **Disjoint parallel waves**: Phase 1A (`core/`, `thumbnails/`, `i18n/`),
  Phase 1B (`queue/`, `cli/`), and Phase 2 (`desktop/`, `claude_plugin/`).
- **Mandatory gates**: every branch passes automated checks (Docker + CI) and
  independent read-only review (architecture, security, original-file safety,
  Apache 2.0/LGPL compliance, and no local-only rules in Git) before the
  Orchestrator—sole merger to `main`—integrates it.
- **Frozen dependencies**: agents never add or upgrade dependencies without
  approval from the Orchestrator and Mateus.

## Consequences

- Every agent and reviewer shares one identical Linux Python 3.12 runtime with
  native `rawpy`/`pillow-heif` libraries and zero collision with Windows
  `.venv`.
- Parallel waves avoid merge conflicts while mandatory review and QA gates
  catch regressions, original-file hazards, or license issues before merge.
- Interactive desktop GUI rendering cannot run natively inside the headless
  Linux container, so Windows validation remains a dedicated Phase 2/3 step.

## Alternatives considered

- **Host-only Python virtualenvs**: rejected because native codec libraries
  and OS differences can drift across machines and agents.
- **Installing Qt/X11/VNC inside the dev container**: rejected as heavy and
  unnecessary when the Phase 2/3 desktop target is native Windows first.
- **Unstructured parallel agents merging directly to `main`**: rejected due to
  high risk of conflicting contract changes, skipped reviews, and broken tests.
