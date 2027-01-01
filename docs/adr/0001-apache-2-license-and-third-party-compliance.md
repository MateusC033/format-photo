# 0001. Apache 2.0 License and Third-Party Compliance

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

FormatPhoto will be published as a public open-source project on GitHub and
distributed via GitHub Pages and GitHub Releases. The project owner wants
anyone to be able to inspect, modify, fork, contribute improvements, build
derivative products, and commercialize the software freely, while clearly
protecting the author with warranty and liability disclaimers and preventing
unauthorized endorsement claims.

At the same time, FormatPhoto relies on native codec and UI libraries (such as
`LibRaw` via `rawpy`, `libheif` via `pillow-heif`, and `Qt`/`PySide6`) whose
licenses include LGPL/CDDL obligations when redistributed inside compiled
desktop binaries.

## Decision

FormatPhoto is licensed under the **Apache License, Version 2.0**
(`Copyright 2027 Mateus Caldeira`), recorded in `LICENSE` with attribution
details in `NOTICE` and contribution rules in `CONTRIBUTING.md`.

For source distributions, dependencies are declared normally in
`pyproject.toml`. For bundled desktop binary releases (Windows, and later
macOS and Linux), releases must preserve dynamic linking where required by
LGPL components and bundle a `THIRD_PARTY_LICENSES.md` file listing the
notices and license texts of all redistributed libraries (`Pillow`,
`pillow-heif`/`libheif`, `rawpy`/`LibRaw`, `PySide6`/`Qt`, `pydantic`, and
`mcp` when included).

## Consequences

- Permissive commercial and non-commercial reuse, modification, forks, and
  derivative products are explicitly allowed.
- Section 3 adds an express patent license with litigation termination;
  Section 6 protects the "FormatPhoto" / "Format Photo" name from implied
  endorsement; Sections 7 and 8 disclaim warranties and limit liability on an
  "AS IS" basis.
- Release packaging workflows require a small compliance step to assemble
  `THIRD_PARTY_LICENSES.md` and keep LGPL shared libraries replaceable rather
  than statically linked without corresponding object/source provisions.

## Alternatives considered

- **MIT License**: simpler and also permissive with an "AS IS" disclaimer, but
  lacks the explicit patent grant, trademark/endorsement clause, and
  modification-notice rules provided by Apache 2.0.
- **GPL / AGPL**: would block closed-source commercial derivatives, which
  contradicts the owner's stated goal.
