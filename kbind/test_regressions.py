#!/usr/bin/env python3
"""Comprehensive regression test suite for kbind Stage 3 hardening.

Covers:
  - F1:     C++ std::string embedded NUL, empty string, Unicode, and error paths
  - R2-014: Non-const C++ reference (T&) mutations vs const T&, pass-by-value, and unsupported T& rejection
  - R2-015: Overloaded C++ methods and free functions calling real C++ names
  - B1:     Object filename collision (a/common.cpp vs b/common.cpp)
  - B2:     Header invalidation via -MMD -MF for #include <...> and transitive headers
  - R2-017: Switching prebuilt dylib -> .a and .a -> dylib cleans only managed staged libs
  - R2-020: Bit-for-bit deterministic .a archives across directories and wall-clock time
  - A2:     Structured mapped/skipped signature reporting (--report, --strict, --ignore-skipped)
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
KPROVE = Path("/Users/alex/Documents/lang/kprove/kova-out/release/kprove")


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


def run_kbind(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run_cmd([sys.executable, str(KBIND)] + args, check=check)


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
        assert "::label_2(" not in bridge_cpp
        assert "::tag_2(" not in bridge_cpp
        assert "->label(" in bridge_cpp
        assert "ov::label(" in bridge_cpp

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


TESTS = [
    ("F1", test_f1_std_string_embedded_nul_empty_unicode),
    ("R2-014", test_r2_014_non_const_ref_mutations_and_rejection),
    ("R2-015", test_r2_015_overloaded_methods_and_functions),
    ("B1", test_b1_object_filename_collision),
    ("B2", test_b2_header_invalidation_angle_and_transitive),
    ("R2-017", test_r2_017_prebuilt_switch_dylib_and_static),
    ("R2-020", test_r2_020_deterministic_archive),
    ("A2", test_a2_mapped_skipped_report_and_strict),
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
