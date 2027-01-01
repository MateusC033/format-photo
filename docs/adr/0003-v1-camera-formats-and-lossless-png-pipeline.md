# 0003. v1 Camera Formats and Lossless PNG Conversion Pipeline

- Date: 2027-01-01
- Status: Accepted
- Order: none

## Context

Users shoot photographs across DSLRs, mirrorless cameras, and smartphones in
diverse formats that often lack universal compatibility or require reliable
lossless archival in PNG. Conversions must preserve resolution and color
fidelity while guaranteeing that original camera files are never damaged or
silently overwritten, even if a run crashes midway.

## Decision

Version 1 supports the following input groups through trusted Python
libraries:

- **Camera RAW** (`CR2`, `CR3`, `NEF`, `ARW`, `DNG`, `RAF`, `ORF`, `RW2`, and
  other LibRaw-supported formats) decoded via `rawpy`.
- **HEIC / HEIF** decoded via `pillow-heif`.
- **Standard and web formats** (`JPEG`, `WebP`, `TIFF`, `BMP`, `GIF`, `AVIF`,
  `PNG`) decoded via `Pillow`.

Every conversion follows a deterministic four-stage pipeline:

1. **Detect and decode** using content/header inspection with extension
   dispatch.
2. **Normalize**: apply EXIF orientation transpose, preserve native resolution
   (unless the user opts into resizing), and convert embedded ICC profiles to
   sRGB consistently.
3. **Encode lossless PNG** with configurable zlib compression level and
   optimization, honoring the configured metadata policy (`keep`, `strip_gps`,
   or `strip_all`).
4. **Commit atomically**: write to a temporary `.tmp` file in the destination
   directory and rename it to `.png` only after encoding completes cleanly,
   applying the collision policy (`skip`, `rename`, or `overwrite` only for
   outputs, never modifying source files).

## Consequences

- Output PNGs are lossless with no compression artifacts and no partial/corrupt
  files left behind on interruption.
- Source files remain strictly read-only.
- PNG files produced from lossy high-resolution JPEGs or HEICs can be larger
  on disk than their inputs; user-facing docs and UI will explain that PNG
  prioritizes lossless fidelity over lossy file size reduction.

## Alternatives considered

- **Lossy JPEG/WebP output as default**: rejected because the product goal is
  high-resolution lossless PNG output.
- **Shelling out to external ImageMagick/dcraw binaries**: rejected to keep
  installation self-contained, predictable, and easier to package on Windows,
  macOS, and Linux.
