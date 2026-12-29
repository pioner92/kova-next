#!/usr/bin/env python3
"""Comprehensive regression test suite for kbind hardening (R1/R2/R3/R4/R5).

Covers:
  - F1:     C++ std::string embedded NUL, empty string, Unicode, and error paths
  - R2-014: Non-const C++ reference (T&) mutations vs const T&, pass-by-value, and unsupported T& rejection
  - R2-015: Overloaded C++ methods and free functions calling real C++ names
  - B1:     Object filename collision (a/common.cpp vs b/common.cpp)
  - B2:     Header invalidation via -MMD -MF for #include <...> and transitive headers
  - R2-017: Switching prebuilt dylib -> .a and .a -> dylib cleans only managed staged libs
  - R2-020: Bit-for-bit deterministic .a archives across directories and wall-clock time
  - A2:     Structured mapped/skipped signature reporting (--report, --strict, --ignore-skipped)
  - R3-013: Root --header entry identity in cache key (A -> B -> A)
  - B2-sh:  Earlier -I directory shadowing a previously resolved #include <...>
  - R3-014: Unknown numeric C++ enum tags return CppError instead of last variant
  - R3-019: Wide named C++ enums (u64/i64/i8) and unrepresentable enum rejection
  - R4-008: C++ enum with underlying bool preserves true=1 / false=0 without inversion
  - R4-011: C++ enum aliases use canonical variant + alias constants preserving equality and roundtrip
  - R3-016: const noexcept C++ methods dispatch to const overload with immutable Kova receiver
  - R4-009: const T& vs T&& overload dispatch never selects skipped rvalue-ref overload
  - R3-018: Fail-closed constructor policy for borrowed views/references + --allow-borrowed-ctor-args
  - R3-020: Aliased T& parameters preserve address identity (direct) or fail closed (buffered)
  - R3-021: Returning std::string_view compiles and preserves empty/NUL/Unicode
  - R3-022: Throwing C++ destructors rejected in RAII cleanup + abort defense-in-depth
  - R4-012: Same short class/enum names in distinct namespaces compile, link, and run together
  - R4-013: Source parameter names colliding with synthetic ABI/Kova locals are hygienically isolated
  - R4-022: Prebuilt archive colliding with bridge archive fails closed on cold & warm builds
  - R4-023: Renaming --name cleans stale owned .kova files and protects unowned user sources
  - R5-003: Variadic C++ declarations explicitly skipped instead of silently binding fixed overloads
  - R5-010: Synthetic kbind C ABI and Kova names reserved before user methods/functions
  - R5-011: Deleted declarations (explicitlyDeleted) and abstract classes rejected safely
  - A2-ext: LinkageSpecDecl (extern "C" / extern "C++") walked, mapped, and enforced under --strict
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KBIND = ROOT / "kbind.py"
KPROVE = Path(
    os.environ.get(
        "KPROVE_BIN",
        str(ROOT.parent / "kprove" / "kova-out" / "release" / "kprove"),
    )
).expanduser().resolve()
DEFAULT_KOVA_PROVED = (
    ROOT.parent / "kova_fork" / "src_work" / "kova-out" / "release" / "kova_proved"
)
KOVA_PROVED = Path(
    os.environ.get("KOVA_PROVED_BIN", str(DEFAULT_KOVA_PROVED))
).expanduser().resolve()


def resolve_kova_proved_bin(raw: str | Path | None = None) -> Path:
    if raw is None:
        candidate = KOVA_PROVED.expanduser().resolve()
        raw_shown = str(KOVA_PROVED)
    else:
        raw_shown = str(raw)
        candidate = Path(raw).expanduser().resolve()
    if not (candidate.is_file() and os.access(candidate, os.X_OK)):
        raise AssertionError(
            f"Expected executable kova_proved compiler at {candidate} (from {raw_shown!r}) "
            "(set KOVA_PROVED_BIN or run kova_fork/build_fork.sh first)"
        )
    return candidate


def require_kova_proved() -> Path:
    return resolve_kova_proved_bin()


def run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise AssertionError(
            f"Command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
        )
    return proc


def run_kbind(
    args: list[str],
    *,
    check: bool = True,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return run_cmd([sys.executable, str(KBIND)] + args, check=check, env=env)


def kova_env(pkg_dir: Path, sanitize: bool = False) -> dict[str, str]:
    env = os.environ.copy()
    lib_dir = str(pkg_dir / ("lib_san" if sanitize else "lib"))
    env["LIBRARY_PATH"] = lib_dir
    env["DYLD_LIBRARY_PATH"] = lib_dir
    return env


def run_kova_tests(pkg_dir: Path, *, sanitize: bool = True, release: bool = True) -> None:
    run_cmd(["kova", "check"], cwd=pkg_dir, env=kova_env(pkg_dir, sanitize=False))
    run_cmd(["kova", "test"], cwd=pkg_dir, env=kova_env(pkg_dir, sanitize=False))
    if sanitize:
        run_cmd(["kova", "test", "--sanitize"], cwd=pkg_dir, env=kova_env(pkg_dir, sanitize=True))
    if release:
        run_cmd(["kova", "test", "--release"], cwd=pkg_dir, env=kova_env(pkg_dir, sanitize=False))


def build_and_run_kova_main(pkg_dir: Path, main_code: str) -> str:
    """Compiles a Kova package with a main.kova entry point and runs the produced binary."""
    import shutil

    src_dir = pkg_dir / "src"
    (src_dir / "main.kova").write_text(main_code, encoding="utf-8")
    bin_dir = pkg_dir / "bin_out"
    if bin_dir.exists():
        shutil.rmtree(bin_dir)
    bin_dir.mkdir(parents=True)
    env = kova_env(pkg_dir, sanitize=False)
    run_cmd(["kova", "build", "--no-cache", f"--out-dir={bin_dir}"], cwd=pkg_dir, env=env)
    bins = [p for p in bin_dir.iterdir() if p.is_file() and os.access(p, os.X_OK)]
    assert len(bins) == 1, f"Expected 1 executable in {bin_dir}, got {bins}"
    res = run_cmd([str(bins[0])], cwd=pkg_dir, env=env)
    return res.stdout.strip()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_f1_std_string_embedded_nul_empty_unicode() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_f1_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "str_api.hpp").write_text(
            """#pragma once
#include <string>

namespace f1 {
class StrBox {
public:
    explicit StrBox(std::string initial);
    ~StrBox();
    void set(const std::string &v);
    std::string get() const;
private:
    std::string val_;
};

std::string echo_string(const std::string &s);
std::string make_nul_string();
std::string make_empty_string();
std::string make_unicode_string();
std::string fail_string();
} // namespace f1
""",
            encoding="utf-8",
        )
        (cpp_dir / "str_api.cpp").write_text(
            """#include "str_api.hpp"
#include <stdexcept>

namespace f1 {
StrBox::StrBox(std::string initial) : val_(std::move(initial)) {}
StrBox::~StrBox() = default;
void StrBox::set(const std::string &v) { val_ = v; }
std::string StrBox::get() const { return val_; }

std::string echo_string(const std::string &s) { return s; }
std::string make_nul_string() { return std::string("a\\0b", 3); }
std::string make_empty_string() { return std::string(); }
std::string make_unicode_string() { return std::string("h\\xc3\\xa9llo \\xf0\\x9f\\x9a\\x80"); }
std::string fail_string() { throw std::runtime_error("boom-string"); }
} // namespace f1
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "str_api.hpp"),
            "--name", "str_api",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "str_api.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        (pkg_dir / "src" / "str_api.test.kova").write_text(
            """import std::testing

test "F1 std::string preserves embedded NUL, empty string, Unicode, and frees on error" {
    // C++ -> Kova embedded NUL ("a\\0b")
    let from_cpp: String = try make_nul_string()
    let b1: []u8 = from_cpp.bytes()
    testing::expect(b1.len() == 3 && b1[0] == 97 && b1[1] == 0 && b1[2] == 98)

    // Kova -> C++ -> Kova roundtrip with embedded NUL
    var raw: List<u8> = List<u8>.new()
    raw->push(97)
    raw->push(0)
    raw->push(98)
    let nul_str: String = String.from(own raw)
    let echoed: String = try echo_string(nul_str)
    let b2: []u8 = echoed.bytes()
    testing::expect(b2.len() == 3 && b2[0] == 97 && b2[1] == 0 && b2[2] == 98)
    testing::expect(echoed == nul_str)

    // Empty string roundtrip (must free C++ buffer cleanly under LSan)
    let empty1: String = try make_empty_string()
    testing::expect(empty1 == "" && empty1.bytes().len() == 0)
    let empty2: String = try echo_string("")
    testing::expect(empty2 == "" && empty2.bytes().len() == 0)

    // UTF-8 Unicode roundtrip
    let uni_expected: String = "héllo 🚀"
    let uni1: String = try make_unicode_string()
    testing::expect(uni1 == uni_expected)
    let uni2: String = try echo_string(uni_expected)
    testing::expect(uni2 == uni_expected)

    // Class method roundtrip with embedded NUL
    var box: StrBox = try StrBox.new(nul_str)
    let box_got: String = try box.get()
    testing::expect(box_got == nul_str && box_got.bytes().len() == 3)
    try box->set(uni_expected)
    testing::expect(try box.get() == uni_expected)

    // Exception path frees error buffer cleanly
    let err_res: String!CppError = fail_string()
    testing::expect(err_res.error != null && err_res.error.message == "boom-string")
}
""",
            encoding="utf-8",
        )

        run_kova_tests(pkg_dir, sanitize=True, release=True)
        if KPROVE.is_file():
            run_cmd([str(KPROVE), "--audit-callers", str(pkg_dir / "src" / "str_api.kova")])


