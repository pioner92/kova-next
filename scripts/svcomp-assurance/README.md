# External verifier assurance — SV-COMP 2026

This opt-in experiment covers **all 15 tasks** in the official
[`c/signedintegeroverflow-regression` directory](https://gitlab.com/sosy-lab/benchmarking/sv-benchmarks/-/tree/7efe28dd29576b46927b7a34e8f742bd90966a75/c/signedintegeroverflow-regression)
at [SV-COMP 2026](https://sv-comp.sosy-lab.org/2026/benchmarks.php) tag `svcomp26`,
commit `7efe28dd29576b46927b7a34e8f742bd90966a75`. All 15 use the
`no-overflow` property, LP64. The original task files, source and license
are retrieved directly from the official repository and checked against
pinned SHA-256 hashes. The upstream copyright and redistribution terms
are in [LICENSE-SV-BENCHMARKS.txt](LICENSE-SV-BENCHMARKS.txt).

## Reproduce

From the repository root, with the Next compiler and kprove built
(see [build the verifier](../../README.md#2-build-and-run-the-formal-verifier) and [build the Next compiler](../../README.md#3-explore-the-proof-aware-compiler-and-gates-optional)), Python 3, Apple Clang, Z3
and cvc5 on macOS ARM64:

```sh
bash scripts/svcomp-assurance/run.sh
```

The optional environment variables `KOVA_COMPILER` and `KPROVE` select
absolute executable paths; `KOVA_LANG_ROOT` selects the exact source
checkout for provenance. To avoid a network fetch, set
`SVCOMP_SOURCE_DIR` to an absolute directory containing the official
`c/` tree at the pinned commit. Every required file is still hash-checked.
The runner creates a fresh temporary directory, prints its location, and
retains generated code, mappings, original C and native Kova execution
receipts, proof receipts, strict-result.json and timing data. It returns
nonzero on a mismatch, missing case, unsupported case outside the explicit
profile, or failed negative control. Nothing runs in normal builds/CI.

### Scope and method

A typed Clang AST mapper translates the deterministic scalar subset
without consulting the expected verdict. The original preprocessed C
source is independently compiled with signed-integer-overflow UBSan and
executed; native Kova is built and executed with checks. Each proof runs
both Z3 and cvc5 with a fresh proof cache and `--no-cache`, then cold and
warm cache verdicts are compared. For unsafe cases, the original C
overflow witness line must correspond to the refuted Kova operation;
safe results must also match concrete values. The test corpus has no
nondeterministic inputs.

One task contains an implementation-defined out-of-range signed narrowing,
which the default mapper deliberately rejects. The separate explicit
profile applies only to a literal terminal narrowing followed directly
by printing that value and returning zero. The [competition rules](https://sv-comp.sosy-lab.org/2026/rules.php)
exclude conversions from the signed-overflow property. On tested Clang
ARM64 LP64, the observed narrowing is two's-complement truncation
and is represented by explicit Kova wrap, with the original C and native
Kova values required to agree. This is not a general C-cast equivalence.

### Recorded result

At Kova Next source `404626e87b4472d579bffb249f1e793462f46c36`,
15/15 verdicts matched (5 safe proved, 10 unsafe refuted, zero false
proofs). Results were independently replayed and the verifier was also
rebuilt from pinned source with matching verdicts. The default conservative
mapper matched 14/15; the explicit target profile resolved the final
case. The tools used were Apple Clang 21.0.0, Z3 5.5.0 and cvc5 1.5.0.

SHA-256 of tested binaries:

- Next compiler: `0ce938450f3481a3810d9eaeb728dd94968538c74dee7eab079b48c66cf587fd`
- Installed kprove: `68af9e96db6a22d24affffa36497d9d142e9e0b6a4365800577e3cf97e7b8583`
- Independently rebuilt kprove: `1b4d1ddb0b82f68a3923f8959021a4a390f5e540f6abd918bff9a5b583892020`

The installed and rebuilt executables need not be byte-identical.
The runner records the actual source revision and hashes of executables
for each new run; a new result applies to those versions.

This is scoped external-corpus verdict parity, not a result for the full
SV-COMP suite, the entire NoOverflows category, or certification of
kprove, compiler/runtime or the rest of Kova.
