# Decisions

One line per user decision. The id is the `ask_user` question id. Tasks append; nobody rewrites.

| Id | Date | Kind | Subject | Answer | Recorded in |
|---|---|---|---|---|---|
| DQ-01 (art_01M9DSASPP8HMD1VBFZ69H8PM0) | 2026-12-09 | third-party | One row per library: keep or replace | Keep all as-is (libwebp, FreeType, stb, cJSON, easyexif, cute_files, renderdoc_app, Windows system APIs) | plan `third_party` |
| DQ-02 (art_01M9DSASPVNQ84WPH3Q2C8MDCK) | 2026-12-09 | contract | Which outputs are contractual | Default contract. Compared: config.json bytes and keys; saved image pixels; window screenshots at fixed size for fixed inputs and scripted actions; folder-scan and sort order (natural sort); process exit code/category; clipboard bitmap pixels. Not contractual: timing and thread interleaving; debug_log text (DEBUG_MODE=1); debug save.ppm in cwd; GPU/driver pixel noise (masked only through Triage); FilePilot/Explorer sort results that depend on external shell state | catalog `observation`, masks |
| DQ-03 (art_01M9DSASPVNQ84WPH3Q2C8MDCM) | 2026-12-09 | scope | End state | Port everything first-party, including the Win32 window/event shell and the D3D11 renderer (windows crate). Only third-party code stays C/C++ | plan `components` |
| DQ-04 (art_01M9DSASPVNQ84WPH3Q2C8MDCN) | 2026-12-09 | policy | Panic strategy; integer overflow; out-of-memory | panic = abort for CactusViewer.exe; integer overflow reproduces C++ wrapping (release sets overflow-checks = false, so plain arithmetic wraps in the shipped build; dev/harness/gate profiles keep overflow-checks = true so an unintended overflow is caught, hence every place the C++ is meant to wrap must use wrapping_* or Wrapping<T>); out-of-memory abort accepted; data races are fixed and reported | this file |
| DQ-05 (art_01M9DSASPW6J2BJC0S17F7S1P6) | 2026-12-09 | inputs | Sample inputs | No user samples, no capture build: generated corpus (BMP GIF ICO JPEG JXR PNG TIFF DDS WEBP, animated GIF/WEBP, EXIF-rotated JPEG), config.json variants, folder layouts | `migration/corpus/` |
| DQ-06 (art_01M9DSASPW6J2BJC0S17F7S1P7) | 2026-12-09 | thresholds-matrix | Thresholds, environment matrix, techniques | Template thresholds; rows release (b.bat release, DEBUG_MODE=0) and debug (b.bat debug, DEBUG_MODE=1); default techniques only | plan `components`, gates |
| DQ-07 (art_01M9DSASPW6J2BJC0S17F7S1P8) | 2026-12-09 | plan acceptance | The whole validation plan | Accepted with one change: no CI exists, so no CI workflow (ci/migration-gate.yml) is added and `.github/workflows/migration-gate.yml` is not in policy.protected; gates are proven by each task's Validating run | plan `accepted` |

Kinds: scope, third-party, plan acceptance, contract, policy, mask approval, behavior triage
(`intended`, `bug-preserve`, `bug-fix`, `dont-care`), header change, rebaseline, crate, rule.