def test_r2_014_non_const_ref_mutations_and_rejection() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r2_014_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        report_path = base / "report.json"
        cpp_dir.mkdir()

        (cpp_dir / "refs.hpp").write_text(
            """#pragma once
#include <cstdint>
#include <string>

namespace refs {

enum class Mode : int32_t {
    Off = 0,
    On = 1,
};

class Counter {
public:
    explicit Counter(int64_t step);
    ~Counter();
    void add_into(int64_t &acc) const;
private:
    int64_t step_;
};

void bump_count(int64_t &v);
int64_t bump_and_return(int64_t &v);
void bump_int(int &x);
void scale_double(double &d, double factor);
void toggle_flag(bool &b);
void flip_mode(Mode &m);
int64_t read_const_ref(const int64_t &v);
int64_t pass_by_value(int64_t v);

// Unsupported reference forms must be skipped cleanly, never lowered to pass-by-value
void unsupported_mut_string(std::string &s);
int64_t &unsupported_mut_ret();
void unsupported_rval_ref(int64_t &&x);

} // namespace refs
""",
            encoding="utf-8",
        )
        (cpp_dir / "refs.cpp").write_text(
            """#include "refs.hpp"

namespace refs {
Counter::Counter(int64_t step) : step_(step) {}
Counter::~Counter() = default;
void Counter::add_into(int64_t &acc) const { acc += step_; }

void bump_count(int64_t &v) { v += 1; }
int64_t bump_and_return(int64_t &v) { v += 1; return v; }
void bump_int(int &x) { x += 10; }
void scale_double(double &d, double factor) { d *= factor; }
void toggle_flag(bool &b) { b = !b; }
void flip_mode(Mode &m) { m = (m == Mode::Off) ? Mode::On : Mode::Off; }
int64_t read_const_ref(const int64_t &v) { return v * 2; }
int64_t pass_by_value(int64_t v) { v += 100; return v; }

void unsupported_mut_string(std::string &s) { s += "!"; }
static int64_t g_slot = 0;
int64_t &unsupported_mut_ret() { return g_slot; }
void unsupported_rval_ref(int64_t &&x) { (void)x; }
} // namespace refs
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "refs.hpp"),
            "--name", "refs",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "refs.cpp"),
            "--report", str(report_path),
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        report = json.loads(report_path.read_text(encoding="utf-8"))
        skipped_sigs = {item["cpp_signature"]: item["reason"] for item in report["skipped"]}
        assert any("unsupported_mut_string" in s for s in skipped_sigs), f"Expected unsupported_mut_string skipped: {skipped_sigs}"
        assert any("unsupported_mut_ret" in s for s in skipped_sigs), f"Expected unsupported_mut_ret skipped: {skipped_sigs}"
        assert any("unsupported_rval_ref" in s for s in skipped_sigs), f"Expected unsupported_rval_ref skipped: {skipped_sigs}"
        kova_src = (pkg_dir / "src" / "refs.kova").read_text(encoding="utf-8")
        assert "unsupported_mut_string" not in kova_src
        assert "unsupported_mut_ret" not in kova_src
        assert "unsupported_rval_ref" not in kova_src

        (pkg_dir / "src" / "refs.test.kova").write_text(
            """import std::testing

test "R2-014 non-const T& propagates mutations, const T& reads, pass-by-value leaves caller unchanged" {
    // Non-const int64_t&: 41 -> 42 -> 43
    var count: i64 = 41
    try bump_count(mut count)
    testing::expect(count == 42)
    let ret: i64 = try bump_and_return(mut count)
    testing::expect(ret == 43 && count == 43)

    // Non-const int&, double&, bool&, enum&
    var xi: i32 = 5
    try bump_int(mut xi)
    testing::expect(xi == 15)

    var d: f64 = 2.5
    try scale_double(mut d, 4.0)
    testing::expect(d == 10.0)

    var flag: bool = false
    try toggle_flag(mut flag)
    testing::expect(flag)

    var m: Mode = Mode.Off
    try m->flip_mode()
    testing::expect(m == Mode.On)

    // Method taking non-const int64_t&
    let c: Counter = try Counter.new(7)
    try c.add_into(mut count)
    testing::expect(count == 50)

    // const int64_t& read-only
    testing::expect(try read_const_ref(21) == 42)

    // pass-by-value int64_t leaves caller value unchanged
    let orig: i64 = 7
    let by_val: i64 = try pass_by_value(orig)
    testing::expect(by_val == 107 && orig == 7)
}
""",
            encoding="utf-8",
        )

        run_kova_tests(pkg_dir, sanitize=True, release=True)
        if KPROVE.is_file():
            run_cmd([str(KPROVE), "--audit-callers", str(pkg_dir / "src" / "refs.kova")])


def test_r2_015_overloaded_methods_and_functions() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r2_015_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "overload.hpp").write_text(
            """#pragma once
#include <cstdint>
#include <string>

namespace ov {
class Formatter {
public:
    explicit Formatter(std::string prefix);
    ~Formatter();
    std::string label(int64_t v) const;
    std::string label(double v) const;
    static std::string tag(int64_t v);
    static std::string tag(double v);
private:
    std::string prefix_;
};

std::string label(int64_t v);
std::string label(double v);
} // namespace ov
""",
            encoding="utf-8",
        )
        (cpp_dir / "overload.cpp").write_text(
            """#include "overload.hpp"
#include <cmath>

namespace ov {
Formatter::Formatter(std::string prefix) : prefix_(std::move(prefix)) {}
Formatter::~Formatter() = default;

std::string Formatter::label(int64_t v) const {
    return prefix_ + ":i64:" + std::to_string(v);
}
std::string Formatter::label(double v) const {
    return prefix_ + ":f64:" + std::to_string(static_cast<int64_t>(std::llround(v * 10.0)));
}
std::string Formatter::tag(int64_t v) {
    return "static_i64:" + std::to_string(v);
}
std::string Formatter::tag(double v) {
    return "static_f64:" + std::to_string(static_cast<int64_t>(std::llround(v * 10.0)));
}
std::string label(int64_t v) {
    return "fn_i64:" + std::to_string(v);
}
std::string label(double v) {
    return "fn_f64:" + std::to_string(static_cast<int64_t>(std::llround(v * 10.0)));
}
} // namespace ov
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "overload.hpp"),
            "--name", "overload",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "overload.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        # Bridge C++ MUST invoke real C++ name `label`/`tag`, never synthetic `label_2`/`tag_2`
        bridge_cpp = (pkg_dir / "cpp_gen" / "overload_cpp_bridge.cpp").read_text(encoding="utf-8")
        assert "->label_2(" not in bridge_cpp
        assert "::label_2" not in bridge_cpp
        assert "::tag_2" not in bridge_cpp
        assert "&ov::Formatter::label" in bridge_cpp
        assert "&ov::Formatter::tag" in bridge_cpp
        assert "&ov::label" in bridge_cpp

        (pkg_dir / "src" / "overload.test.kova").write_text(
            """import std::testing

test "R2-015 overloaded C++ methods, static methods, and free functions compile and dispatch cleanly" {
    let fmt: Formatter = try Formatter.new("box")
    testing::expect(try fmt.label(42) == "box:i64:42")
    testing::expect(try fmt.label_2(3.5) == "box:f64:35")
    testing::expect(try Formatter.tag(7) == "static_i64:7")
    testing::expect(try Formatter.tag_2(1.5) == "static_f64:15")
    testing::expect(try label(9) == "fn_i64:9")
    testing::expect(try label_2(2.5) == "fn_f64:25")
}
""",
            encoding="utf-8",
        )

        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_b1_object_filename_collision() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_b1_") as td:
        base = Path(td)
        src_dir = base / "src"
        pkg_dir = base / "pkg"
        (src_dir / "a").mkdir(parents=True)
        (src_dir / "b").mkdir(parents=True)

        (src_dir / "ab.hpp").write_text(
            """#pragma once
#include <cstdint>
namespace ab {
int64_t alpha();
int64_t beta();
}
""",
            encoding="utf-8",
        )
        (src_dir / "a" / "common.cpp").write_text(
            '#include "ab.hpp"\nnamespace ab { int64_t alpha() { return 101; } }\n',
            encoding="utf-8",
        )
        (src_dir / "b" / "common.cpp").write_text(
            '#include "ab.hpp"\nnamespace ab { int64_t beta() { return 202; } }\n',
            encoding="utf-8",
        )

        common_args = [
            "--header", str(src_dir / "ab.hpp"),
            "--name", "ab",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(src_dir / "a" / "common.cpp"),
            "--cpp-src", str(src_dir / "b" / "common.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        # Verify distinct hashed .o files and nm shows BOTH alpha and beta symbols
        obj_files = sorted(p.name for p in (pkg_dir / "lib" / "obj").glob("common_*.o"))
        assert len(obj_files) == 2, f"Expected 2 distinct common_*.o files, got {obj_files}"

        archive = pkg_dir / "lib" / "libab_cpp_bridge.a"
        nm_out = run_cmd(["nm", "-gU", str(archive)]).stdout
        assert "alpha" in nm_out, f"Missing `alpha` symbol in nm output:\n{nm_out}"
        assert "beta" in nm_out, f"Missing `beta` symbol in nm output:\n{nm_out}"

        (pkg_dir / "src" / "ab.test.kova").write_text(
            """import std::testing

test "B1 distinct object names preserve both a/common.cpp and b/common.cpp symbols" {
    testing::expect(try alpha() == 101)
    testing::expect(try beta() == 202)
}
""",
            encoding="utf-8",
        )

        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_b2_header_invalidation_angle_and_transitive() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_b2_") as td:
        base = Path(td)
        inc_dir = base / "inc"
        src_dir = base / "src"
        pkg_dir = base / "pkg"
        inc_dir.mkdir()
        src_dir.mkdir()

        leaf_hdr = inc_dir / "leaf.hpp"
        val_hdr = inc_dir / "value.hpp"
        leaf_hdr.write_text("#pragma once\n#define LEAF_VAL 1\n", encoding="utf-8")
        val_hdr.write_text("#pragma once\n#include <leaf.hpp>\n#define VAL LEAF_VAL\n", encoding="utf-8")

        (src_dir / "val_api.hpp").write_text(
            "#pragma once\n#include <cstdint>\nint64_t current_val();\n",
            encoding="utf-8",
        )
        (src_dir / "val_api.cpp").write_text(
            '#include "val_api.hpp"\n#include <value.hpp>\nint64_t current_val() { return VAL; }\n',
            encoding="utf-8",
        )

        kbind_args = [
            "--header", str(src_dir / "val_api.hpp"),
            "--name", "val_api",
            "--out-dir", str(pkg_dir),
            "--include-dir", str(inc_dir),
            "--cpp-src", str(src_dir / "val_api.cpp"),
            "--build",
        ]

        main_code = """import std
import std::stdout

fn main(io: std::Io) !std::IoError {
    let v: i64!CppError = current_val()
    if v.error != null {
        try stdout::print("ERR\\n", io)
        return
    }
    try stdout::print("${v}\\n", io)
}
"""

        # Build 1: VAL == 1
        r1 = run_kbind(kbind_args)
        assert "built " in r1.stdout, r1.stdout
        assert build_and_run_kova_main(pkg_dir, main_code) == "1"

        # Build 2 (unchanged): must be cached
        r2 = run_kbind(kbind_args)
        assert "cached " in r2.stdout, r2.stdout

        # Modify transitive header leaf.hpp (1 -> 2), rebuild WITHOUT --force
        leaf_hdr.write_text("#pragma once\n#define LEAF_VAL 2\n", encoding="utf-8")
        r3 = run_kbind(kbind_args)
        assert "built " in r3.stdout, f"Expected rebuild after transitive header change:\n{r3.stdout}"
        assert build_and_run_kova_main(pkg_dir, main_code) == "2"

        # Modify direct angle-bracket header value.hpp (VAL -> 7), rebuild WITHOUT --force
        val_hdr.write_text("#pragma once\n#define VAL 7\n", encoding="utf-8")
        r4 = run_kbind(kbind_args)
        assert "built " in r4.stdout, f"Expected rebuild after #include <value.hpp> change:\n{r4.stdout}"
        assert build_and_run_kova_main(pkg_dir, main_code) == "7"


def test_r2_017_prebuilt_switch_dylib_and_static() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r2_017_") as td:
        base = Path(td)
        pre_dir = base / "prebuilt"
        pkg_dir = base / "pkg"
        pre_dir.mkdir()

        hdr = pre_dir / "foo_api.hpp"
        hdr.write_text("#pragma once\n#include <cstdint>\nint64_t foo_value();\n", encoding="utf-8")

        def make_dylib(out_path: Path, val: int) -> None:
            src = out_path.with_suffix(".cpp")
            src.write_text(f'#include "foo_api.hpp"\nint64_t foo_value() {{ return {val}; }}\n', encoding="utf-8")
            run_cmd([
                "clang++", "-std=c++20", "-O2", "-dynamiclib",
                "-install_name", "@rpath/libfoo.dylib",
                "-I", str(pre_dir), str(src), "-o", str(out_path),
            ])

        def make_static(out_path: Path, val: int) -> None:
            src = out_path.with_suffix(".cpp")
            obj = out_path.with_suffix(".o")
            src.write_text(f'#include "foo_api.hpp"\nint64_t foo_value() {{ return {val}; }}\n', encoding="utf-8")
            run_cmd(["clang++", "-std=c++20", "-O2", "-fPIC", "-I", str(pre_dir), "-c", str(src), "-o", str(obj)])
            run_cmd(["libtool", "-static", "-D", "-o", str(out_path), str(obj)])

        v1_dir = pre_dir / "v1"
        v2_dir = pre_dir / "v2"
        v3_dir = pre_dir / "v3"
        v1_dir.mkdir()
        v2_dir.mkdir()
        v3_dir.mkdir()

        lib_v1_dylib = v1_dir / "libfoo.dylib"
        lib_v2_static = v2_dir / "libfoo.a"
        lib_v3_dylib = v3_dir / "libfoo.dylib"
        make_dylib(lib_v1_dylib, 1)
        make_static(lib_v2_static, 2)
        make_dylib(lib_v3_dylib, 3)

        # Create an unrelated user file inside pkg/lib/ to prove kbind never deletes unmanaged files
        lib_dir = pkg_dir / "lib"
        lib_dir.mkdir(parents=True)
        user_file = lib_dir / "user_keep.txt"
        user_file.write_text("do-not-delete\n", encoding="utf-8")

        main_code = """import std
import std::stdout

fn main(io: std::Io) !std::IoError {
    let v: i64!CppError = foo_value()
    if v.error != null {
        try stdout::print("ERR\\n", io)
        return
    }
    try stdout::print("${v}\\n", io)
}
"""

        # Stage 1: prebuilt dylib (returns 1)
        run_kbind([
            "--header", str(hdr),
            "--name", "foo_wrap",
            "--out-dir", str(pkg_dir),
            "--prebuilt-lib", str(lib_v1_dylib),
            "--build",
        ])
        assert (lib_dir / "libfoo.dylib").is_file()
        assert not (lib_dir / "libfoo.a").exists()
        assert user_file.read_text(encoding="utf-8") == "do-not-delete\n"
        assert build_and_run_kova_main(pkg_dir, main_code) == "1"

        # Stage 2: switch dylib -> .a (returns 2); stale libfoo.dylib MUST be removed
        run_kbind([
            "--header", str(hdr),
            "--name", "foo_wrap",
            "--out-dir", str(pkg_dir),
            "--prebuilt-lib", str(lib_v2_static),
            "--build",
        ])
        assert not (lib_dir / "libfoo.dylib").exists(), "Stale libfoo.dylib was left behind!"
        assert (lib_dir / "libfoo.a").is_file()
        assert user_file.read_text(encoding="utf-8") == "do-not-delete\n"
        assert build_and_run_kova_main(pkg_dir, main_code) == "2"

        # Stage 3: switch .a -> dylib (returns 3); stale libfoo.a MUST be removed
        run_kbind([
            "--header", str(hdr),
            "--name", "foo_wrap",
            "--out-dir", str(pkg_dir),
            "--prebuilt-lib", str(lib_v3_dylib),
            "--build",
        ])
        assert not (lib_dir / "libfoo.a").exists(), "Stale libfoo.a was left behind!"
        assert (lib_dir / "libfoo.dylib").is_file()
        assert user_file.read_text(encoding="utf-8") == "do-not-delete\n"
        assert build_and_run_kova_main(pkg_dir, main_code) == "3"


def test_r2_020_deterministic_archive() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r2_020_") as td:
        base = Path(td)
        src_dir = base / "src"
        (src_dir / "a").mkdir(parents=True)
        (src_dir / "b").mkdir(parents=True)

        (src_dir / "det.hpp").write_text(
            "#pragma once\n#include <cstdint>\nint64_t part_a(int64_t x);\nint64_t part_b(int64_t x);\n",
            encoding="utf-8",
        )
        (src_dir / "a" / "unit.cpp").write_text(
            '#include "det.hpp"\nint64_t part_a(int64_t x) { return x + 1; }\n',
            encoding="utf-8",
        )
        (src_dir / "b" / "unit.cpp").write_text(
            '#include "det.hpp"\nint64_t part_b(int64_t x) { return x * 2; }\n',
            encoding="utf-8",
        )

        out1 = base / "clean_out_one"
        out2 = base / "clean_out_two_longer_name"

        def build_into(out_dir: Path, sanitize: bool) -> Path:
            args = [
                "--header", str(src_dir / "det.hpp"),
                "--name", "det",
                "--out-dir", str(out_dir),
                "--cpp-src", str(src_dir / "a" / "unit.cpp"),
                "--cpp-src", str(src_dir / "b" / "unit.cpp"),
                "--build",
            ]
            if sanitize:
                args.append("--sanitize")
            run_kbind(args)
            return out_dir / ("lib_san" if sanitize else "lib") / "libdet_cpp_bridge.a"

        ar1 = build_into(out1, sanitize=False)
        ar1_san = build_into(out1, sanitize=True)
        time.sleep(2.1)
        ar2 = build_into(out2, sanitize=False)
        ar2_san = build_into(out2, sanitize=True)

        h1, h2 = sha256_file(ar1), sha256_file(ar2)
        assert h1 == h2, f"Non-deterministic release archive: {h1} != {h2}"

        # Also cross-verify with system `shasum -a 256`
        sh1 = run_cmd(["shasum", "-a", "256", str(ar1)]).stdout.split()[0]
        sh2 = run_cmd(["shasum", "-a", "256", str(ar2)]).stdout.split()[0]
        assert sh1 == sh2 == h1

        hs1, hs2 = sha256_file(ar1_san), sha256_file(ar2_san)
        assert hs1 == hs2, f"Non-deterministic sanitize archive: {hs1} != {hs2}"


def test_a2_mapped_skipped_report_and_strict() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_a2_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        report_path = base / "custom_report.json"
        cpp_dir.mkdir()

        (cpp_dir / "mixed.hpp").write_text(
            """#pragma once
#include <cstdint>
#include <string>

namespace mix {

enum class Color : int32_t {
    Red = 0,
    Blue = 1,
};

struct Opaque {
    int a;
    int b;
};

class Widget {
public:
    explicit Widget(int64_t id);
    ~Widget();
    int64_t id() const;
    void raw_ptr_method(int *p);
    bool operator==(const Widget &other) const;
};

int64_t good_fn(int64_t x);
void bad_ref_fn(std::string &s);
Opaque bad_ret_fn();

template <typename T>
T tmpl_fn(T x) { return x; }

} // namespace mix
""",
            encoding="utf-8",
        )

        # Normal run with --report succeeds and reports both mapped and skipped signatures
        res = run_kbind([
            "--header", str(cpp_dir / "mixed.hpp"),
            "--name", "mixed",
            "--out-dir", str(pkg_dir),
            "--report", str(report_path),
        ])
        assert "mapped: 4, skipped: 5" in res.stdout, res.stdout
        assert "raw_ptr_method" in res.stdout, res.stdout
        assert "bad_ref_fn" in res.stdout, res.stdout
        assert "tmpl_fn" in res.stdout, res.stdout

        report = json.loads(report_path.read_text(encoding="utf-8"))
        assert report["summary"]["mapped_count"] == 4, report
        assert report["summary"]["skipped_count"] == 5, report
        mapped_names = [m["kova_name"] for m in report["mapped"]]
        assert mapped_names == ["Color", "Widget.new", "Widget.id", "good_fn"], mapped_names
        for s in report["skipped"]:
            assert s["reason"] and s["cpp_signature"] and s["kind"], s

        # --strict MUST fail (exit 2) when skipped signatures exist (even on cached run!)
        strict_fail = run_kbind(
            [
                "--header", str(cpp_dir / "mixed.hpp"),
                "--name", "mixed",
                "--out-dir", str(pkg_dir),
                "--strict",
            ],
            check=False,
        )
        assert strict_fail.returncode == 2, f"Expected exit 2 under --strict, got {strict_fail.returncode}"
        assert "--strict failed" in strict_fail.stderr, strict_fail.stderr

        # --strict with --ignore-skipped matching all skipped signatures passes (exit 0)
        strict_ignored = run_kbind([
            "--header", str(cpp_dir / "mixed.hpp"),
            "--name", "mixed",
            "--out-dir", str(pkg_dir),
            "--strict",
            "--ignore-skipped", "raw_ptr_method",
            "--ignore-skipped", "operator==",
            "--ignore-skipped", "bad_ref_fn",
            "--ignore-skipped", "bad_ret_fn",
            "--ignore-skipped", "tmpl_fn",
        ])
        assert strict_ignored.returncode == 0


def test_r3_013_root_header_switch_cache_identity() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r3_013_") as td:
        base = Path(td)
        hdr_dir = base / "hdrs"
        pkg_dir = base / "pkg"
        hdr_dir.mkdir()

        hdr_a = hdr_dir / "a.hpp"
        hdr_b = hdr_dir / "b.hpp"
        hdr_a.write_text(
            "#pragma once\n#include <cstdint>\ninline int64_t api_a() { return 101; }\n",
            encoding="utf-8",
        )
        hdr_b.write_text(
            "#pragma once\n#include <cstdint>\ninline int64_t api_b() { return 202; }\n",
            encoding="utf-8",
        )

        main_a = """import std
import std::stdout

fn main(io: std::Io) !std::IoError {
    let v: i64!CppError = api_a()
    if v.error != null {
        try stdout::print("ERR\\n", io)
        return
    }
    try stdout::print("${v}\\n", io)
}
"""
        main_b = """import std
import std::stdout

fn main(io: std::Io) !std::IoError {
    let v: i64!CppError = api_b()
    if v.error != null {
        try stdout::print("ERR\\n", io)
        return
    }
    try stdout::print("${v}\\n", io)
}
"""

        # Run 1: header A
        r1 = run_kbind([
            "--header", str(hdr_a),
            "--name", "switch_pkg",
            "--out-dir", str(pkg_dir),
            "--build",
        ])
        assert "parsed a.hpp" in r1.stdout, r1.stdout
        assert "api_a" in (pkg_dir / "c.h").read_text(encoding="utf-8")
        assert build_and_run_kova_main(pkg_dir, main_a) == "101"

        # Run 2: switch to header B in the same directory WITHOUT --force -> MUST regenerate
        r2 = run_kbind([
            "--header", str(hdr_b),
            "--name", "switch_pkg",
            "--out-dir", str(pkg_dir),
            "--build",
        ])
        assert "parsed b.hpp" in r2.stdout, f"Expected cache miss switching A -> B:\n{r2.stdout}"
        ch_b = (pkg_dir / "c.h").read_text(encoding="utf-8")
        assert "api_b" in ch_b and "api_a" not in ch_b, ch_b
        assert build_and_run_kova_main(pkg_dir, main_b) == "202"

        # Run 3: switch back to header A WITHOUT --force -> MUST regenerate
        r3 = run_kbind([
            "--header", str(hdr_a),
            "--name", "switch_pkg",
            "--out-dir", str(pkg_dir),
            "--build",
        ])
        assert "parsed a.hpp" in r3.stdout, f"Expected cache miss switching B -> A:\n{r3.stdout}"
        ch_a = (pkg_dir / "c.h").read_text(encoding="utf-8")
        assert "api_a" in ch_a and "api_b" not in ch_a, ch_a
        assert build_and_run_kova_main(pkg_dir, main_a) == "101"

        # Run 4: repeat header A unchanged -> MUST hit cache
        r4 = run_kbind([
            "--header", str(hdr_a),
            "--name", "switch_pkg",
            "--out-dir", str(pkg_dir),
            "--build",
        ])
        assert "cached bindings for a.hpp" in r4.stdout, r4.stdout


def test_b2_partial_earlier_include_dir_shadowing() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_b2_shadow_") as td:
        base = Path(td)
        inc1 = base / "inc1"
        inc2 = base / "inc2"
        src_dir = base / "src"
        pkg_dir = base / "pkg"
        inc1.mkdir()
        (inc2 / "sub").mkdir(parents=True)
        src_dir.mkdir()

        (inc2 / "cfg.hpp").write_text("#pragma once\n#define CFG_VAL 10\n", encoding="utf-8")
        (inc2 / "sub" / "leaf.hpp").write_text("#pragma once\n#define LEAF_ENUM 100\n", encoding="utf-8")

        (src_dir / "shadow_api.hpp").write_text(
            """#pragma once
#include <cstdint>
#include <sub/leaf.hpp>

enum class Tag : int32_t {
    Base = LEAF_ENUM,
};

int64_t get_cfg();
""",
            encoding="utf-8",
        )
        (src_dir / "shadow_api.cpp").write_text(
            """#include "shadow_api.hpp"
#include <cfg.hpp>
int64_t get_cfg() { return CFG_VAL; }
""",
            encoding="utf-8",
        )

        kbind_args = [
            "--header", str(src_dir / "shadow_api.hpp"),
            "--name", "shadow_api",
            "--out-dir", str(pkg_dir),
            "--include-dir", str(inc1),
            "--include-dir", str(inc2),
            "--cpp-src", str(src_dir / "shadow_api.cpp"),
            "--build",
        ]

        main_code = """import std
import std::stdout

fn main(io: std::Io) !std::IoError {
    let v: i64!CppError = get_cfg()
    if v.error != null {
        try stdout::print("ERR\\n", io)
        return
    }
    let t: i32 = Tag.Base.to_c_tag()
    try stdout::print("${v}:${t}\\n", io)
}
"""

        # Build 1: resolves both headers from inc2
        r1 = run_kbind(kbind_args)
        assert "built " in r1.stdout, r1.stdout
        assert build_and_run_kova_main(pkg_dir, main_code) == "10:100"

        # Build 2 (unchanged): cached
        r2 = run_kbind(kbind_args)
        assert "cached bindings" in r2.stdout and "cached " in r2.stdout, r2.stdout

        # Add shadowing header in earlier -I dir inc1/cfg.hpp (without --force)
        (inc1 / "cfg.hpp").write_text("#pragma once\n#define CFG_VAL 77\n", encoding="utf-8")
        r3 = run_kbind(kbind_args)
        assert "built " in r3.stdout, f"Expected rebuild after earlier -I shadow inc1/cfg.hpp:\n{r3.stdout}"
        assert build_and_run_kova_main(pkg_dir, main_code) == "77:100"

        # Add shadowing transitive header in earlier -I dir inc1/sub/leaf.hpp (without --force)
        (inc1 / "sub").mkdir(parents=True)
        (inc1 / "sub" / "leaf.hpp").write_text("#pragma once\n#define LEAF_ENUM 250\n", encoding="utf-8")
        r4 = run_kbind(kbind_args)
        assert "parsed shadow_api.hpp" in r4.stdout, f"Expected gen invalidation on inc1/sub/leaf.hpp:\n{r4.stdout}"
        assert "built " in r4.stdout, r4.stdout
        assert build_and_run_kova_main(pkg_dir, main_code) == "77:250"

        # Remove shadowing inc1/cfg.hpp -> must fall back to inc2/cfg.hpp
        (inc1 / "cfg.hpp").unlink()
        r5 = run_kbind(kbind_args)
        assert "built " in r5.stdout, f"Expected rebuild after removing shadow inc1/cfg.hpp:\n{r5.stdout}"
        assert build_and_run_kova_main(pkg_dir, main_code) == "10:250"


def test_r3_014_unknown_enum_tag_rejected() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r3_014_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "enum_err.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace eerr {
enum class Code : int32_t {
    Ok = 0,
    Warn = 10,
    Fail = 20,
};

Code known_code(int32_t idx);
Code unknown_code();
void corrupt_ref(Code &c);
int32_t accept_code(Code c);
} // namespace eerr
""",
            encoding="utf-8",
        )
        (cpp_dir / "enum_err.cpp").write_text(
            """#include "enum_err.hpp"
namespace eerr {
Code known_code(int32_t idx) {
    if (idx == 0) return Code::Ok;
    if (idx == 1) return Code::Warn;
    return Code::Fail;
}
Code unknown_code() { return static_cast<Code>(99); }
void corrupt_ref(Code &c) { c = static_cast<Code>(77); }
int32_t accept_code(Code c) { return static_cast<int32_t>(c); }
} // namespace eerr
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "enum_err.hpp"),
            "--name", "enum_err",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "enum_err.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        (pkg_dir / "src" / "enum_err.test.kova").write_text(
            """import std::testing

test "R3-014 unknown numeric C++ enum tags return CppError instead of last variant" {
    testing::expect(try known_code(0) == Code.Ok)
    testing::expect(try known_code(1) == Code.Warn)
    testing::expect(try known_code(2) == Code.Fail)
    testing::expect(try Code.Warn.accept_code() == 10)

    // Unknown C++ return tag MUST fail with CppError (never silently map to Code.Fail)
    let unk: Code!CppError = unknown_code()
    testing::expect(unk.error != null && unk.error.message.contains("99"))

    // Unknown C++ mutation through Code& MUST fail with CppError and not overwrite caller with Code.Fail
    var c: Code = Code.Ok
    let mut_err: !CppError = c->corrupt_ref()
    testing::expect(mut_err.error != null && mut_err.error.message.contains("77"))
    testing::expect(c == Code.Ok)

    // Direct Kova from_c_tag rejects unknown raw values
    testing::expect(try Code.from_c_tag(10) == Code.Warn)
    let bad1: Code!CppError = Code.from_c_tag(99)
    let bad2: Code!CppError = Code.from_c_tag(-1)
    testing::expect(bad1.error != null)
    testing::expect(bad2.error != null)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)

        # Also verify direct C ABI rejects invalid input/output raw enum tags
        harness = base / "abi_check.cpp"
        harness_bin = base / "abi_check"
        harness.write_text(
            """#include "enum_err_cpp_bridge.h"
