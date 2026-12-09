# Translation rules of this migration

Project conventions that every Port task follows. Start from the plugin rulebook
(`cpp-rust-idioms`); add a rule here only when the same gap came up in two or more units.

| # | C++ construct | Rust form | Since |
|---|---|---|---|
| 1 | (example) `Status` return + out-parameter | `Result<T, Error>`; the facade maps back | wave L0 |
| 2 | Arithmetic the C++ lets wrap (unsigned arithmetic, hashes such as `hash_djb2`, RNG such as `rand_XOR`, counters) | `wrapping_*` / `Wrapping<T>` (or explicit `as` truncation); plain `+ - *` only where the C++ cannot overflow. Every profile keeps `overflow-checks = true` (DQ-04), so a missed wrap aborts instead of diverging silently | Foundation (DQ-04) |

A construct with no rule: mirror the C++ statement by statement, mark it
`// TODO(port): rule-gap <what>`, and list it in the unit record's `notes`.
