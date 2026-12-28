# Third-party attribution

Kova Next is an independent extension/fork project. This document identifies upstream materials included in this repository; it does not apply a new license to the independently authored additions.

## Kova and C-reader

- Original project: [kovalang-org/kova](https://github.com/kovalang-org/kova).
- Pinned upstream revision: [`cf2205dfa6ee722a60715d16f8f12e27d02f36a3`](https://github.com/kovalang-org/kova/tree/cf2205dfa6ee722a60715d16f8f12e27d02f36a3), version 0.3.1.
- Upstream licensing: **Apache-2.0 WITH LLVM-exception**, as stated in the original [license](third_party/upstream-kova/LICENSE). Its complete, unmodified [third-party notices](third_party/upstream-kova/THIRD_PARTY_NOTICES.md) are preserved. Links within the unmodified upstream text referring to code not included in this repository can be found in the pinned upstream tree.
- The [`kova_fork` patch](kova_fork/patches/stage4_proved_m3max.patch) and custom entry point add project-specific proof-aware checks and ARM64 backend changes to the upstream compiler. The full upstream compiler source is fetched through the pinned package dependency rather than copied as a complete upstream tree into this repository.
- The committed [C-reader archive and header](vendor/cread/macos-arm64/) are unchanged official pinned upstream artifacts. Their respective Git blob IDs are `8816b2b287104f463310347aafdd124f2975925a` (archive) and `4396d1c88b470421f0fc91ee4b1a5f40233868ad` (header), matching the pinned upstream Git tree. See the original [C-reader provenance](third_party/upstream-kova/vendor/cread/VENDOR.md), [Aro provenance](third_party/upstream-kova/vendor/aro/README.md) and [runtime provenance](third_party/upstream-kova/vendor/runtime/VENDOR.md).
- The archive includes Aro and Zig code (retain [Zig/Aro MIT license](third_party/upstream-kova/licenses/zig/LICENSE)) and compiler support with additional terms ([LLVM compiler-rt license](third_party/upstream-kova/licenses/compiler-rt/LICENSE.TXT), [credits](third_party/upstream-kova/licenses/compiler-rt/CREDITS.TXT), [musl copyright](third_party/upstream-kova/licenses/musl/COPYRIGHT), [musl notices](third_party/upstream-kova/licenses/musl-NOTICES)). These are exact copies from the matching upstream distribution, verified against [the pinned upstream release notice checksum manifest](https://github.com/kovalang-org/kova/blob/cf2205dfa6ee722a60715d16f8f12e27d02f36a3/tools/release/notices.sha256).
- If distributing separately built compiler or application binaries, review the upstream notice guidance for **what those binaries actually include**. Additional runtime, target platform or standard-library dependencies can carry other notices.

## yyjson

The [bundled yyjson source](libs/yyjson/vendor/) is from [ibireme/yyjson](https://github.com/ibireme/yyjson), version 0.13.0. Its [original MIT license](libs/yyjson/vendor/LICENSE) and existing source attribution remain in place.

## Independent additions and external tools

Kova Next contains project-specific tooling, bindings, tests, documentation and patches. The upstream license and notices above cover upstream-derived materials; they do not assign a new license to unrelated additions. Dependencies such as Z3, cvc5, Quint, Rust/Cargo and system SQLite retain their respective licenses; they are used as external tools or system dependencies, not distributed here as their full implementations.

The original technical overview has been preserved at [README-STACK.md](README-STACK.md).