#include <cstring>
#include <iostream>

int main() {
    int32_t out = -1;
    uint8_t *err = nullptr;
    int32_t rc = enum_err_cpp_fn_accept_code(99, &out, &err);
    if (rc == 0 || !err) {
        std::cerr << "expected rejection for unknown input tag\\n";
        return 1;
    }
    enum_err_cpp_free_buf(err);

    err = nullptr;
    rc = enum_err_cpp_fn_unknown_code(&out, &err);
    if (rc == 0 || !err || std::strstr(reinterpret_cast<const char *>(err), "99") == nullptr) {
        std::cerr << "expected rejection for unknown return tag\\n";
        return 2;
    }
    enum_err_cpp_free_buf(err);
    return 0;
}
""",
            encoding="utf-8",
        )
        run_cmd([
            "clang++", "-std=c++20",
            "-I", str(pkg_dir / "cpp_gen"),
            str(harness),
            str(pkg_dir / "lib" / "libenum_err_cpp_bridge.a"),
            "-o", str(harness_bin),
        ])
        run_cmd([str(harness_bin)])


def test_r3_019_wide_enum_values_and_representability() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r3_019_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "wide_enum.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace we {
enum class WideU64 : unsigned long long {
    Zero = 0ULL,
    BeyondI32 = 4294967297ULL,
    MaxU64 = 18446744073709551615ULL,
};

enum class WideI64 : int64_t {
    MinI64 = -9223372036854775807LL - 1,
    NegWide = -4294967297LL,
    MaxI64 = 9223372036854775807LL,
};

enum class NarrowI8 : int8_t {
    MinI8 = -128,
    MaxI8 = 127,
};

WideU64 echo_u64(WideU64 v);
WideU64 make_beyond_i32();
WideI64 echo_i64(WideI64 v);
NarrowI8 echo_i8(NarrowI8 v);
} // namespace we
""",
            encoding="utf-8",
        )
        (cpp_dir / "wide_enum.cpp").write_text(
            """#include "wide_enum.hpp"
namespace we {
WideU64 echo_u64(WideU64 v) { return v; }
WideU64 make_beyond_i32() { return WideU64::BeyondI32; }
WideI64 echo_i64(WideI64 v) { return v; }
NarrowI8 echo_i8(NarrowI8 v) { return v; }
} // namespace we
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "wide_enum.hpp"),
            "--name", "wide_enum",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "wide_enum.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        (pkg_dir / "src" / "wide_enum.test.kova").write_text(
            """import std::testing

test "R3-019 wide u64/i64 and narrow i8 enums compile in release and roundtrip exactly" {
    testing::expect(WideU64.Zero.to_c_tag() == 0)
    testing::expect(WideU64.BeyondI32.to_c_tag() == 4294967297)
    testing::expect(WideU64.MaxU64.to_c_tag() == 18446744073709551615)

    testing::expect(try make_beyond_i32() == WideU64.BeyondI32)
    testing::expect(try WideU64.BeyondI32.echo_u64() == WideU64.BeyondI32)
    testing::expect(try WideU64.MaxU64.echo_u64() == WideU64.MaxU64)
    let bad_u64: WideU64!CppError = WideU64.from_c_tag(4294967298)
    testing::expect(bad_u64.error != null)

    testing::expect(try WideI64.MinI64.echo_i64() == WideI64.MinI64)
    testing::expect(try WideI64.NegWide.echo_i64() == WideI64.NegWide)
    testing::expect(try WideI64.MaxI64.echo_i64() == WideI64.MaxI64)
    let bad_i64: WideI64!CppError = WideI64.from_c_tag(-2)
    testing::expect(bad_i64.error != null)

    testing::expect(try NarrowI8.MinI8.echo_i8() == NarrowI8.MinI8)
    testing::expect(try NarrowI8.MaxI8.echo_i8() == NarrowI8.MaxI8)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)

        # Negative representability check: 128-bit underlying width fails closed (skipped / rejected under --strict)
        hdr128 = cpp_dir / "wide128.hpp"
        hdr128.write_text("enum class TooWide : __int128 { A = 1 };\n", encoding="utf-8")
        probe128 = run_cmd(
            ["clang++", "-x", "c++", "-std=c++20", "-fsyntax-only", str(hdr128)],
            check=False,
        )
        if probe128.returncode == 0:
            rep128 = base / "rep128.json"
            res128 = run_kbind(
                [
                    "--header", str(hdr128),
                    "--name", "wide128",
                    "--out-dir", str(base / "pkg128"),
                    "--report", str(rep128),
                    "--strict",
                ],
                check=False,
            )
            assert res128.returncode == 2, f"Expected --strict failure for 128-bit enum, got {res128.returncode}"
            r128_data = json.loads(rep128.read_text(encoding="utf-8"))
            assert any("TooWide" in item["cpp_signature"] for item in r128_data["skipped"]), r128_data


def test_r4_008_bool_underlying_enum() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r4_008_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "bool_enum.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace be {
enum class BoolInverted : bool {
    On = true,
    Off = false,
};

enum class BoolNormal : bool {
    Off = false,
    On = true,
};

enum class BoolImplicit : bool {
    ZeroVal,
    OneVal,
};

BoolInverted make_on();
BoolInverted make_off();
bool is_true_inv(BoolInverted v);
BoolInverted echo_inv(BoolInverted v);
BoolNormal echo_norm(BoolNormal v);
BoolImplicit echo_imp(BoolImplicit v);
bool is_true_imp(BoolImplicit v);
} // namespace be
""",
            encoding="utf-8",
        )
        (cpp_dir / "bool_enum.cpp").write_text(
            """#include "bool_enum.hpp"
