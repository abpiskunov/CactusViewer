# migration/ - the state of the C++ to Rust migration

Everything a later session, a reviewer or CI needs is in this folder. Nothing here is a cache of
a tool: files are written by tasks, checked by the migration tools, and read by people.

| Path | What | Written by | May a Port task change it? |
|---|---|---|---|
| `validation-plan.yaml` | Accepted plan: components, third-party decisions, comparison settings, thresholds, gates, policy globs | Specifying; later only a `Plan amendment:` task | No |
| `decisions.md` | User decisions with question ids | Any task that asked | Append only |
| `environment.json` | Preflight result: Rust, C++ and build toolchains, network, context | Investigating, Foundation | No (report re-checks in the task result) |
| `depgraph.json` | Dependency graph and port order (`cpp2rust-tools depgraph`) | Investigating, Planning | No (regenerate) |
| `behavior/<component>.yaml` | Behavior catalog: what the C++ does, each entry citing a passing check | Behavior tasks | No |
| `corpus/<component>/cases.jsonl` | Surface cases: inputs only | Behavior tasks | No (append-only for Behavior tasks) |
| `corpus/<component>/seam/*.trace.jsonl` | Recorded C++ seam traces: inputs and expected results | Behavior tasks, by running the C++ | No |
| `corpus/<component>/surface/*.trace.jsonl` | Recorded C++ surface observations | Behavior tasks, by running the C++ | No |
| `corpus/test-ids.txt` | Test ids of the C++ suite at the start | Foundation | No |
| `masks/<component>.json` | Approved noise masks and rewrites | Behavior tasks propose; the user approves | No |
| `harness/<component>/` | Tap header, facade taps, capture and replay glue, properties | Seam and Behavior tasks | No |
| `units/<unit>.yaml` | One record per port unit | Planning; the unit's own task | Its own record only |
| `translation-rules.md` | Project translation conventions | Foundation; Plan amendment | No |
| `tools/cpp2rust-tools/` | The migration tools crate, copied from the scenario skill, so CI and people run the same code; `target/` is not committed | Foundation; later only a judge-only pull request | No |
| `out/` | Logs and results of local runs. Not committed (`.gitignore`) | Any run | n/a |

Rules:

1. Expected values are **recorded from the C++**, never typed. Recorded files are append-only.
2. One change is either a judge change (plan, corpus, masks, harness, tools) or an
   implementation change, never both. `cpp2rust-tools policy-scan` enforces it.
3. A unit is done when `cpp2rust-tools gate-check --gate unit --target <unit>` passes on the commit
   in the task's own Validating run (no CI, DQ-07); quote the GATE line and report path.
4. Thresholds live only in `validation-plan.yaml`.

The toolchain is pinned in `rust-toolchain.toml` at the repository root. `cpp2rust-tools` means:

```text
cargo run -q --release --locked --manifest-path migration/tools/cpp2rust-tools/Cargo.toml -- <subcommand> ...
```

Run a gate: `cpp2rust-tools gate-check --gate <gate> --target <unit or component>`.
Results: `migration/out/gates/<gate>/<target>/report.json` and one log per check.

## CactusViewer specifics

- Product: `bin/CactusViewer.exe` (Win32/D3D11 image viewer, one unity TU `src/main.cpp`). Build: `b.bat release|debug` under vcvars64 (use `migration\harness\build.cmd <mode>`; it sets up vcvars64). `src/res.res` is a build output and is gitignored.
- Switches: `CPP_RUST_IMPL_<COMPONENT>=cpp|rust` per component, read by `b.bat` (default `cpp`; when any is `rust`, `b.bat` builds the `migrated` staticlib from the `rust/` workspace with crt-static, links it and writes `bin/CactusViewer.map`). No `rust/*/src` exists yet.
- No C++ test suite: `cpp-suite` means "b.bat builds"; `corpus/test-ids.txt` is empty. No CI (DQ-07): gates are proven by each task's own Validating run.
- Environment matrix: rows release (`b.bat release`, DEBUG_MODE=0) and debug (`b.bat debug`, DEBUG_MODE=1); `env-matrix.json` row 0 = release, row 1 = debug (DEBUG_MODE); `harness/build.cmd both` builds both (`bin/CactusViewer.<row>.exe`) and `harness/surface.cmd` compares every case on both rows against `corpus/<component>/surface/cases.<row>.trace.jsonl`.
- Surface cases: none recorded yet. The surface driver task records them; until then the baseline gate's `surface.cmd` runs in `allow-empty` mode (baseline only; every other gate is strict).

### Surface checklist (from the investigation; to be covered by recorded cases)

- exe: `CactusViewer.exe [path]` (file: load image and scan folder; directory: scan folder; none: empty window); exit code/category.
- GUI: window, D3D11 render, immediate-mode UI, thumbnail bar, histograms, pixel inspector, paint/crop/blur/color adjust, F11 fullscreen, drag and drop, keyboard/mouse/scroll.
- Files read: BMP GIF ICO JPEG JXR PNG TIFF DDS (WIC), WEBP (libwebp), stb_image fallback; EXIF from JPEG; `%APPDATA%\CactusViewer\config.json`; `%LOCALAPPDATA%\Voidstar\FilePilot\FPilot-Session.json`; registry HKLM font lookup; Explorer sort via IShellWindows.
- Files written: `config.json`; saved images (WIC / stb_image_write); clipboard bitmap (CF_BITMAP); `save.ppm` in cwd (source.cpp:1338, not contractual); debug_log (DEBUG_MODE=1, not contractual).
- Build options: DEBUG_MODE 0/1, `/subsystem:Windows`; resources `logo.ico`, VERSIONINFO 2.3.0.