namespace be {
BoolInverted make_on() { return BoolInverted::On; }
BoolInverted make_off() { return BoolInverted::Off; }
bool is_true_inv(BoolInverted v) { return static_cast<bool>(v); }
BoolInverted echo_inv(BoolInverted v) { return v; }
BoolNormal echo_norm(BoolNormal v) { return v; }
BoolImplicit echo_imp(BoolImplicit v) { return v; }
bool is_true_imp(BoolImplicit v) { return static_cast<bool>(v); }
} // namespace be
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "bool_enum.hpp"),
            "--name", "bool_enum",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "bool_enum.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        (pkg_dir / "src" / "bool_enum.test.kova").write_text(
            """import std::testing

test "R4-008 bool-backed C++ enums preserve true=1 and false=0 regardless of declaration order" {
    testing::expect(BoolInverted.On.to_c_tag() == 1)
    testing::expect(BoolInverted.Off.to_c_tag() == 0)
    testing::expect(try make_on() == BoolInverted.On)
    testing::expect(try make_off() == BoolInverted.Off)
    testing::expect(try BoolInverted.On.is_true_inv())
    testing::expect(!(try BoolInverted.Off.is_true_inv()))
    testing::expect(try BoolInverted.On.echo_inv() == BoolInverted.On)
    testing::expect(try BoolInverted.Off.echo_inv() == BoolInverted.Off)

    testing::expect(BoolNormal.Off.to_c_tag() == 0)
    testing::expect(BoolNormal.On.to_c_tag() == 1)
    testing::expect(try BoolNormal.On.echo_norm() == BoolNormal.On)
    testing::expect(try BoolNormal.Off.echo_norm() == BoolNormal.Off)

    testing::expect(BoolImplicit.ZeroVal.to_c_tag() == 0)
    testing::expect(BoolImplicit.OneVal.to_c_tag() == 1)
    testing::expect(!(try BoolImplicit.ZeroVal.is_true_imp()))
    testing::expect(try BoolImplicit.OneVal.is_true_imp())
    testing::expect(try BoolImplicit.OneVal.echo_imp() == BoolImplicit.OneVal)

    let bad: BoolInverted!CppError = BoolInverted.from_c_tag(2)
    testing::expect(bad.error != null)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_r4_011_enum_aliases_canonical_roundtrip() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r4_011_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "alias_enum.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace ae {
enum class Status : int32_t {
    Ok = 0,
    Success = 0,
    Ready = 0,
    Err = 1,
    Failure = 1,
};

Status echo_status(Status s);
Status make_success();
Status make_failure();
Status make_unknown_status();
} // namespace ae
""",
            encoding="utf-8",
        )
        (cpp_dir / "alias_enum.cpp").write_text(
            """#include "alias_enum.hpp"
namespace ae {
Status echo_status(Status s) { return s; }
Status make_success() { return Status::Success; }
Status make_failure() { return Status::Failure; }
Status make_unknown_status() { return static_cast<Status>(42); }
} // namespace ae
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "alias_enum.hpp"),
            "--name", "alias_enum",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "alias_enum.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        (pkg_dir / "src" / "alias_enum.test.kova").write_text(
            """import std::testing

test "R4-011 C++ enum aliases share canonical variant equality and roundtrip consistently" {
    testing::expect(STATUS_SUCCESS == Status.Ok)
    testing::expect(STATUS_READY == STATUS_SUCCESS)
    testing::expect(STATUS_FAILURE == Status.Err)
    testing::expect(STATUS_SUCCESS != STATUS_FAILURE)

    testing::expect(try STATUS_SUCCESS.echo_status() == STATUS_SUCCESS)
    testing::expect(try STATUS_SUCCESS.echo_status() == Status.Ok)
    testing::expect(try make_success() == STATUS_SUCCESS)
    testing::expect(try make_success() == Status.Ok)
    testing::expect(try make_failure() == STATUS_FAILURE)
    testing::expect(try make_failure() == Status.Err)

    let unk: Status!CppError = make_unknown_status()
    testing::expect(unk.error != null)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_r3_016_const_noexcept_method_dispatch() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r3_016_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        report_path = base / "report.json"
        cpp_dir.mkdir()

        (cpp_dir / "const_ne.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace cne {
class Dual {
public:
    Dual();
    ~Dual();
    int32_t read_or_mutate() const noexcept;
    int32_t read_or_mutate() noexcept;
    int32_t check_noexcept_true() const noexcept(true);
    int32_t lval_const_ref() const & noexcept;
    int32_t rval_only() && noexcept;
    int32_t vol_method() volatile const noexcept;
};
} // namespace cne
""",
            encoding="utf-8",
        )
        (cpp_dir / "const_ne.cpp").write_text(
            """#include "const_ne.hpp"
namespace cne {
Dual::Dual() = default;
Dual::~Dual() = default;
int32_t Dual::read_or_mutate() const noexcept { return 41; }
int32_t Dual::read_or_mutate() noexcept { return 7; }
int32_t Dual::check_noexcept_true() const noexcept(true) { return 42; }
int32_t Dual::lval_const_ref() const & noexcept { return 43; }
int32_t Dual::rval_only() && noexcept { return 99; }
int32_t Dual::vol_method() volatile const noexcept { return 88; }
} // namespace cne
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "const_ne.hpp"),
            "--name", "const_ne",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "const_ne.cpp"),
            "--report", str(report_path),
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        report = json.loads(report_path.read_text(encoding="utf-8"))
        skipped_sigs = [item["cpp_signature"] for item in report["skipped"]]
        assert any("rval_only" in s for s in skipped_sigs), skipped_sigs
        assert any("vol_method" in s for s in skipped_sigs), skipped_sigs

        kova_src = (pkg_dir / "src" / "const_ne.kova").read_text(encoding="utf-8")
        assert "pub fn (self: Dual).read_or_mutate()" in kova_src, kova_src
        assert "pub fn (self: mut Dual)->read_or_mutate_2()" in kova_src, kova_src
        assert "pub fn (self: Dual).check_noexcept_true()" in kova_src, kova_src
        assert "pub fn (self: Dual).lval_const_ref()" in kova_src, kova_src

        (pkg_dir / "src" / "const_ne.test.kova").write_text(
            """import std::testing

test "R3-016 const noexcept methods dispatch to const overload via immutable receiver" {
    let ro: Dual = try Dual.new()
    testing::expect(try ro.read_or_mutate() == 41)
    testing::expect(try ro.check_noexcept_true() == 42)
    testing::expect(try ro.lval_const_ref() == 43)

    var rw: Dual = try Dual.new()
    testing::expect(try rw.read_or_mutate() == 41)
    testing::expect(try rw->read_or_mutate_2() == 7)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_r4_009_const_ref_vs_rvalue_ref_overload_dispatch() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r4_009_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        report_path = base / "report.json"
        cpp_dir.mkdir()

        (cpp_dir / "rval_ov.hpp").write_text(
            """#pragma once
#include <cstdint>
#include <string>

namespace rv {
class Picker {
public:
    Picker();
    ~Picker();
    int32_t choose(const int &x) const noexcept;
    int32_t choose(int &&x) const noexcept;
    static int32_t schoose(const int &x) noexcept;
    static int32_t schoose(int &&x) noexcept;
};

int32_t pick_int(const int &x);
int32_t pick_int(int &&x);
int32_t pick_str(const std::string &s);
int32_t pick_str(std::string &&s);
} // namespace rv
""",
            encoding="utf-8",
        )
        (cpp_dir / "rval_ov.cpp").write_text(
            """#include "rval_ov.hpp"
namespace rv {
Picker::Picker() = default;
Picker::~Picker() = default;
int32_t Picker::choose(const int &x) const noexcept { return 31 + x; }
int32_t Picker::choose(int &&x) const noexcept { return 62 + x; }
int32_t Picker::schoose(const int &x) noexcept { return 41 + x; }
int32_t Picker::schoose(int &&x) noexcept { return 82 + x; }

int32_t pick_int(const int &x) { return 11 + x; }
int32_t pick_int(int &&x) { return 22 + x; }
int32_t pick_str(const std::string &s) { return 100 + static_cast<int32_t>(s.size()); }
int32_t pick_str(std::string &&s) { return 200 + static_cast<int32_t>(s.size()); }
} // namespace rv
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "rval_ov.hpp"),
            "--name", "rval_ov",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "rval_ov.cpp"),
            "--report", str(report_path),
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        report = json.loads(report_path.read_text(encoding="utf-8"))
        assert report["summary"]["skipped_count"] == 4, report
        for item in report["skipped"]:
            assert "&&" in item["cpp_signature"] or "rvalue" in item["reason"], item

        # --strict without --ignore-skipped must fail because of skipped && overloads
        strict_fail = run_kbind(common_args + ["--strict"], check=False)
        assert strict_fail.returncode == 2, strict_fail.returncode

        (pkg_dir / "src" / "rval_ov.test.kova").write_text(
            """import std::testing

test "R4-009 const T& overloads dispatch faithfully and never call skipped T&& overloads" {
    testing::expect(try pick_int(5) == 16)
    testing::expect(try pick_str("hi") == 102)

    let p: Picker = try Picker.new()
    testing::expect(try p.choose(5) == 36)
    testing::expect(try Picker.schoose(5) == 46)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_r3_018_retaining_ctor_policy() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r3_018_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        report_path = base / "report.json"
        cpp_dir.mkdir()

        # Header mixing potentially-retaining borrowed ctor args with safe by-value ctor
        (cpp_dir / "ctors.hpp").write_text(
            """#pragma once
#include <cstdint>
#include <string>
#include <string_view>

namespace ct {
class BadSv {
public:
    explicit BadSv(std::string_view sv);
    ~BadSv();
    size_t len() const;
private:
    std::string_view sv_;
};

class BadConstRef {
public:
    explicit BadConstRef(const std::string &s);
    ~BadConstRef();
    size_t len() const;
private:
    const std::string &ref_;
};

class BadIntRef {
public:
    explicit BadIntRef(const int32_t &x);
    ~BadIntRef();
    int32_t get() const;
private:
    const int32_t &x_;
};

class SafeOwned {
public:
    explicit SafeOwned(std::string s, int32_t n);
    ~SafeOwned();
    std::string get() const;
    int32_t num() const;
private:
    std::string s_;
    int32_t n_;
};
} // namespace ct
""",
            encoding="utf-8",
        )
        (cpp_dir / "ctors.cpp").write_text(
            """#include "ctors.hpp"
namespace ct {
BadSv::BadSv(std::string_view sv) : sv_(sv) {}
BadSv::~BadSv() = default;
size_t BadSv::len() const { return sv_.size(); }

BadConstRef::BadConstRef(const std::string &s) : ref_(s) {}
BadConstRef::~BadConstRef() = default;
size_t BadConstRef::len() const { return ref_.size(); }

BadIntRef::BadIntRef(const int32_t &x) : x_(x) {}
BadIntRef::~BadIntRef() = default;
int32_t BadIntRef::get() const { return x_; }

SafeOwned::SafeOwned(std::string s, int32_t n) : s_(std::move(s)), n_(n) {}
SafeOwned::~SafeOwned() = default;
std::string SafeOwned::get() const { return s_; }
int32_t SafeOwned::num() const { return n_; }
} // namespace ct
""",
            encoding="utf-8",
        )

        # Default policy MUST reject all 3 borrowed constructors and fail --strict
        strict_res = run_kbind(
            [
                "--header", str(cpp_dir / "ctors.hpp"),
                "--name", "ctors",
                "--out-dir", str(pkg_dir),
                "--cpp-src", str(cpp_dir / "ctors.cpp"),
                "--report", str(report_path),
                "--strict",
            ],
            check=False,
        )
        assert strict_res.returncode == 2, f"Expected --strict exit 2 for borrowed ctor args: {strict_res.stderr}"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        skipped_ctors = [item for item in report["skipped"] if item["kind"] == "constructor"]
        assert len(skipped_ctors) == 3, skipped_ctors
        mapped_ctors = [item["kova_name"] for item in report["mapped"] if item["kind"] == "constructor"]
        assert mapped_ctors == ["SafeOwned.new"], mapped_ctors

        # Verify SafeOwned builds and runs cleanly without constructing any retaining class
        run_kbind([
            "--header", str(cpp_dir / "ctors.hpp"),
            "--name", "ctors",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "ctors.cpp"),
            "--build",
        ])
        run_kbind([
            "--header", str(cpp_dir / "ctors.hpp"),
            "--name", "ctors",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "ctors.cpp"),
            "--build", "--sanitize",
        ])
        (pkg_dir / "src" / "ctors.test.kova").write_text(
            """import std::testing

test "R3-018 safe by-value owning constructor works while borrowed constructors are rejected" {
    let s: SafeOwned = try SafeOwned.new("owned-copy", 7)
    testing::expect(try s.get() == "owned-copy")
    testing::expect(try s.num() == 7)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)

        # Explicit opt-in --allow-borrowed-ctor-args on a genuinely non-retaining (copying) constructor
        pkg_opt = base / "pkg_opt"
        (cpp_dir / "copy_ctor.hpp").write_text(
            """#pragma once
#include <string>
#include <string_view>

namespace cc {
class CopyingBox {
public:
    explicit CopyingBox(const std::string &s);
    explicit CopyingBox(std::string_view sv, int32_t tag);
    ~CopyingBox();
    std::string value() const;
private:
    std::string owned_;
};
} // namespace cc
""",
            encoding="utf-8",
        )
        (cpp_dir / "copy_ctor.cpp").write_text(
            """#include "copy_ctor.hpp"
namespace cc {
CopyingBox::CopyingBox(const std::string &s) : owned_(s) {}
CopyingBox::CopyingBox(std::string_view sv, int32_t tag) : owned_(std::string(sv) + ":" + std::to_string(tag)) {}
CopyingBox::~CopyingBox() = default;
std::string CopyingBox::value() const { return owned_; }
} // namespace cc
""",
            encoding="utf-8",
        )

        # Without opt-in -> --strict fails
        no_opt = run_kbind(
            [
                "--header", str(cpp_dir / "copy_ctor.hpp"),
                "--name", "copy_ctor",
                "--out-dir", str(pkg_opt),
                "--cpp-src", str(cpp_dir / "copy_ctor.cpp"),
                "--strict",
            ],
            check=False,
        )
        assert no_opt.returncode == 2

        # With explicit opt-in -> cache invalidates, --strict passes, and ASan/UBSan tests pass
        opt_args = [
            "--header", str(cpp_dir / "copy_ctor.hpp"),
            "--name", "copy_ctor",
            "--out-dir", str(pkg_opt),
            "--cpp-src", str(cpp_dir / "copy_ctor.cpp"),
            "--allow-borrowed-ctor-args",
            "--strict",
            "--build",
        ]
        r_opt = run_kbind(opt_args)
        assert "parsed copy_ctor.hpp" in r_opt.stdout, r_opt.stdout
        run_kbind(opt_args + ["--sanitize"])
        (pkg_opt / "src" / "copy_ctor.test.kova").write_text(
            """import std::testing

test "R3-018 explicit --allow-borrowed-ctor-args maps verified non-retaining constructors" {
    let b1: CopyingBox = try CopyingBox.new("hello")
    testing::expect(try b1.value() == "hello")
    let b2: CopyingBox = try CopyingBox.new_2("view", 9)
    testing::expect(try b2.value() == "view:9")
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_opt, sanitize=True, release=True)


def test_r3_020_mut_ref_aliasing_semantics() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r3_020_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "alias_ref.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace al {
enum class Step : int32_t {
    A = 1,
    B = 2,
    C = 3,
};

int32_t add_two_i32(int32_t &a, int32_t &b);
int64_t add_two_i64(int64_t &a, int64_t &b);
int32_t bump_two_enums(Step &a, Step &b);
} // namespace al
""",
            encoding="utf-8",
        )
        (cpp_dir / "alias_ref.cpp").write_text(
            """#include "alias_ref.hpp"
namespace al {
int32_t add_two_i32(int32_t &a, int32_t &b) {
    a += 1;
    b += 2;
    return a + b;
}
int64_t add_two_i64(int64_t &a, int64_t &b) {
    a += 1;
    b += 1;
    return a + b;
}
int32_t bump_two_enums(Step &a, Step &b) {
    a = Step::B;
    b = Step::C;
    return static_cast<int32_t>(a) + static_cast<int32_t>(b);
}
} // namespace al
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "alias_ref.hpp"),
            "--name", "alias_ref",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "alias_ref.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        # Direct C++ vs C ABI differential test for aliased and non-aliased T&
        harness = base / "alias_harness.cpp"
        harness_bin = base / "alias_harness"
        harness.write_text(
            """#include "alias_ref.hpp"
#include "alias_ref_cpp_bridge.h"
#include <cstring>
#include <iostream>

int main() {
    // 1. Compatible int32_t& with SAME address: bridge must match direct C++
    int32_t d_i32 = 1;
    int32_t d_ret32 = al::add_two_i32(d_i32, d_i32);
    int32_t b_i32 = 1;
    int32_t b_ret32 = 0;
    uint8_t *err = nullptr;
    int32_t rc = alias_ref_cpp_fn_add_two_i32(&b_i32, &b_i32, &b_ret32, &err);
    if (rc != 0 || err != nullptr || b_ret32 != d_ret32 || b_i32 != d_i32) {
        std::cerr << "i32 alias mismatch: direct=(" << d_ret32 << "," << d_i32
                  << ") bridge=(" << b_ret32 << "," << b_i32 << ") rc=" << rc << "\\n";
        return 1;
    }

    // 2. Compatible int64_t& with SAME address: bridge must observe 6 and final x=3
    int64_t d_i64 = 1;
    int64_t d_ret64 = al::add_two_i64(d_i64, d_i64);
    int64_t b_i64 = 1;
    int64_t b_ret64 = 0;
    rc = alias_ref_cpp_fn_add_two_i64(&b_i64, &b_i64, &b_ret64, &err);
    if (rc != 0 || err != nullptr || b_ret64 != d_ret64 || b_i64 != d_i64 || b_ret64 != 6 || b_i64 != 3) {
        std::cerr << "i64 alias mismatch: direct=(" << d_ret64 << "," << d_i64
                  << ") bridge=(" << b_ret64 << "," << b_i64 << ") rc=" << rc << "\\n";
        return 2;
    }

    // 3. Distinct addresses for int32_t& and Step& succeed
    int32_t x1 = 10, x2 = 20, out_sum = 0;
    rc = alias_ref_cpp_fn_add_two_i32(&x1, &x2, &out_sum, &err);
    if (rc != 0 || x1 != 11 || x2 != 22 || out_sum != 33) {
        std::cerr << "distinct i32 mismatch\\n";
        return 3;
    }

    int32_t e1 = 1, e2 = 1, e_sum = 0;
    rc = alias_ref_cpp_fn_bump_two_enums(&e1, &e2, &e_sum, &err);
    if (rc != 0 || e1 != 2 || e2 != 3 || e_sum != 5) {
        std::cerr << "distinct enum mismatch\\n";
        return 4;
    }

    // 4. Buffered Enum& with SAME address MUST fail closed (rc != 0)
    int32_t e_same = 1;
    e_sum = 0;
    err = nullptr;
    rc = alias_ref_cpp_fn_bump_two_enums(&e_same, &e_same, &e_sum, &err);
    if (rc == 0 || !err || std::strstr(reinterpret_cast<const char *>(err), "aliased") == nullptr) {
        std::cerr << "expected aliased buffered enum ref rejection, rc=" << rc << "\\n";
        return 5;
    }
    alias_ref_cpp_free_buf(err);
    if (e_same != 1) {
        std::cerr << "rejected aliased enum call mutated caller slot\\n";
        return 6;
    }
    return 0;
}
""",
            encoding="utf-8",
        )
        run_cmd([
            "clang++", "-std=c++20",
            "-I", str(cpp_dir),
            "-I", str(pkg_dir / "cpp_gen"),
            str(harness),
            str(pkg_dir / "lib" / "libalias_ref_cpp_bridge.a"),
            "-o", str(harness_bin),
        ])
        run_cmd([str(harness_bin)])

        (pkg_dir / "src" / "alias_ref.test.kova").write_text(
            """import std::testing

test "R3-020 safe Kova distinct mutable ref calls work cleanly" {
    var a: i32 = 10
    var b: i32 = 20
    testing::expect(try add_two_i32(mut a, mut b) == 33)
    testing::expect(a == 11 && b == 22)

    var s1: Step = Step.A
    var s2: Step = Step.A
    testing::expect(try s1->bump_two_enums(mut s2) == 5)
    testing::expect(s1 == Step.B && s2 == Step.C)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_r3_021_return_string_view() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r3_021_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "sv_ret.hpp").write_text(
            """#pragma once
#include <string>
#include <string_view>

namespace svr {
class ViewBox {
public:
    explicit ViewBox(std::string data);
    ~ViewBox();
    std::string_view view() const;
    const std::string_view &cached_view() const;
private:
    std::string data_;
    std::string_view cached_;
};

std::string_view empty_view();
std::string_view nul_view();
std::string_view unicode_view();
} // namespace svr
""",
            encoding="utf-8",
        )
        (cpp_dir / "sv_ret.cpp").write_text(
            """#include "sv_ret.hpp"
namespace svr {
ViewBox::ViewBox(std::string data) : data_(std::move(data)), cached_(data_) {}
ViewBox::~ViewBox() = default;
std::string_view ViewBox::view() const { return std::string_view(data_.data(), data_.size()); }
const std::string_view &ViewBox::cached_view() const { return cached_; }

std::string_view empty_view() { return std::string_view{}; }
std::string_view nul_view() { return std::string_view("x\\0y", 3); }
std::string_view unicode_view() { return std::string_view("caf\\xc3\\xa9 \\xf0\\x9f\\x9a\\x80"); }
} // namespace svr
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "sv_ret.hpp"),
            "--name", "sv_ret",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "sv_ret.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        (pkg_dir / "src" / "sv_ret.test.kova").write_text(
            """import std::testing

test "R3-021 returning std::string_view compiles and preserves empty, embedded NUL, and Unicode" {
    let e: String = try empty_view()
    testing::expect(e == "" && e.bytes().len() == 0)

    let n: String = try nul_view()
    let nb: []u8 = n.bytes()
    testing::expect(nb.len() == 3 && nb[0] == 120 && nb[1] == 0 && nb[2] == 121)

    let u: String = try unicode_view()
    testing::expect(u == "café 🚀")

    let box: ViewBox = try ViewBox.new(n)
    let bv: String = try box.view()
    let bcv: String = try box.cached_view()
    testing::expect(bv == n && bv.bytes().len() == 3)
    testing::expect(bcv == n && bcv.bytes().len() == 3)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_r3_022_throwing_destructor_rejected_and_guarded() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r3_022_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        report_path = base / "report.json"
        cpp_dir.mkdir()

        (cpp_dir / "dtors.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace dt {
class ThrowExplicit {
public:
    ThrowExplicit();
    ~ThrowExplicit() noexcept(false);
    int32_t val() const;
};

class ThrowMember {
public:
    ThrowMember();
    int32_t val() const;
private:
    ThrowExplicit inner_;
};

class ThrowCond {
public:
    ThrowCond();
    ~ThrowCond() noexcept(1 == 2);
    int32_t val() const;
};

class SafeClass {
public:
    explicit SafeClass(int32_t v);
    ~SafeClass() noexcept;
    int32_t val() const;
private:
    int32_t v_;
};
} // namespace dt
""",
            encoding="utf-8",
        )
        (cpp_dir / "dtors.cpp").write_text(
            """#include "dtors.hpp"
namespace dt {
ThrowExplicit::ThrowExplicit() = default;
ThrowExplicit::~ThrowExplicit() noexcept(false) {}
int32_t ThrowExplicit::val() const { return 1; }

ThrowMember::ThrowMember() = default;
int32_t ThrowMember::val() const { return 2; }

ThrowCond::ThrowCond() = default;
ThrowCond::~ThrowCond() noexcept(1 == 2) {}
int32_t ThrowCond::val() const { return 3; }

SafeClass::SafeClass(int32_t v) : v_(v) {}
SafeClass::~SafeClass() noexcept = default;
int32_t SafeClass::val() const { return v_; }
} // namespace dt
""",
            encoding="utf-8",
        )

        # --strict MUST reject all potentially-throwing destructor classes
        strict_res = run_kbind(
            [
                "--header", str(cpp_dir / "dtors.hpp"),
                "--name", "dtors",
                "--out-dir", str(pkg_dir),
                "--cpp-src", str(cpp_dir / "dtors.cpp"),
                "--report", str(report_path),
                "--strict",
            ],
            check=False,
        )
        assert strict_res.returncode == 2, f"Expected --strict exit 2 for throwing dtors: {strict_res.stderr}"

        report = json.loads(report_path.read_text(encoding="utf-8"))
        skipped_cls = {item["cpp_signature"]: item["reason"] for item in report["skipped"]}
        assert "class dt::ThrowExplicit" in skipped_cls, skipped_cls
        assert "class dt::ThrowMember" in skipped_cls, skipped_cls
        assert "class dt::ThrowCond" in skipped_cls, skipped_cls
        for sig in ("class dt::ThrowExplicit", "class dt::ThrowMember", "class dt::ThrowCond"):
            assert "noexcept" in skipped_cls[sig] or "throwing" in skipped_cls[sig], skipped_cls[sig]

        # Build safe bindings and verify defense-in-depth static_assert + try/catch/abort in _destroy
        run_kbind([
            "--header", str(cpp_dir / "dtors.hpp"),
            "--name", "dtors",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "dtors.cpp"),
            "--build",
        ])
        run_kbind([
            "--header", str(cpp_dir / "dtors.hpp"),
            "--name", "dtors",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "dtors.cpp"),
            "--build", "--sanitize",
        ])

        bridge_cpp = (pkg_dir / "cpp_gen" / "dtors_cpp_bridge.cpp").read_text(encoding="utf-8")
        assert "ThrowExplicit" not in bridge_cpp
        assert "ThrowMember" not in bridge_cpp
        assert "ThrowCond" not in bridge_cpp
        assert "std::is_nothrow_destructible<dt::SafeClass>::value" in bridge_cpp
        assert "std::abort();" in bridge_cpp

        (pkg_dir / "src" / "dtors.test.kova").write_text(
            """import std::testing

test "R3-022 noexcept destructor class works cleanly while throwing-dtor classes are excluded" {
    let s: SafeClass = try SafeClass.new(55)
    testing::expect(try s.val() == 55)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_r4_012_same_short_name_different_namespaces() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r4_012_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "ns_collide.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace ns1 {
enum class Kind : int32_t {
    Primary = 10,
};

class Item {
public:
    explicit Item(int32_t v);
    ~Item();
    int32_t get() const;
    Kind kind() const;
private:
    int32_t v_;
};
} // namespace ns1

namespace ns2 {
enum class Kind : int32_t {
    Primary = 20,
};

class Item {
public:
    explicit Item(int32_t v);
    ~Item();
    int32_t get() const;
    Kind kind() const;
private:
    int32_t v_;
};
} // namespace ns2
""",
            encoding="utf-8",
        )
        (cpp_dir / "ns_collide.cpp").write_text(
            """#include "ns_collide.hpp"
namespace ns1 {
Item::Item(int32_t v) : v_(v + 100) {}
Item::~Item() = default;
int32_t Item::get() const { return v_; }
Kind Item::kind() const { return Kind::Primary; }
} // namespace ns1

namespace ns2 {
Item::Item(int32_t v) : v_(v + 200) {}
Item::~Item() = default;
int32_t Item::get() const { return v_; }
Kind Item::kind() const { return Kind::Primary; }
} // namespace ns2
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "ns_collide.hpp"),
            "--name", "ns_collide",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "ns_collide.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        (pkg_dir / "src" / "ns_collide.test.kova").write_text(
            """import std::testing

test "R4-012 same short class and enum names in different namespaces compile, link, and run cleanly" {
    let i1: Ns1Item = try Ns1Item.new(5)
    let i2: Ns2Item = try Ns2Item.new(5)
    testing::expect(try i1.get() == 105)
    testing::expect(try i2.get() == 205)
    testing::expect(try i1.kind() == Ns1Kind.Primary && Ns1Kind.Primary.to_c_tag() == 10)
    testing::expect(try i2.kind() == Ns2Kind.Primary && Ns2Kind.Primary.to_c_tag() == 20)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_r4_013_source_param_name_hygiene() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r4_013_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()

        (cpp_dir / "hygiene.hpp").write_text(
            """#pragma once
#include <cstdint>
#include <string>

namespace hyg {
class HygienicBox {
public:
    explicit HygienicBox(int32_t out_handle, int32_t raw, int32_t err_ptr);
    ~HygienicBox();
    int32_t compute(int32_t self, int32_t out_val, int32_t c, int32_t type) const;
private:
    int32_t base_;
};

int32_t clash_prim(
    int32_t out_val,
    int32_t out_err,
    int32_t err_ptr,
    int32_t rc,
    int32_t raw,
    int32_t kbind_out_val
);
std::string clash_str(
    const std::string &out_ptr,
    const std::string &out_len,
    const std::string &kbind_rc
);
} // namespace hyg
""",
            encoding="utf-8",
        )
        (cpp_dir / "hygiene.cpp").write_text(
            """#include "hygiene.hpp"
namespace hyg {
HygienicBox::HygienicBox(int32_t out_handle, int32_t raw, int32_t err_ptr)
    : base_(out_handle + raw + err_ptr) {}
HygienicBox::~HygienicBox() = default;
int32_t HygienicBox::compute(int32_t self, int32_t out_val, int32_t c, int32_t type) const {
    return base_ + self + out_val + c + type;
}

int32_t clash_prim(
    int32_t out_val,
    int32_t out_err,
    int32_t err_ptr,
    int32_t rc,
    int32_t raw,
    int32_t kbind_out_val
) {
    return out_val + out_err + err_ptr + rc + raw + kbind_out_val;
}
std::string clash_str(
    const std::string &out_ptr,
    const std::string &out_len,
    const std::string &kbind_rc
) {
    return out_ptr + ":" + out_len + ":" + kbind_rc;
}
} // namespace hyg
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "hygiene.hpp"),
            "--name", "hygiene",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "hygiene.cpp"),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        (pkg_dir / "src" / "hygiene.test.kova").write_text(
            """import std::testing

test "R4-013 source parameters matching ABI and Kova synthetic names compile and run cleanly" {
    testing::expect(try clash_prim(1, 2, 3, 4, 5, 6) == 21)
    testing::expect(try clash_str("a", "b", "c") == "a:b:c")

    let b: HygienicBox = try HygienicBox.new(10, 20, 30)
    testing::expect(try b.compute(1, 2, 3, 4) == 70)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)


def test_r4_022_prebuilt_bridge_name_collision() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r4_022_") as td:
        base = Path(td)
        pre_dir = base / "prebuilt"
        src_dir = base / "src"
        pkg_cold = base / "pkg_cold"
        pkg_warm = base / "pkg_warm"
        pkg_ok = base / "pkg_ok"
        pre_dir.mkdir()
        src_dir.mkdir()

        hdr = src_dir / "dup_api.hpp"
        hdr.write_text("#pragma once\n#include <cstdint>\nint64_t prebuilt_val();\n", encoding="utf-8")

        pre_src = pre_dir / "pre.cpp"
        pre_obj = pre_dir / "pre.o"
        pre_lib = pre_dir / "libdup_cpp_bridge.a"
        pre_src.write_text('#include "dup_api.hpp"\nint64_t prebuilt_val() { return 777; }\n', encoding="utf-8")
        run_cmd(["clang++", "-std=c++20", "-O2", "-fPIC", "-I", str(src_dir), "-c", str(pre_src), "-o", str(pre_obj)])
        run_cmd(["libtool", "-static", "-D", "-o", str(pre_lib), str(pre_obj)])
        orig_pre_sha = sha256_file(pre_lib)

        # 1. Cold run with colliding prebuilt archive name MUST fail closed before writing
        cold_fail = run_kbind(
            [
                "--header", str(hdr),
                "--name", "dup",
                "--out-dir", str(pkg_cold),
                "--prebuilt-lib", str(pre_lib),
                "--build",
            ],
            check=False,
        )
        assert cold_fail.returncode == 2, f"Expected exit 2 on cold collision, got {cold_fail.returncode}"
        assert "collides with generated bridge archive" in cold_fail.stderr, cold_fail.stderr
        assert sha256_file(pre_lib) == orig_pre_sha

        # 2. Warm run: first build a valid bridge without colliding prebuilt, then attempt colliding prebuilt
        local_src = src_dir / "local_impl.cpp"
        local_src.write_text('#include "dup_api.hpp"\nint64_t prebuilt_val() { return 123; }\n', encoding="utf-8")
        run_kbind([
            "--header", str(hdr),
            "--name", "dup",
            "--out-dir", str(pkg_warm),
            "--cpp-src", str(local_src),
            "--build",
        ])
        good_bridge = pkg_warm / "lib" / "libdup_cpp_bridge.a"
        good_bridge_sha = sha256_file(good_bridge)

        warm_fail = run_kbind(
            [
                "--header", str(hdr),
                "--name", "dup",
                "--out-dir", str(pkg_warm),
                "--prebuilt-lib", str(pre_lib),
                "--build",
            ],
            check=False,
        )
        assert warm_fail.returncode == 2, f"Expected exit 2 on warm collision, got {warm_fail.returncode}"
        assert "collides with generated bridge archive" in warm_fail.stderr, warm_fail.stderr
        assert sha256_file(good_bridge) == good_bridge_sha, "Existing bridge archive was overwritten!"
        assert sha256_file(pre_lib) == orig_pre_sha, "User prebuilt archive was modified!"

        # 3. Disambiguated via --prefix: cold AND warm produce identical libraries and run identically
        ok_args = [
            "--header", str(hdr),
            "--name", "dup",
            "--prefix", "dup_wrap",
            "--out-dir", str(pkg_ok),
            "--prebuilt-lib", str(pre_lib),
            "--build",
        ]
        main_code = """import std
import std::stdout

fn main(io: std::Io) !std::IoError {
    let v: i64!CppError = prebuilt_val()
    if v.error != null {
        try stdout::print("ERR\\n", io)
        return
    }
    try stdout::print("${v}\\n", io)
}
"""
        run_kbind(ok_args)
        bridge_cold_sha = sha256_file(pkg_ok / "lib" / "libdup_wrap_bridge.a")
        staged_cold_sha = sha256_file(pkg_ok / "lib" / "libdup_cpp_bridge.a")
        assert staged_cold_sha == orig_pre_sha
        assert build_and_run_kova_main(pkg_ok, main_code) == "777"

        r_warm = run_kbind(ok_args)
        assert "cached " in r_warm.stdout, r_warm.stdout
        assert sha256_file(pkg_ok / "lib" / "libdup_wrap_bridge.a") == bridge_cold_sha
        assert sha256_file(pkg_ok / "lib" / "libdup_cpp_bridge.a") == orig_pre_sha
        assert build_and_run_kova_main(pkg_ok, main_code) == "777"


def test_r4_023_rename_package_name_cleans_stale_kova() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r4_023_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        cpp_dir.mkdir()
        (pkg_dir / "src").mkdir(parents=True)

        (cpp_dir / "ren.hpp").write_text(
            "#pragma once\n#include <cstdint>\ninline int64_t ren_val() { return 88; }\n",
            encoding="utf-8",
        )

        # User-authored unrelated file in src/ must never be deleted or overwritten
        user_file = pkg_dir / "src" / "user_helper.kova"
        user_content = "pub fn helper_const() i64 {\n    return 55\n}\n"
        user_file.write_text(user_content, encoding="utf-8")

        (pkg_dir / "src" / "ren.test.kova").write_text(
            """import std::testing

test "R4-023 renamed package compiles without duplicate CppError and keeps user sources" {
    testing::expect(try ren_val() == 88)
    testing::expect(helper_const() == 55)
}
""",
            encoding="utf-8",
        )

        # 1. Generate as alpha
        run_kbind([
            "--header", str(cpp_dir / "ren.hpp"),
            "--name", "alpha",
            "--out-dir", str(pkg_dir),
            "--build",
        ])
        assert (pkg_dir / "src" / "alpha.kova").is_file()
        assert user_file.read_text(encoding="utf-8") == user_content
        run_kova_tests(pkg_dir, sanitize=False, release=False)

        # 2. Rename to beta -> stale alpha.kova MUST be removed; user_helper.kova untouched
        run_kbind([
            "--header", str(cpp_dir / "ren.hpp"),
            "--name", "beta",
            "--out-dir", str(pkg_dir),
            "--build",
        ])
        assert not (pkg_dir / "src" / "alpha.kova").exists(), "Stale alpha.kova was left behind!"
        assert (pkg_dir / "src" / "beta.kova").is_file()
        assert user_file.read_text(encoding="utf-8") == user_content
        run_kova_tests(pkg_dir, sanitize=False, release=False)

        # 3. Rename back to alpha -> stale beta.kova MUST be removed; user_helper.kova untouched
        run_kbind([
            "--header", str(cpp_dir / "ren.hpp"),
            "--name", "alpha",
            "--out-dir", str(pkg_dir),
            "--build",
        ])
        assert not (pkg_dir / "src" / "beta.kova").exists(), "Stale beta.kova was left behind!"
        assert (pkg_dir / "src" / "alpha.kova").is_file()
        assert user_file.read_text(encoding="utf-8") == user_content
        run_kova_tests(pkg_dir, sanitize=False, release=False)

        # 4. Negative check: targeting an existing unowned user file MUST fail closed without overwriting or deleting
        conflict = run_kbind(
            [
                "--header", str(cpp_dir / "ren.hpp"),
                "--name", "user_helper",
                "--out-dir", str(pkg_dir),
                "--build",
            ],
            check=False,
        )
        assert conflict.returncode == 2, f"Expected exit 2 on unowned file conflict, got {conflict.returncode}"
        assert "refusing to overwrite unowned" in conflict.stderr, conflict.stderr
        assert user_file.read_text(encoding="utf-8") == user_content
        assert (pkg_dir / "src" / "alpha.kova").is_file()


def test_r5_003_variadic_declarations_rejected() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r5_003_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        report_path = base / "report.json"
        cpp_dir.mkdir()

        (cpp_dir / "var_api.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace varapi {

int pick(int x);
int pick(int x, ...);
int pick_any(...);

class Picker {
public:
    explicit Picker(int base);
    Picker(int base, int extra, ...);
    ~Picker() noexcept = default;

    int pick(int x) const;
    int pick(int x, ...) const;
    static int static_pick(int x, ...);

private:
    int base_;
};

} // namespace varapi
""",
            encoding="utf-8",
        )
        (cpp_dir / "var_api.cpp").write_text(
            """#include "var_api.hpp"

namespace varapi {

int pick(int x) { return 11 + (x * 0); }
int pick(int x, ...) { (void)x; return 22; }
int pick_any(...) { return 33; }

Picker::Picker(int base) : base_(base) {}
Picker::Picker(int base, int extra, ...) : base_(base + extra + 1000) {}

int Picker::pick(int x) const { return base_ + 11 + (x * 0); }
int Picker::pick(int x, ...) const { (void)x; return base_ + 22; }
int Picker::static_pick(int x, ...) { (void)x; return 44; }

} // namespace varapi
""",
            encoding="utf-8",
        )

        # --strict MUST fail and report all variadic declarations as skipped
        strict_res = run_kbind(
            [
                "--header", str(cpp_dir / "var_api.hpp"),
                "--name", "var_api",
                "--out-dir", str(pkg_dir),
                "--cpp-src", str(cpp_dir / "var_api.cpp"),
                "--report", str(report_path),
                "--strict",
            ],
            check=False,
        )
        assert strict_res.returncode == 2, f"Expected --strict exit 2 for variadic decls: {strict_res.stderr}"

        report = json.loads(report_path.read_text(encoding="utf-8"))
        assert report["summary"]["skipped_count"] == 5, report
        for item in report["skipped"]:
            assert item["reason"] == "variadic C++ declaration unsupported", item
            assert "..." in item["cpp_signature"], item

        mapped_names = [item["kova_name"] for item in report["mapped"]]
        assert mapped_names == ["Picker.new", "Picker.pick", "pick"], mapped_names

        # --strict with --ignore-skipped "..." passes cleanly
        strict_ign = run_kbind([
            "--header", str(cpp_dir / "var_api.hpp"),
            "--name", "var_api",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "var_api.cpp"),
            "--strict",
            "--ignore-skipped", "...",
        ])
        assert strict_ign.returncode == 0

        # Non-strict build compiles and links ONLY the fixed overloads
        build_args = [
            "--header", str(cpp_dir / "var_api.hpp"),
            "--name", "var_api",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "var_api.cpp"),
            "--build",
        ]
        run_kbind(build_args)
        run_kbind(build_args + ["--sanitize"])

        kova_src = (pkg_dir / "src" / "var_api.kova").read_text(encoding="utf-8")
        assert "pick_2" not in kova_src, kova_src
        assert "new_2" not in kova_src, kova_src
        assert "pick_any" not in kova_src, kova_src
        assert "static_pick" not in kova_src, kova_src

        (pkg_dir / "src" / "var_api.test.kova").write_text(
            """import std::testing

test "R5-003 fixed sibling overloads work cleanly while variadic overloads are skipped" {
    testing::expect(try pick(5) == 11)
    let p: Picker = try Picker.new(100)
    testing::expect(try p.pick(5) == 111)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)
        if KPROVE.is_file():
            run_cmd([str(KPROVE), "--audit-callers", str(pkg_dir / "src" / "var_api.kova")])


def test_r5_010_synthetic_name_collision_reservation() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r5_010_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        report_path = base / "report.json"
        cpp_dir.mkdir()

        (cpp_dir / "synth_collide.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace scol {

enum class Direction : int32_t {
    North = 1,
    South = 2,
    East = 3,
};

class Resource {
public:
    explicit Resource(int32_t id);
    Resource(int32_t id, int32_t extra);
    ~Resource() noexcept;

    int32_t destroy();
    int32_t cleanup();
    int32_t New() const;
    int32_t raw() const;

private:
    int32_t id_;
};

class Fn {
public:
    Fn();
    ~Fn() noexcept = default;
    int32_t ping() const;
};

int32_t to_c_tag(Direction d);
int32_t from_c_tag(Direction d);
int32_t take_cpp_err(int32_t x);
int32_t match(int32_t x);
int32_t ping();
int64_t dtor_count();

} // namespace scol
""",
            encoding="utf-8",
        )
        (cpp_dir / "synth_collide.cpp").write_text(
            """#include "synth_collide.hpp"

namespace scol {

static int64_t g_dtors = 0;

Resource::Resource(int32_t id) : id_(id) {}
Resource::Resource(int32_t id, int32_t extra) : id_(id + extra) {}
Resource::~Resource() noexcept { ++g_dtors; }

int32_t Resource::destroy() { return id_ * 10; }
int32_t Resource::cleanup() { return id_ + 5; }
int32_t Resource::New() const { return id_ + 1; }
int32_t Resource::raw() const { return id_ + 2; }

Fn::Fn() = default;
int32_t Fn::ping() const { return 101; }

int32_t to_c_tag(Direction d) { return static_cast<int32_t>(d) * 100; }
int32_t from_c_tag(Direction d) { return static_cast<int32_t>(d) * 1000; }
int32_t take_cpp_err(int32_t x) { return x + 10; }
int32_t match(int32_t x) { return x * 2; }
int32_t ping() { return 202; }
int64_t dtor_count() { return g_dtors; }

} // namespace scol
""",
            encoding="utf-8",
        )

        common_args = [
            "--header", str(cpp_dir / "synth_collide.hpp"),
            "--name", "synth_collide",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "synth_collide.cpp"),
            "--report", str(report_path),
            "--strict",
            "--build",
        ]
        run_kbind(common_args)
        run_kbind(common_args + ["--sanitize"])

        report = json.loads(report_path.read_text(encoding="utf-8"))
        assert report["summary"]["skipped_count"] == 0, report

        # Verify synthetic destructor C symbol is distinct from user method `destroy()` C symbol
        c_header = (pkg_dir / "c.h").read_text(encoding="utf-8")
        assert "void synth_collide_cpp_resource_destroy(" in c_header, c_header
        assert "int32_t synth_collide_cpp_resource_m_destroy(" in c_header, c_header

        (pkg_dir / "src" / "synth_collide.test.kova").write_text(
            """import std::testing

//@ effects c
#c(thread_bound)
fn exercise_resource() i32!CppError {
    var r: Resource = try Resource.new(7)
    let d: i32 = try r->destroy()
    let cl: i32 = try r->cpp_cleanup()
    let nw: i32 = try r.cpp_new()
    let rw: i32 = try r.cpp_raw()
    return d + cl + nw + rw
}

test "R5-010 user destroy, cleanup, new, raw, enum to_c_tag/from_c_tag, and RAII destructor all coexist cleanly" {
    let before: i64 = try dtor_count()
    let total: i32 = try exercise_resource()
    // destroy() = 70, cleanup() = 12, New() = 8, raw() = 9 -> 99
    testing::expect(total == 99)
    // Leaving exercise_resource() must have invoked the real C++ RAII ~Resource() destructor
    testing::expect(try dtor_count() == before + 1)

    // Second constructor overload still works cleanly
    var r2: Resource = try Resource.new_2(3, 4)
    testing::expect(try r2->destroy() == 70)

    // Synthetic enum tag helpers AND colliding user free functions both work
    testing::expect(Direction.South.to_c_tag() == 2)
    testing::expect(try Direction.from_c_tag(3) == Direction.East)
    testing::expect(try Direction.South.cpp_to_c_tag() == 200)
    testing::expect(try Direction.East.cpp_from_c_tag() == 3000)

    // Module-level synthetic helper & keyword collisions disambiguated cleanly
    testing::expect(try cpp_take_cpp_err(9) == 19)
    testing::expect(try cpp_match(4) == 8)

    // Class `Fn::ping` and free `ping()` have non-colliding C ABI symbols
    let f: Fn = try Fn.new()
    testing::expect(try f.ping() == 101)
    testing::expect(try ping() == 202)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)
        if KPROVE.is_file():
            run_cmd([str(KPROVE), "--audit-callers", str(pkg_dir / "src" / "synth_collide.kova")])


def test_r5_011_deleted_declarations_and_abstract_classes() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_r5_011_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_dir = base / "pkg"
        report_path = base / "report.json"
        cpp_dir.mkdir()

        (cpp_dir / "del_abs.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace delabs {

class Sensor {
public:
    explicit Sensor(int32_t base);
    Sensor(double) = delete;
    ~Sensor() noexcept = default;

    int32_t level() const;
    int32_t level(int32_t) const = delete;
    static int32_t calibrate(int32_t) = delete;

private:
    int32_t base_;
};

int32_t free_ok(int32_t x);
int32_t free_deleted(int32_t x) = delete;

class AbstractOp {
public:
    AbstractOp();
    virtual ~AbstractOp() noexcept = default;
    virtual int32_t eval() const = 0;
    static int32_t base_version();
};

class StillAbstractOp : public AbstractOp {
public:
    StillAbstractOp();
    int32_t extra() const;
};

class ConcreteOp : public AbstractOp {
public:
    explicit ConcreteOp(int32_t v);
    int32_t eval() const override;

private:
    int32_t v_;
};

} // namespace delabs
""",
            encoding="utf-8",
        )
        (cpp_dir / "del_abs.cpp").write_text(
            """#include "del_abs.hpp"

namespace delabs {

Sensor::Sensor(int32_t base) : base_(base) {}
int32_t Sensor::level() const { return base_; }

int32_t free_ok(int32_t x) { return x * 3; }

AbstractOp::AbstractOp() = default;
int32_t AbstractOp::base_version() { return 77; }

StillAbstractOp::StillAbstractOp() = default;
int32_t StillAbstractOp::extra() const { return 5; }

ConcreteOp::ConcreteOp(int32_t v) : v_(v) {}
int32_t ConcreteOp::eval() const { return v_ * 3; }

} // namespace delabs
""",
            encoding="utf-8",
        )

        # --strict MUST report all deleted declarations and abstract class constructors
        strict_res = run_kbind(
            [
                "--header", str(cpp_dir / "del_abs.hpp"),
                "--name", "del_abs",
                "--out-dir", str(pkg_dir),
                "--cpp-src", str(cpp_dir / "del_abs.cpp"),
                "--report", str(report_path),
                "--strict",
            ],
            check=False,
        )
        assert strict_res.returncode == 2, f"Expected --strict exit 2: {strict_res.stderr}"

        report = json.loads(report_path.read_text(encoding="utf-8"))
        skipped = {item["cpp_signature"]: item["reason"] for item in report["skipped"]}
        assert any("Sensor(double)" in s and r == "deleted declaration" for s, r in skipped.items()), skipped
        assert any("Sensor::level(int32_t)" in s and r == "deleted declaration" for s, r in skipped.items()), skipped
        assert any("Sensor::calibrate" in s and r == "deleted declaration" for s, r in skipped.items()), skipped
        assert any("free_deleted" in s and r == "deleted declaration" for s, r in skipped.items()), skipped
        assert any("AbstractOp()" in s and "abstract" in r for s, r in skipped.items()), skipped
        assert any("StillAbstractOp()" in s and "abstract" in r for s, r in skipped.items()), skipped
        assert len(skipped) == 6, skipped

        # Non-strict build MUST compile, link, and pass Kova check/test cleanly
        build_args = [
            "--header", str(cpp_dir / "del_abs.hpp"),
            "--name", "del_abs",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(cpp_dir / "del_abs.cpp"),
            "--build",
        ]
        run_kbind(build_args)
        run_kbind(build_args + ["--sanitize"])

        bridge_cpp = (pkg_dir / "cpp_gen" / "del_abs_cpp_bridge.cpp").read_text(encoding="utf-8")
        assert "new delabs::AbstractOp(" not in bridge_cpp, bridge_cpp
        assert "new delabs::StillAbstractOp(" not in bridge_cpp, bridge_cpp
        assert "free_deleted" not in bridge_cpp, bridge_cpp
        assert "calibrate" not in bridge_cpp, bridge_cpp

        (pkg_dir / "src" / "del_abs.test.kova").write_text(
            """import std::testing

test "R5-011 deleted overloads and abstract constructors are skipped while concrete siblings work" {
    let s: Sensor = try Sensor.new(42)
    testing::expect(try s.level() == 42)
    testing::expect(try free_ok(5) == 15)

    // Non-instantiating static method on abstract base still works
    testing::expect(try AbstractOp.base_version() == 77)

    // Concrete subclass of abstract base instantiates and dispatches cleanly
    let op: ConcreteOp = try ConcreteOp.new(14)
    testing::expect(try op.eval() == 42)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_dir, sanitize=True, release=True)
        if KPROVE.is_file():
            run_cmd([str(KPROVE), "--audit-callers", str(pkg_dir / "src" / "del_abs.kova")])


def test_a2_linkage_spec_extern_c() -> None:
    with tempfile.TemporaryDirectory(prefix="kbind_a2_extc_") as td:
        base = Path(td)
        cpp_dir = base / "cpp"
        pkg_ok = base / "pkg_ok"
        pkg_bad = base / "pkg_bad"
        report_ok_path = base / "report_ok.json"
        report_bad_path = base / "report_bad.json"
        cpp_dir.mkdir()

        # 1. Valid header mixing extern "C" block, single extern "C", namespaced extern "C"/"C++", and normal C++
        (cpp_dir / "extc_ok.hpp").write_text(
            """#pragma once
#include <cstdint>

extern "C" {
enum ExternFlag {
    FlagOff = 0,
    FlagOn = 1,
};

int32_t c_count(int32_t x);
int32_t c_flag_val(ExternFlag f);
}

extern "C" int32_t c_single(int32_t x);

namespace extns {
extern "C" {
int32_t ns_c_add(int32_t a, int32_t b);
}
extern "C++" {
int32_t ns_cpp_mul(int32_t a, int32_t b);
}
} // namespace extns

int32_t cpp_total(int32_t x);
""",
            encoding="utf-8",
        )
        (cpp_dir / "extc_ok.cpp").write_text(
            """#include "extc_ok.hpp"

extern "C" {
int32_t c_count(int32_t x) { return x + 10; }
int32_t c_flag_val(ExternFlag f) { return (f == FlagOn) ? 100 : 0; }
}

extern "C" int32_t c_single(int32_t x) { return x + 20; }

namespace extns {
extern "C" int32_t ns_c_add(int32_t a, int32_t b) { return a + b; }
int32_t ns_cpp_mul(int32_t a, int32_t b) { return a * b; }
} // namespace extns

int32_t cpp_total(int32_t x) { return x * 5; }
""",
            encoding="utf-8",
        )

        ok_args = [
            "--header", str(cpp_dir / "extc_ok.hpp"),
            "--name", "extc_ok",
            "--out-dir", str(pkg_ok),
            "--cpp-src", str(cpp_dir / "extc_ok.cpp"),
            "--report", str(report_ok_path),
            "--strict",
            "--build",
        ]
        run_kbind(ok_args)
        run_kbind(ok_args + ["--sanitize"])

        report_ok = json.loads(report_ok_path.read_text(encoding="utf-8"))
        assert report_ok["summary"]["skipped_count"] == 0, report_ok
        mapped_ok = [item["kova_name"] for item in report_ok["mapped"]]
        assert mapped_ok == [
            "ExternFlag",
            "c_count",
            "ExternFlag.c_flag_val",
            "c_single",
            "ns_c_add",
            "ns_cpp_mul",
            "cpp_total",
        ], mapped_ok

        (pkg_ok / "src" / "extc_ok.test.kova").write_text(
            """import std::testing

test "A2 LinkageSpecDecl extern C and C++ declarations both map and execute accurately" {
    testing::expect(try c_count(5) == 15)
    testing::expect(try ExternFlag.FlagOff.c_flag_val() == 0)
    testing::expect(try ExternFlag.FlagOn.c_flag_val() == 100)
    testing::expect(try c_single(5) == 25)
    testing::expect(try ns_c_add(7, 8) == 15)
    testing::expect(try ns_cpp_mul(6, 7) == 42)
    testing::expect(try cpp_total(9) == 45)
}
""",
            encoding="utf-8",
        )
        run_kova_tests(pkg_ok, sanitize=True, release=True)
        if KPROVE.is_file():
            run_cmd([str(KPROVE), "--audit-callers", str(pkg_ok / "src" / "extc_ok.kova")])

        # 2. Unsupported declarations inside extern "C" MUST be caught and rejected by --strict
        (cpp_dir / "extc_bad.hpp").write_text(
            """#pragma once
#include <cstdint>

extern "C" {
int32_t c_good(int32_t x);
int32_t c_bad_ptr(int32_t *p);
int32_t c_bad_var(int32_t x, ...);
}
""",
            encoding="utf-8",
        )
        bad_strict = run_kbind(
            [
                "--header", str(cpp_dir / "extc_bad.hpp"),
                "--name", "extc_bad",
                "--out-dir", str(pkg_bad),
                "--report", str(report_bad_path),
                "--strict",
            ],
            check=False,
        )
        assert bad_strict.returncode == 2, f"Expected --strict exit 2 for unsupported extern C decls: {bad_strict.stderr}"
        report_bad = json.loads(report_bad_path.read_text(encoding="utf-8"))
        skipped_bad = {item["cpp_signature"]: item["reason"] for item in report_bad["skipped"]}
        assert any("c_bad_ptr" in s and "pointer" in r for s, r in skipped_bad.items()), skipped_bad
        assert any("c_bad_var" in s and "variadic" in r for s, r in skipped_bad.items()), skipped_bad
        assert [item["kova_name"] for item in report_bad["mapped"]] == ["c_good"], report_bad


def test_objc_src_and_frameworks() -> None:
    if sys.platform != "darwin":
        return

    with tempfile.TemporaryDirectory(prefix="kbind_objc_fw_") as td:
        base = Path(td)
        src_dir = base / "src"
        inc_dir = base / "inc"
        pkg_dir = base / "pkg"
        src_dir.mkdir()
        inc_dir.mkdir()

        objc_cfg = inc_dir / "objc_cfg.h"
        objc_cfg.write_text("#pragma once\n#define OBJC_FACTOR 10\n", encoding="utf-8")

        (src_dir / "objc_api.hpp").write_text(
            """#pragma once
#include <cstdint>
#include <string>

namespace objc_bridge {
std::string format_ns_greeting(const std::string &who);
int64_t objc_scaled(int64_t x);
} // namespace objc_bridge
""",
            encoding="utf-8",
        )
        (src_dir / "objc_api.cpp").write_text(
            """#include "objc_api.hpp"
#include <cstdlib>

extern "C" {
char *kbind_objc_format_greeting(const char *who, size_t len);
int64_t kbind_objc_scale(int64_t x);
}

namespace objc_bridge {
std::string format_ns_greeting(const std::string &who) {
    char *raw = kbind_objc_format_greeting(who.data(), who.size());
    std::string out(raw ? raw : "");
    std::free(raw);
    return out;
}
int64_t objc_scaled(int64_t x) {
    return kbind_objc_scale(x);
}
} // namespace objc_bridge
""",
            encoding="utf-8",
        )
        (src_dir / "objc_helper.m").write_text(
            """#import <Foundation/Foundation.h>
#import <objc_cfg.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#if !__has_feature(objc_arc)
#error "kbind must compile --objc-src with -fobjc-arc"
#endif

char *kbind_objc_format_greeting(const char *who, size_t len) {
    @autoreleasepool {
        NSString *name = [[NSString alloc] initWithBytes:who length:len encoding:NSUTF8StringEncoding];
        NSString *msg = [NSString stringWithFormat:@"Hello from Foundation ARC, %@!", name ?: @""];
        const char *utf8 = [msg UTF8String];
        return strdup(utf8 ? utf8 : "");
    }
}

int64_t kbind_objc_scale(int64_t x) {
    @autoreleasepool {
        NSNumber *num = @(x * (int64_t)OBJC_FACTOR);
        return [num longLongValue];
    }
}
""",
            encoding="utf-8",
        )

        # 1. Cold build with --objc-src and deduplicated --framework Foundation
        kbind_args = [
            "--header", str(src_dir / "objc_api.hpp"),
            "--name", "objc_api",
            "--out-dir", str(pkg_dir),
            "--include-dir", str(inc_dir),
            "--cpp-src", str(src_dir / "objc_api.cpp"),
            "--objc-src", str(src_dir / "objc_helper.m"),
            "--framework", "Foundation",
            "--framework", "Foundation",
            "--strict",
            "--build",
        ]
        r1 = run_kbind(kbind_args)
        assert "built " in r1.stdout, r1.stdout

        toml_text = (pkg_dir / "kova.toml").read_text(encoding="utf-8")
        assert 'frameworks = ["Foundation"]' in toml_text, f"Unexpected kova.toml:\n{toml_text}"

        # Verify ObjC symbols and .o/.d/.sha256 artifacts exist in static archive
        archive = pkg_dir / "lib" / "libobjc_api_cpp_bridge.a"
        nm_out = run_cmd(["nm", "-gU", str(archive)]).stdout
        assert "kbind_objc_format_greeting" in nm_out, nm_out
        assert "kbind_objc_scale" in nm_out, nm_out
        objc_objs = list((pkg_dir / "lib" / "obj").glob("objc_helper_*.o"))
        objc_deps = list((pkg_dir / "lib" / "obj").glob("objc_helper_*.d"))
        assert len(objc_objs) == 1 and len(objc_deps) == 1, (objc_objs, objc_deps)

        # 2. Warm rebuild (no edits) MUST hit both binding and static-lib SHA-256 caches
        r2 = run_kbind(kbind_args)
        assert "cached bindings" in r2.stdout, r2.stdout
        assert "cached " in r2.stdout and "libobjc_api_cpp_bridge.a" in r2.stdout, r2.stdout

        # 3. Editing #import <objc_cfg.h> MUST invalidate the .m object cache and rebuild
        objc_cfg.write_text("#pragma once\n#define OBJC_FACTOR 25\n", encoding="utf-8")
        r3 = run_kbind(kbind_args)
        assert "built " in r3.stdout, f"Expected rebuild after #import header change:\n{r3.stdout}"

        # 4. Also build sanitized archive for kova_proved test --sanitize
        run_kbind(kbind_args + ["--sanitize"])

        # 5. Adding --framework Metal MUST invalidate binding cache and update kova.toml
        r_fw = run_kbind(kbind_args + ["--framework", "Metal"])
        toml_fw = (pkg_dir / "kova.toml").read_text(encoding="utf-8")
        assert 'frameworks = ["Foundation", "Metal"]' in toml_fw, toml_fw
        assert "parsed " in r_fw.stdout, r_fw.stdout

        # Restore to Foundation-only and verify end-to-end execution with kova_proved
        run_kbind(kbind_args)
        kova_proved = require_kova_proved()
        (pkg_dir / "src" / "objc_api.test.kova").write_text(
            """import std::testing

test "kbind --objc-src + --framework Foundation executes ARC code cleanly" {
    let msg: String = try format_ns_greeting("M3 Max")
    testing::expect(msg == "Hello from Foundation ARC, M3 Max!")
    testing::expect(try objc_scaled(4) == 100)
}
""",
            encoding="utf-8",
        )
        run_cmd([str(kova_proved), "check"], cwd=pkg_dir, env=kova_env(pkg_dir, sanitize=False))
        run_cmd([str(kova_proved), "test"], cwd=pkg_dir, env=kova_env(pkg_dir, sanitize=False))
        run_cmd([str(kova_proved), "test", "--sanitize"], cwd=pkg_dir, env=kova_env(pkg_dir, sanitize=True))
        run_cmd([str(kova_proved), "test", "--release"], cwd=pkg_dir, env=kova_env(pkg_dir, sanitize=False))

        # 6. Unsafe framework names MUST be rejected with exit 2
        for bad_fw in ("-Wl,--evil", "../foo", "Metal.framework", "Foundation Core", "", "Core-Graphics"):
            bad_pkg = base / "bad_fw_pkg"
            res = run_kbind(
                [
                    "--header", str(src_dir / "objc_api.hpp"),
                    "--name", "objc_bad",
                    "--out-dir", str(bad_pkg),
                    f"--framework={bad_fw}",
                ],
                check=False,
            )
            assert res.returncode == 2, f"Expected exit 2 for unsafe framework {bad_fw!r}, got {res.returncode}"
            assert "invalid Apple framework name" in res.stderr, res.stderr
            assert not bad_pkg.exists(), f"Output dir should not be created on rejected framework {bad_fw!r}"
        # Separate-token leading-dash argument is also rejected before creating output
        res_sep = run_kbind(
            [
                "--header", str(src_dir / "objc_api.hpp"),
                "--name", "objc_bad",
                "--out-dir", str(base / "bad_fw_sep"),
                "--framework", "-Wl,--evil",
            ],
            check=False,
        )
        assert res_sep.returncode == 2 and not (base / "bad_fw_sep").exists(), res_sep.stderr

        # 7. Non-.m file passed to --objc-src MUST be rejected with exit 2
        bad_objc = run_kbind(
            [
                "--header", str(src_dir / "objc_api.hpp"),
                "--name", "objc_bad_ext",
                "--out-dir", str(base / "bad_objc_ext"),
                "--objc-src", str(src_dir / "objc_api.cpp"),
                "--build",
            ],
            check=False,
        )
        assert bad_objc.returncode == 2, f"Expected exit 2 for non-.m --objc-src: {bad_objc.stderr}"
        assert ".m" in bad_objc.stderr, bad_objc.stderr


def test_r1_05_macos_deployment_target_and_sdk_cache_key() -> None:
    if sys.platform != "darwin":
        return

    with tempfile.TemporaryDirectory(prefix="kbind_r1_05_") as td:
        base = Path(td)
        src_dir = base / "src"
        pkg_warm = base / "pkg_warm"
        pkg_clean_15 = base / "pkg_clean_15"
        pkg_clean_14 = base / "pkg_clean_14"
        src_dir.mkdir()

        (src_dir / "dep_tgt.hpp").write_text(
            """#pragma once
#include <cstdint>

namespace deptgt {
int32_t cpp_min_macos_ver();
int32_t objc_min_macos_ver();
} // namespace deptgt
""",
            encoding="utf-8",
        )
        (src_dir / "dep_tgt.cpp").write_text(
            """#include "dep_tgt.hpp"

extern "C" int32_t kbind_r105_objc_min_ver(void);

namespace deptgt {
int32_t cpp_min_macos_ver() {
    return static_cast<int32_t>(__ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__);
}
int32_t objc_min_macos_ver() {
    return kbind_r105_objc_min_ver();
}
} // namespace deptgt
""",
            encoding="utf-8",
        )
        (src_dir / "dep_tgt.m").write_text(
            """#import <Foundation/Foundation.h>
#include <stdint.h>

int32_t kbind_r105_objc_min_ver(void) {
    @autoreleasepool {
        NSNumber *n = @(__ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__);
        return [n intValue];
    }
}
""",
            encoding="utf-8",
        )

        def make_args(pkg_dir: Path) -> list[str]:
            return [
                "--header", str(src_dir / "dep_tgt.hpp"),
                "--name", "dep_tgt",
                "--out-dir", str(pkg_dir),
                "--cpp-src", str(src_dir / "dep_tgt.cpp"),
                "--objc-src", str(src_dir / "dep_tgt.m"),
                "--framework", "Foundation",
                "--strict",
                "--build",
            ]

        env_14 = os.environ.copy()
        env_14["MACOSX_DEPLOYMENT_TARGET"] = "14.0"
        env_15 = os.environ.copy()
        env_15["MACOSX_DEPLOYMENT_TARGET"] = "15.0"

        # 1. Cold build at MACOSX_DEPLOYMENT_TARGET=14.0
        r1 = run_kbind(make_args(pkg_warm), env=env_14)
        assert "built " in r1.stdout, r1.stdout
        obj_dir = pkg_warm / "lib" / "obj"
        all_objs = sorted(obj_dir.glob("*.o"))
        assert len(all_objs) == 3, f"Expected 3 objects (bridge cpp + user cpp + m), found {all_objs}"
        shas_14 = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in all_objs}

        # Verify warm hit at same deployment target 14.0
        r2 = run_kbind(make_args(pkg_warm), env=env_14)
        assert "cached bindings" in r2.stdout, r2.stdout
        assert "cached " in r2.stdout and "libdep_tgt_cpp_bridge.a" in r2.stdout, r2.stdout

        # Verify compiled archive at 14.0 returns 140000 for BOTH C++ and ObjC
        kova_proved = require_kova_proved()
        (pkg_warm / "src" / "dep_tgt.test.kova").write_text(
            """import std::testing

test "R1-05 deployment target 14.0" {
    testing::expect(try cpp_min_macos_ver() == 140000)
    testing::expect(try objc_min_macos_ver() == 140000)
}
""",
            encoding="utf-8",
        )
        run_cmd([str(kova_proved), "test", "--release"], cwd=pkg_warm, env=kova_env(pkg_warm, sanitize=False))

        # 2. Switch MACOSX_DEPLOYMENT_TARGET 14.0 -> 15.0 in SAME pkg_warm!
        #    MUST invalidate cache and recompile BOTH C++ and ObjC objects to match fresh 15.0 build.
        r3 = run_kbind(make_args(pkg_warm), env=env_15)
        assert "built " in r3.stdout, f"Expected rebuild when MACOSX_DEPLOYMENT_TARGET changed 14.0 -> 15.0:\n{r3.stdout}"
        shas_15 = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in all_objs}
        for name in shas_14:
            assert shas_15[name] != shas_14[name], f"Object {name} was NOT recompiled on deployment target change!"

        # Compare warm-rebuilt archive against a completely fresh 15.0 build
        run_kbind(make_args(pkg_clean_15), env=env_15)
        warm_a_sha15 = hashlib.sha256((pkg_warm / "lib" / "libdep_tgt_cpp_bridge.a").read_bytes()).hexdigest()
        clean_a_sha15 = hashlib.sha256((pkg_clean_15 / "lib" / "libdep_tgt_cpp_bridge.a").read_bytes()).hexdigest()
        assert warm_a_sha15 == clean_a_sha15, "Warm-invalidated 15.0 archive differs from fresh 15.0 archive!"

        # Verify runtime output at 15.0 returns 150000 for BOTH C++ and ObjC
        (pkg_warm / "src" / "dep_tgt.test.kova").write_text(
            """import std::testing

test "R1-05 deployment target 15.0" {
    testing::expect(try cpp_min_macos_ver() == 150000)
    testing::expect(try objc_min_macos_ver() == 150000)
}
""",
            encoding="utf-8",
        )
        run_cmd([str(kova_proved), "test", "--release"], cwd=pkg_warm, env=kova_env(pkg_warm, sanitize=False))

        # 3. Switch back 15.0 -> 14.0 -> MUST invalidate and match fresh 14.0 archive bit-for-bit!
        r4 = run_kbind(make_args(pkg_warm), env=env_14)
        assert "built " in r4.stdout, f"Expected rebuild when MACOSX_DEPLOYMENT_TARGET changed 15.0 -> 14.0:\n{r4.stdout}"
        run_kbind(make_args(pkg_clean_14), env=env_14)
        warm_a_sha14 = hashlib.sha256((pkg_warm / "lib" / "libdep_tgt_cpp_bridge.a").read_bytes()).hexdigest()
        clean_a_sha14 = hashlib.sha256((pkg_clean_14 / "lib" / "libdep_tgt_cpp_bridge.a").read_bytes()).hexdigest()
        assert warm_a_sha14 == clean_a_sha14, "Warm-invalidated 14.0 archive differs from fresh 14.0 archive!"


def test_r2_02_objc_categories_in_static_archive() -> None:
    if sys.platform != "darwin":
        return

    with tempfile.TemporaryDirectory(prefix="kbind_r2_02_") as td:
        base = Path(td)
        src_dir = base / "src"
        pkg_auto = base / "pkg_auto"
        pkg_flag = base / "pkg_flag"
        src_dir.mkdir()

        (src_dir / "cat_api.hpp").write_text(
            """#pragma once
#include <string>

namespace catbridge {
std::string apply_objc_category(const std::string &text);
} // namespace catbridge
""",
            encoding="utf-8",
        )
        (src_dir / "cat_api.cpp").write_text(
            """#include "cat_api.hpp"
#include <cstdlib>

extern "C" char *kbind_r202_run_category(const char *s, size_t len);
extern "C" int kbind_r202_dead_cpp_tu(void) { return 424242; }

namespace catbridge {
std::string apply_objc_category(const std::string &text) {
    char *raw = kbind_r202_run_category(text.data(), text.size());
    std::string out(raw ? raw : "");
    std::free(raw);
    return out;
}
} // namespace catbridge
""",
            encoding="utf-8",
        )
        # Separate .m TU defining ONLY an Objective-C category (zero referenced C symbols!)
        # plus an unreferenced dead C function to prove -dead_strip still strips dead code.
        (src_dir / "cat_ext.m").write_text(
            """#import <Foundation/Foundation.h>

@interface NSString (KbindR202Ext)
- (NSString *)kbind_r202_tag;
@end

@implementation NSString (KbindR202Ext)
- (NSString *)kbind_r202_tag {
    return [NSString stringWithFormat:@"KBIND_CAT<%@>", self];
}
@end

int kbind_r202_dead_in_cat_tu(void) { return 999888; }
""",
            encoding="utf-8",
        )
        (src_dir / "cat_caller.m").write_text(
            """#import <Foundation/Foundation.h>
#include <stdlib.h>
#include <string.h>

@interface NSString (KbindR202Ext)
- (NSString *)kbind_r202_tag;
@end

char *kbind_r202_run_category(const char *s, size_t len) {
    @autoreleasepool {
        NSString *ns = [[NSString alloc] initWithBytes:s length:len encoding:NSUTF8StringEncoding];
        NSString *res = [(ns ?: @"") kbind_r202_tag];
        const char *utf8 = [res UTF8String];
        return strdup(utf8 ? utf8 : "");
    }
}
""",
            encoding="utf-8",
        )

        # 1. Auto-detected category retention (NO --objc-categories flag required!)
        auto_args = [
            "--header", str(src_dir / "cat_api.hpp"),
            "--name", "cat_api",
            "--out-dir", str(pkg_auto),
            "--cpp-src", str(src_dir / "cat_api.cpp"),
            "--objc-src", str(src_dir / "cat_ext.m"),
            "--objc-src", str(src_dir / "cat_caller.m"),
            "--framework", "Foundation",
            "--strict",
            "--build",
        ]
        run_kbind(auto_args)
        run_kbind(auto_args + ["--sanitize"])
        toml_auto = (pkg_auto / "kova.toml").read_text(encoding="utf-8")
        assert 'objc_libs = ["cat_api_cpp_bridge"]' in toml_auto, f"Expected auto-detected objc_libs in kova.toml:\n{toml_auto}"

        # 2. Explicit --objc-categories flag also emits scoped objc_libs
        flag_args = [
            "--header", str(src_dir / "cat_api.hpp"),
            "--name", "cat_api",
            "--out-dir", str(pkg_flag),
            "--cpp-src", str(src_dir / "cat_api.cpp"),
            "--objc-src", str(src_dir / "cat_ext.m"),
            "--objc-src", str(src_dir / "cat_caller.m"),
            "--framework", "Foundation",
            "--objc-categories",
            "--strict",
            "--build",
        ]
        run_kbind(flag_args)
        toml_flag = (pkg_flag / "kova.toml").read_text(encoding="utf-8")
        assert 'objc_libs = ["cat_api_cpp_bridge"]' in toml_flag, f"Expected objc_libs with --objc-categories:\n{toml_flag}"

        # 3. End-to-end execution in debug, sanitize, AND release builds + verify dead-stripping!
        kova_proved = require_kova_proved()
        (pkg_auto / "src" / "cat_api.test.kova").write_text(
            """import std::testing

test "R2-02 Objective-C category in separate .m TU inside static .a executes cleanly" {
    let out: String = try apply_objc_category("Antigravity")
    testing::expect(out == "KBIND_CAT<Antigravity>")
}
""",
            encoding="utf-8",
        )
        run_cmd([str(kova_proved), "check"], cwd=pkg_auto, env=kova_env(pkg_auto, sanitize=False))
        run_cmd([str(kova_proved), "test"], cwd=pkg_auto, env=kova_env(pkg_auto, sanitize=False))
        run_cmd([str(kova_proved), "test", "--sanitize"], cwd=pkg_auto, env=kova_env(pkg_auto, sanitize=True))
        run_cmd([str(kova_proved), "test", "--release"], cwd=pkg_auto, env=kova_env(pkg_auto, sanitize=False))

        # Build standalone debug & release executables and verify category runs + dead fns stripped
        (pkg_auto / "src" / "main.kova").write_text(
            r"""import std
import std::stdout

fn main(io: std::Io) !std::IoError {
    let out: String!CppError = apply_objc_category("ReleaseCheck")
    if out.error != null {
        try stdout::print("ERR\n", io)
        return
    }
    try stdout::print("${out}\n", io)
}
""",
            encoding="utf-8",
        )
        for mode in ("debug", "release"):
            out_dir = base / f"bin_{mode}"
            out_dir.mkdir()
            bcmd = [str(kova_proved), "build", "--no-cache", f"--out-dir={out_dir}"]
            if mode == "release":
                bcmd.insert(2, "--release")
            run_cmd(bcmd, cwd=pkg_auto, env=kova_env(pkg_auto, sanitize=False))
            exe = out_dir / "cat_api"
            got = run_cmd([str(exe)]).stdout.strip()
            assert got == "KBIND_CAT<ReleaseCheck>", f"[{mode}] unexpected output: {got!r}"
            nm_out = run_cmd(["nm", str(exe)]).stdout
            assert "kbind_r202_dead_in_cat_tu" not in nm_out, f"[{mode}] dead ObjC TU fn not stripped!"
            assert "kbind_r202_dead_cpp_tu" not in nm_out, f"[{mode}] dead C++ TU fn not stripped!"


def test_r4_01_mixed_objc_archive_skips_unused_dup_c_tu() -> None:
    """R4-01 + R4-02: kbind ObjC category bridge archive skips unused colliding C++ TU
    under -Wl,-ObjC and respects native .dylib-first selection."""
    if sys.platform != "darwin":
        return

    with tempfile.TemporaryDirectory(prefix="kbind_r4_01_") as td:
        base = Path(td)
        src_dir = base / "src"
        pkg_dir = base / "pkg_mixed"
        src_dir.mkdir()

        (src_dir / "mixed_api.hpp").write_text(
            """#pragma once
#include <cstdint>
#include <string>

namespace mixedbridge {
std::string apply_mixed_cat(const std::string &text);
int32_t mixed_used_cpp();
} // namespace mixedbridge
""",
            encoding="utf-8",
        )
        (src_dir / "mixed_api.cpp").write_text(
            """#include "mixed_api.hpp"
#include <cstdlib>

extern "C" char *kbind_r401_run_category(const char *s, size_t len);

namespace mixedbridge {
std::string apply_mixed_cat(const std::string &text) {
    char *raw = kbind_r401_run_category(text.data(), text.size());
    std::string out(raw ? raw : "");
    std::free(raw);
    return out;
}
int32_t mixed_used_cpp() { return 42; }
} // namespace mixedbridge
""",
            encoding="utf-8",
        )
        # Unused ordinary C++ TU compiled into the SAME static archive defining a strong symbol
        # that ALSO exists in the consumer's C source. Under -force_load this failed to link;
        # under -Wl,-ObjC + -l<name> ld64 skips this unused member cleanly!
        (src_dir / "unused_dup.cpp").write_text(
            """#include <cstdint>
extern "C" int32_t kbind_r401_dup_sym(void) { return 9999; }
""",
            encoding="utf-8",
        )
        (src_dir / "cat_ext.m").write_text(
            """#import <Foundation/Foundation.h>

@interface NSString (KbindR401Ext)
- (NSString *)kbind_r401_tag;
@end

@implementation NSString (KbindR401Ext)
- (NSString *)kbind_r401_tag {
    return [NSString stringWithFormat:@"KBIND_R401<%@>", self];
}
@end
""",
            encoding="utf-8",
        )
        (src_dir / "cat_caller.m").write_text(
            """#import <Foundation/Foundation.h>
#include <stdlib.h>
#include <string.h>

@interface NSString (KbindR401Ext)
- (NSString *)kbind_r401_tag;
@end

char *kbind_r401_run_category(const char *s, size_t len) {
    @autoreleasepool {
        NSString *ns = [[NSString alloc] initWithBytes:s length:len encoding:NSUTF8StringEncoding];
        NSString *res = [(ns ?: @"") kbind_r401_tag];
        const char *utf8 = [res UTF8String];
        return strdup(utf8 ? utf8 : "");
    }
}
""",
            encoding="utf-8",
        )

        # Build a separate prebuilt library with BOTH libchoose.a (ObjC, returns 100) and
        # libchoose.dylib (returns 200) in an extra search dir to verify R4-02 alongside R4-01.
        choose_dir = base / "choose_lib"
        choose_dir.mkdir()
        (base / "choose_a.m").write_text(
            """#import <Foundation/Foundation.h>
#include <stdint.h>
@interface NSString (KbindR402Cat)
- (int32_t)kbind_r402_cat;
@end
@implementation NSString (KbindR402Cat)
- (int32_t)kbind_r402_cat { return 100; }
@end
int32_t kbind_r402_val(void) { return 100; }
""",
            encoding="utf-8",
        )
        (base / "choose_d.m").write_text(
            """#import <Foundation/Foundation.h>
#include <stdint.h>
int32_t kbind_r402_val(void) { return 200; }
""",
            encoding="utf-8",
        )
        run_cmd(["clang", "-O2", "-fobjc-arc", "-c", str(base / "choose_a.m"), "-o", str(base / "choose_a.o")])
        run_cmd(["libtool", "-static", "-D", "-o", str(choose_dir / "libkbind_r402_choose.a"), str(base / "choose_a.o")])
        run_cmd(
            [
                "clang", "-O2", "-fobjc-arc", "-dynamiclib", "-framework", "Foundation",
                "-install_name", str(choose_dir / "libkbind_r402_choose.dylib"),
                str(base / "choose_d.m"), "-o", str(choose_dir / "libkbind_r402_choose.dylib"),
            ]
        )

        # Build an unrelated archive containing an unused ObjC member with a colliding symbol
        # (R5-01): scoped extraction on `objc_libs` MUST NOT touch this unrelated archive!
        (base / "r501_used.c").write_text(
            "#include <stdint.h>\nint32_t kbind_r501_used(void) { return 77; }\n",
            encoding="utf-8",
        )
        (base / "r501_unused_objc_dup.m").write_text(
            """#import <Foundation/Foundation.h>
#include <stdint.h>
@interface KbindR501UnusedCls : NSObject @end
@implementation KbindR501UnusedCls @end
@interface NSString (KbindR501UnusedCat)
- (int32_t)kbind_r501_unused_cat;
@end
@implementation NSString (KbindR501UnusedCat)
- (int32_t)kbind_r501_unused_cat { return 501; }
@end
int32_t kbind_r501_other_dup_sym(void) { return 9999; }
""",
            encoding="utf-8",
        )
        run_cmd(["clang", "-O2", "-c", str(base / "r501_used.c"), "-o", str(base / "r501_used.o")])
        run_cmd(["clang", "-O2", "-fobjc-arc", "-c", str(base / "r501_unused_objc_dup.m"), "-o", str(base / "r501_unused_objc_dup.o")])
        run_cmd([
            "libtool", "-static", "-D",
            "-o", str(choose_dir / "libkbind_r501_other.a"),
            str(base / "r501_used.o"), str(base / "r501_unused_objc_dup.o"),
        ])

        kbind_args = [
            "--header", str(src_dir / "mixed_api.hpp"),
            "--name", "mixed_api",
            "--out-dir", str(pkg_dir),
            "--cpp-src", str(src_dir / "mixed_api.cpp"),
            "--cpp-src", str(src_dir / "unused_dup.cpp"),
            "--objc-src", str(src_dir / "cat_ext.m"),
            "--objc-src", str(src_dir / "cat_caller.m"),
            "--link-lib", "kbind_r402_choose",
            "--framework", "Foundation",
            "--strict",
            "--build",
        ]
        run_kbind(kbind_args)
        toml_text = (pkg_dir / "kova.toml").read_text(encoding="utf-8")
        assert 'objc_libs = ["mixed_api_cpp_bridge"]' in toml_text, toml_text

        kova_proved = require_kova_proved()
        # Add a local C file defining conflicting symbols `kbind_r401_dup_sym` -> 1234 and
        # `kbind_r501_other_dup_sym` -> 5678, and calling `kbind_r402_val` (200 from .dylib)
        # + `kbind_r501_used` (77 from unrelated archive passed outside [c] libs/objc_libs
        # without pulling its unused ObjC TU).
        (pkg_dir / "local_dup.c").write_text(
            """#include <stdint.h>
int32_t kbind_r401_dup_sym(void) { return 1234; }
int32_t kbind_r501_other_dup_sym(void) { return 5678; }
""",
            encoding="utf-8",
        )
        ch_orig = (pkg_dir / "c.h").read_text(encoding="utf-8")
        (pkg_dir / "c.h").write_text(
            ch_orig
            + "\nint32_t kbind_r401_dup_sym(void);\n"
            + "int32_t kbind_r501_other_dup_sym(void);\n"
            + "int32_t kbind_r501_used(void);\n"
            + "int32_t kbind_r402_val(void);\n",
            encoding="utf-8",
        )
        (pkg_dir / "kova.toml").write_text(
            toml_text + 'sources = ["local_dup.c"]\n',
            encoding="utf-8",
        )
        (pkg_dir / "src" / "main.kova").write_text(
            r"""import c
import std
import std::stdout

#c(never_blocks)
fn call_dup() i32 {
    return c::kbind_r401_dup_sym()
}

#c(never_blocks)
fn call_other_dup() i32 {
    return c::kbind_r501_other_dup_sym()
}

#c(never_blocks)
fn call_other_used() i32 {
    return c::kbind_r501_used()
}

#c(never_blocks)
fn call_choose() i32 {
    return c::kbind_r402_val()
}

fn main(io: std::Io) !std::IoError {
    let cat: String!CppError = apply_mixed_cat("CleanLink")
    if cat.error != null {
        try stdout::print("ERR\n", io)
        return
    }
    let used: i32!CppError = mixed_used_cpp()
    if used.error != null {
        try stdout::print("ERR\n", io)
        return
    }
    let d: i32 = call_dup()
    let od: i32 = call_other_dup()
    let ou: i32 = call_other_used()
    let ch: i32 = call_choose()
    try stdout::print("${cat}:${used}:${d}:${od}:${ou}:${ch}\n", io)
}
""",
            encoding="utf-8",
        )
        env = kova_env(pkg_dir, sanitize=False)
        env["LIBRARY_PATH"] = f"{pkg_dir / 'lib'}:{choose_dir}"
        env["CC"] = f"clang -Wl,{choose_dir / 'libkbind_r501_other.a'}"
        for mode in ("debug", "release"):
            out_dir = base / f"out_{mode}"
            out_dir.mkdir()
            cmd = [str(kova_proved), "build", "--no-cache", f"--out-dir={out_dir}"]
            if mode == "release":
                cmd.insert(2, "--release")
            run_cmd(cmd, cwd=pkg_dir, env=env)
            got = run_cmd([str(out_dir / "mixed_api")]).stdout.strip()
            assert got == "KBIND_R401<CleanLink>:42:1234:5678:77:200", f"[{mode}] got {got!r}"


def test_r8_04_relative_kova_proved_bin_override() -> None:
    real_kova = require_kova_proved()
    assert real_kova.is_absolute(), f"Expected absolute resolved path, got {real_kova}"

    with tempfile.TemporaryDirectory(prefix="kbind_r8_04_") as td:
        other_cwd = Path(td)
        # 1. Valid absolute override works across changed cwd
        abs_resolved = resolve_kova_proved_bin(str(real_kova))
        assert abs_resolved.is_absolute() and abs_resolved == real_kova
        res_abs = run_cmd([str(abs_resolved), "--version"], cwd=other_cwd)
        assert "kova " in res_abs.stdout, res_abs.stdout

        # 2. Valid relative override is canonicalized at validation/import time and works
        #    across changed cwd (both helper and fresh subprocess with KOVA_PROVED_BIN).
        rel_str = os.path.relpath(real_kova, ROOT.parent)
        assert not Path(rel_str).is_absolute(), f"Expected relative path, got {rel_str!r}"
        sub_env = os.environ.copy()
        sub_env["KOVA_PROVED_BIN"] = rel_str
        probe_py = (
            "import sys; "
            f"sys.path.insert(0, {str(ROOT)!r}); "
            "import test_regressions as tr; "
            "p = tr.require_kova_proved(); "
            "assert p.is_absolute(), p; "
            f"r = tr.run_cmd([str(p), '--version'], cwd=tr.Path({str(other_cwd)!r})); "
            "assert 'kova ' in r.stdout, r.stdout; "
            "print(str(p))"
        )
        sub_ok = run_cmd([sys.executable, "-c", probe_py], cwd=ROOT.parent, env=sub_env)
        assert Path(sub_ok.stdout.strip()) == real_kova, sub_ok.stdout

        # 3. Invalid override (missing file and non-executable file) fails clearly
        missing_path = other_cwd / "does_not_exist_kova_proved"
        try:
            resolve_kova_proved_bin(missing_path)
            raise AssertionError("Expected resolve_kova_proved_bin to reject missing path")
        except AssertionError as exc:
            assert "Expected executable kova_proved compiler" in str(exc), str(exc)

        non_exec = other_cwd / "not_exec_kova_proved"
        non_exec.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
        non_exec.chmod(0o644)
        bad_env = os.environ.copy()
        bad_env["KOVA_PROVED_BIN"] = os.path.relpath(non_exec, ROOT.parent)
        sub_bad = run_cmd(
            [
                sys.executable,
                "-c",
                f"import sys; sys.path.insert(0, {str(ROOT)!r}); "
                "import test_regressions as tr; tr.require_kova_proved()",
            ],
            cwd=ROOT.parent,
            env=bad_env,
            check=False,
        )
        assert sub_bad.returncode != 0, "Expected non-zero exit for non-executable KOVA_PROVED_BIN"
        assert "Expected executable kova_proved compiler" in sub_bad.stderr, sub_bad.stderr


def test_opt27_filtered_semantic_probe_and_fallback() -> None:
    import kbind as kb

    with tempfile.TemporaryDirectory(prefix="kbind_opt27_") as td:
        base = Path(td)
        hdr = base / "heavy.hpp"
        hdr.write_text(
            """#pragma once
#include <cstdint>
#include <string>
#include <vector>

enum class BigMask : uint64_t { Zero = 0, MaxVal = 18446744073709551615ULL };
enum class FlagBool : bool { Off = false, On = true };

class AbstractIface {
public:
    virtual ~AbstractIface() noexcept = default;
    virtual int ping() const = 0;
};

class ThrowingDtor {
public:
    ~ThrowingDtor() noexcept(false) {}
};

class PlainHolder {
public:
    std::string label;
    std::vector<int> vals;
};
""",
            encoding="utf-8",
        )
        raw_enums = [("BigMask", ["Zero", "MaxVal"]), ("FlagBool", ["Off", "On"])]
        raw_classes = ["AbstractIface", "ThrowingDtor", "PlainHolder"]

        # 1. Filtered fast path produces exact semantic results on heavy STL header
        enums_res, classes_res = kb.probe_cpp_semantics(
            hdr, [base], "c++20", raw_enums, raw_classes
        )
        assert enums_res["BigMask"] == {
            "is_bool": False,
            "is_signed": False,
            "byte_size": 8,
            "values": [("Zero", 0), ("MaxVal", 18446744073709551615)],
        }, enums_res
        assert enums_res["FlagBool"] == {
            "is_bool": True,
            "is_signed": False,
            "byte_size": 1,
            "values": [("Off", 0), ("On", 1)],
        }, enums_res
        assert classes_res["AbstractIface"] == {
            "destructible": True,
            "nothrow_destructible": True,
            "is_abstract": True,
        }, classes_res
        assert classes_res["ThrowingDtor"] == {
            "destructible": True,
            "nothrow_destructible": False,
            "is_abstract": False,
        }, classes_res
        assert classes_res["PlainHolder"] == {
            "destructible": True,
            "nothrow_destructible": True,
            "is_abstract": False,
        }, classes_res

        # 2. Substring collision in user header (multiple AST roots under -ast-dump-filter)
        #    MUST fall back cleanly to full unfiltered AST dump with identical results.
        collide_hdr = base / "collide.hpp"
        collide_hdr.write_text(
            hdr.read_text(encoding="utf-8") + "\nstruct user___kbind_probe_decoy { int x; };\n",
            encoding="utf-8",
        )
        enums_fb, classes_fb = kb.probe_cpp_semantics(
            collide_hdr, [base], "c++20", raw_enums, raw_classes
        )
        assert enums_fb == enums_res, (enums_fb, enums_res)
        assert classes_fb == classes_res, (classes_fb, classes_res)

        # 3. Structural validation helpers reject ambiguous / incomplete / unexpected ASTs
        assert kb._extract_probe_alias_vals({"kind": "CXXRecordDecl", "name": "__kbind_probe"}, filtered=True) is None
        assert (
            kb._extract_probe_alias_vals(
                {
                    "kind": "TranslationUnitDecl",
                    "inner": [
                        {"kind": "NamespaceDecl", "name": "__kbind_probe", "inner": []},
                        {"kind": "NamespaceDecl", "name": "__kbind_probe", "inner": []},
                    ],
                },
                filtered=True,
            )
            is None
        )
        assert not kb._probe_aliases_complete({"e0_bool": False}, [("BigMask", ["Zero"])], [])


def test_opt03_pure_cpp_skips_objc_sdk_probe() -> None:
    import kbind as kb

    with tempfile.TemporaryDirectory(prefix="kbind_opt03_") as td:
        base = Path(td)
        hdr = base / "pure.hpp"
        cpp_src = base / "pure.cpp"
        hdr.write_text("#pragma once\n#include <cstdint>\nint64_t pure_inc(int64_t x);\n", encoding="utf-8")
        cpp_src.write_text('#include "pure.hpp"\nint64_t pure_inc(int64_t x) { return x + 1; }\n', encoding="utf-8")

        out_dir = base / "out_cpp"
        lib_dir = out_dir / "lib"
        lib_dir.mkdir(parents=True)
        out_lib = lib_dir / "libpure_bridge.a"
        cver, ctgt = kb.get_compiler_identity("clang++")

        seen_langs: list[str] = []
        orig_sdk_meta = kb.get_macos_target_sdk_meta

        def spy_sdk_meta(flags: list[str], *, lang: str = "cpp") -> list[str]:
            seen_langs.append(lang)
            return orig_sdk_meta(flags, lang=lang)

        kb.get_macos_target_sdk_meta = spy_sdk_meta  # type: ignore[assignment]
        try:
            rebuilt1 = kb.build_static_lib(
                [cpp_src], [base], out_lib, out_dir, base, cver, ctgt, std="c++20"
            )
            assert rebuilt1 is True
            assert seen_langs == ["cpp"], f"Expected only cpp SDK probe, got {seen_langs}"

            seen_langs.clear()
            rebuilt2 = kb.build_static_lib(
                [cpp_src], [base], out_lib, out_dir, base, cver, ctgt, std="c++20"
            )
            assert rebuilt2 is False, "Second pure C++ build must be a warm cache hit"
            assert seen_langs == ["cpp"], f"Expected only cpp SDK probe on warm hit, got {seen_langs}"

            if sys.platform == "darwin":
                objc_src = base / "helper.m"
                objc_src.write_text("#import <Foundation/Foundation.h>\nint objc_one(void) { return 1; }\n", encoding="utf-8")
                over, otgt = kb.get_compiler_identity("clang")
                seen_langs.clear()
                rebuilt3 = kb.build_static_lib(
                    [cpp_src],
                    [base],
                    base / "out_mixed/lib/libmixed_bridge.a",
                    base / "out_mixed",
                    base,
                    cver,
                    ctgt,
                    std="c++20",
                    objc_sources=[objc_src],
                    objc_compiler_ver=over,
                    objc_compiler_tgt=otgt,
                )
                assert rebuilt3 is True
                assert seen_langs == ["cpp", "objc"], f"Expected cpp+objc SDK probes, got {seen_langs}"
        finally:
            kb.get_macos_target_sdk_meta = orig_sdk_meta  # type: ignore[assignment]


def test_opt28_copy_if_changed_bounded_exact_compare() -> None:
    import kbind as kb

    with tempfile.TemporaryDirectory(prefix="kbind_opt28_") as td:
        base = Path(td)
        # Sizes spanning empty, small, and exact 256 KiB chunk boundaries
        for sz in (0, 1, 1024, 262143, 262144, 262145, 524289):
            src = base / f"src_{sz}.bin"
            dst = base / f"dst_{sz}.bin"
            payload = bytes((i * 31 + 7) & 0xFF for i in range(sz))
            src.write_bytes(payload)

            # Missing destination -> copies and returns True
            assert kb.copy_if_changed(src, dst) is True
            assert dst.read_bytes() == payload

            # Equal content -> returns False and preserves mtime
            old_ns = dst.stat().st_mtime_ns - 5_000_000_000
            os.utime(dst, ns=(old_ns, old_ns))
            assert kb.copy_if_changed(src, dst) is False
            assert dst.stat().st_mtime_ns == old_ns

            # Same inode -> returns False
            assert kb.copy_if_changed(src, src) is False

            # Early diff (byte 0) and late diff (last byte)
            if sz > 0:
                early = bytearray(payload)
                early[0] ^= 0x01
                src.write_bytes(bytes(early))
                assert kb.copy_if_changed(src, dst) is True
                assert dst.read_bytes() == bytes(early)

                late = bytearray(early)
                late[-1] ^= 0x80
                src.write_bytes(bytes(late))
                assert kb.copy_if_changed(src, dst) is True
                assert dst.read_bytes() == bytes(late)

            # Appended byte (size difference)
            appended = src.read_bytes() + b"\x42"
            src.write_bytes(appended)
            assert kb.copy_if_changed(src, dst) is True
            assert dst.read_bytes() == appended


TESTS = [
    ("F1", test_f1_std_string_embedded_nul_empty_unicode),
    ("R2-014", test_r2_014_non_const_ref_mutations_and_rejection),
    ("R2-015", test_r2_015_overloaded_methods_and_functions),
    ("B1", test_b1_object_filename_collision),
    ("B2", test_b2_header_invalidation_angle_and_transitive),
    ("R2-017", test_r2_017_prebuilt_switch_dylib_and_static),
    ("R2-020", test_r2_020_deterministic_archive),
    ("A2", test_a2_mapped_skipped_report_and_strict),
    ("R3-013", test_r3_013_root_header_switch_cache_identity),
    ("B2-shadow", test_b2_partial_earlier_include_dir_shadowing),
    ("R3-014", test_r3_014_unknown_enum_tag_rejected),
    ("R3-019", test_r3_019_wide_enum_values_and_representability),
    ("R4-008", test_r4_008_bool_underlying_enum),
    ("R4-011", test_r4_011_enum_aliases_canonical_roundtrip),
    ("R3-016", test_r3_016_const_noexcept_method_dispatch),
    ("R4-009", test_r4_009_const_ref_vs_rvalue_ref_overload_dispatch),
    ("R3-018", test_r3_018_retaining_ctor_policy),
    ("R3-020", test_r3_020_mut_ref_aliasing_semantics),
    ("R3-021", test_r3_021_return_string_view),
    ("R3-022", test_r3_022_throwing_destructor_rejected_and_guarded),
    ("R4-012", test_r4_012_same_short_name_different_namespaces),
    ("R4-013", test_r4_013_source_param_name_hygiene),
    ("R4-022", test_r4_022_prebuilt_bridge_name_collision),
    ("R4-023", test_r4_023_rename_package_name_cleans_stale_kova),
    ("R5-003", test_r5_003_variadic_declarations_rejected),
    ("R5-010", test_r5_010_synthetic_name_collision_reservation),
    ("R5-011", test_r5_011_deleted_declarations_and_abstract_classes),
    ("A2-extern-C", test_a2_linkage_spec_extern_c),
    ("OBJC-FW", test_objc_src_and_frameworks),
    ("R1-05", test_r1_05_macos_deployment_target_and_sdk_cache_key),
    ("R2-02", test_r2_02_objc_categories_in_static_archive),
    ("R4-01", test_r4_01_mixed_objc_archive_skips_unused_dup_c_tu),
    ("R8-04", test_r8_04_relative_kova_proved_bin_override),
    ("OPT-27", test_opt27_filtered_semantic_probe_and_fallback),
    ("OPT-03", test_opt03_pure_cpp_skips_objc_sdk_probe),
    ("OPT-28", test_opt28_copy_if_changed_bounded_exact_compare),
]


def main() -> int:
    passed = 0
    for tid, fn in TESTS:
        t0 = time.monotonic()
        fn()
        dt = time.monotonic() - t0
        print(f"PASS [{tid}] {fn.__name__} ({dt:.2f}s)")
        passed += 1
    print(f"\nAll {passed}/{len(TESTS)} kbind regression suites passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
