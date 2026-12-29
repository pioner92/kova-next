#!/usr/bin/env python3
"""Mutation test suite for scripts/check-abi-manifest.py.

Proves check-abi-manifest.py passes on the real repository (including optional
--aq-root) and fails closed on isolated mutated temp copies for every ABI drift
and historical regression class (R1-11, R2-04, R3-04, FFI arity/return/requires).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any


SCRIPTS_DIR = Path(__file__).resolve().parent
LANG_ROOT = SCRIPTS_DIR.parent
VALIDATOR = SCRIPTS_DIR / "check-abi-manifest.py"
DEFAULT_AQ_ROOT = Path(
    os.environ.get("AQ_ROOT") or str(Path.home() / "aq-work/aq-kova-bridge-pilot")
)

LANG_REL_FILES = [
    "specs/abi-manifest.json",
    "aq_pilot/core/src/canonical_tags.kova",
    "rust_bridge/kova_ffi/src/bridge.kova",
    "rust_bridge/rust_crate/build.rs",
    "rust_bridge/rust_crate/src/lib.rs",
    "libs/json_guard/src/decimal_canon.kova",
]

AQ_REL_FILES = [
    "crates/core/src/kova_bridge/canonical_tags.rs",
    "crates/core/src/kova_bridge/batch5.rs",
    "crates/core/src/kova_bridge/batch6.rs",
    "crates/core/src/kova_bridge/batch9.rs",
    "crates/core/src/kova_bridge/batch13.rs",
    "crates/core/src/kova_bridge/batch14.rs",
    "crates/core/src/kova_bridge/batch15a.rs",
    "crates/core/src/kova_bridge/batch15c.rs",
    "crates/core/src/kova_bridge/policy.rs",
    "crates/core/src/json_numbers.rs",
]


def run_validator(
    lang_root: Path,
    aq_root: Path | None = None,
    extra_args: list[str] | None = None,
) -> tuple[int, dict[str, Any]]:
    cmd = [sys.executable, str(VALIDATOR), "--lang-root", str(lang_root), "--json"]
    if aq_root is not None:
        cmd.extend(["--aq-root", str(aq_root)])
    if extra_args:
        cmd.extend(extra_args)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(
            f"validator did not emit valid JSON (rc={proc.returncode}): {exc}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        ) from exc
    return proc.returncode, payload


def error_codes(payload: dict[str, Any]) -> set[str]:
    return {e["code"] for e in payload.get("errors", [])}


class TestCheckAbiManifest(unittest.TestCase):
    def _make_fixture(self, include_aq: bool = True) -> tuple[tempfile.TemporaryDirectory[str], Path, Path | None]:
        td = tempfile.TemporaryDirectory(prefix="abi_manifest_mut.")
        root = Path(td.name)
        lang_copy = root / "lang"
        for rel in LANG_REL_FILES:
            src = LANG_ROOT / rel
            dst = lang_copy / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

        aq_copy: Path | None = None
        if include_aq and DEFAULT_AQ_ROOT.is_dir():
            aq_copy = root / "aq"
            for rel in AQ_REL_FILES:
                src = DEFAULT_AQ_ROOT / rel
                dst = aq_copy / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        return td, lang_copy, aq_copy

    def _replace_exact(self, path: Path, old: str, new: str) -> None:
        txt = path.read_text(encoding="utf-8")
        self.assertIn(old, txt, f"expected substring {old!r} in {path}")
        path.write_text(txt.replace(old, new, 1), encoding="utf-8")

    def test_01_real_repo_passes_and_emits_evidence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="abi_ev.") as td:
            ev_path = Path(td) / "evidence.json"
            aq = DEFAULT_AQ_ROOT if DEFAULT_AQ_ROOT.is_dir() else None
            rc, data = run_validator(
                LANG_ROOT,
                aq_root=aq,
                extra_args=[f"--evidence-out={ev_path}"],
            )
            self.assertEqual(rc, 0, f"expected PASS on real repo, errors={data.get('errors')}")
            self.assertTrue(data["ok"])
            self.assertEqual(data["schema"], "kova-evidence-v1")
            self.assertEqual(data["status"], "pass")
            self.assertEqual(data["summary"]["abi_version"], 18)
            self.assertEqual(data["summary"]["canonical_enums"], 5)
            self.assertEqual(data["summary"]["expected_exports"], 448)
            self.assertEqual(data["summary"]["error_count"], 0)
            self.assertLess(data["duration_ms"], 200.0)

            self.assertTrue(ev_path.is_file())
            ev_disk = json.loads(ev_path.read_text(encoding="utf-8"))
            self.assertEqual(ev_disk["schema"], "kova-evidence-v1")
            self.assertTrue(ev_disk["ok"])
            self.assertEqual(ev_disk["overall_status"], "pass")
            self.assertEqual(ev_disk["summary"]["expected_exports"], 448)
            ev_validator = SCRIPTS_DIR / "evidence_v1.py"
            if ev_validator.is_file():
                vres = subprocess.run(
                    [sys.executable, str(ev_validator), "validate", str(ev_path), "--allow-dirty"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(
                    vres.returncode,
                    0,
                    f"evidence_v1.py rejected ABI evidence:\n{vres.stdout}\n{vres.stderr}",
                )

    def test_02_clean_temp_copy_passes(self) -> None:
        td, lang_copy, aq_copy = self._make_fixture(include_aq=True)
        with td:
            rc, data = run_validator(lang_copy, aq_root=aq_copy)
            self.assertEqual(rc, 0, f"clean copy failed: {data.get('errors')}")
            self.assertTrue(data["ok"])

    def test_03_swapped_scope_kind_kova_const_fails_closed(self) -> None:
        """R2-04: swapped Role=3 / Agent=4 constants in canonical_tags.kova must fail closed."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            p = lang_copy / "aq_pilot/core/src/canonical_tags.kova"
            self._replace_exact(
                p,
                "pub const SCOPE_KIND_ROLE: u8 = 3\npub const SCOPE_KIND_AGENT: u8 = 4",
                "pub const SCOPE_KIND_ROLE: u8 = 4\npub const SCOPE_KIND_AGENT: u8 = 3",
            )
            rc, data = run_validator(lang_copy)
            self.assertNotEqual(rc, 0)
            self.assertFalse(data["ok"])
            self.assertIn("TAG_VALUE_MISMATCH", error_codes(data))

    def test_04_swapped_scope_kind_kova_decoder_fails_closed(self) -> None:
        """R2-04: swapped Role/Agent match arms in decode_setting_scope_kind must fail closed."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            p = lang_copy / "aq_pilot/core/src/canonical_tags.kova"
            self._replace_exact(
                p,
                "        3 => return SettingScopeKind.Role\n        4 => return SettingScopeKind.Agent",
                "        3 => return SettingScopeKind.Agent\n        4 => return SettingScopeKind.Role",
            )
            rc, data = run_validator(lang_copy)
            self.assertNotEqual(rc, 0)
            self.assertIn("KOVA_DECODER_MISMATCH", error_codes(data))

    def test_05_swapped_scope_kind_rust_crate_enum_fails_closed(self) -> None:
        """R2-04: swapped Role/Agent discriminants in rust_crate SettingScopeKind must fail closed."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            p = lang_copy / "rust_bridge/rust_crate/src/lib.rs"
            self._replace_exact(
                p,
                "    Role = 3,\n    Agent = 4,",
                "    Role = 4,\n    Agent = 3,",
            )
            rc, data = run_validator(lang_copy)
            self.assertNotEqual(rc, 0)
            self.assertIn("RUST_CRATE_ENUM_MISMATCH", error_codes(data))

    def test_06_swapped_scope_kind_and_stale_batch_table_in_aq_root(self) -> None:
        """R2-04: swapped ScopeKind in aq-core canonical_tags.rs and stale table in batch*.rs fail closed."""
        if not DEFAULT_AQ_ROOT.is_dir():
            self.skipTest("aq-kova-bridge-pilot checkout not present")

        td, lang_copy, aq_copy = self._make_fixture(include_aq=True)
        with td:
            assert aq_copy is not None
            ct = aq_copy / "crates/core/src/kova_bridge/canonical_tags.rs"
            self._replace_exact(
                ct,
                "        ScopeKind::Role => 3,\n        ScopeKind::Agent => 4,",
                "        ScopeKind::Role => 4,\n        ScopeKind::Agent => 3,",
            )
            rc, data = run_validator(lang_copy, aq_root=aq_copy)
            self.assertNotEqual(rc, 0)
            self.assertIn("AQ_ENCODE_TAG_MISMATCH", error_codes(data))

        td2, lang_copy2, aq_copy2 = self._make_fixture(include_aq=True)
        with td2:
            assert aq_copy2 is not None
            b5 = aq_copy2 / "crates/core/src/kova_bridge/batch5.rs"
            b5.write_text(
                b5.read_text(encoding="utf-8")
                + "\n#[allow(dead_code)]\nfn rogue_scope(s: ScopeKind) -> u8 {\n"
                + "    match s { ScopeKind::Role => 3, _ => 0 }\n}\n",
                encoding="utf-8",
            )
            rc2, data2 = run_validator(lang_copy2, aq_root=aq_copy2)
            self.assertNotEqual(rc2, 0)
            self.assertIn("STALE_LOCAL_MAGIC_TAG_TABLE", error_codes(data2))

    def test_07_wrong_wake_source_and_ticket_activity_tags_fail_closed(self) -> None:
        """R1-11 & R2-04: mutated WakeSource / TicketActivity tag fails closed in Kova and aq-core."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            p = lang_copy / "aq_pilot/core/src/canonical_tags.kova"
            self._replace_exact(p, "pub const WAKE_SOURCE_MAIL: u8 = 2", "pub const WAKE_SOURCE_MAIL: u8 = 9")
            rc, data = run_validator(lang_copy)
            self.assertNotEqual(rc, 0)
            self.assertIn("TAG_VALUE_MISMATCH", error_codes(data))

        td2, lang_copy2, _ = self._make_fixture(include_aq=False)
        with td2:
            p2 = lang_copy2 / "aq_pilot/core/src/canonical_tags.kova"
            self._replace_exact(
                p2,
                "pub const TICKET_ACTIVITY_WORKING: u8 = 2",
                "pub const TICKET_ACTIVITY_WORKING: u8 = 5",
            )
            rc2, data2 = run_validator(lang_copy2)
            self.assertNotEqual(rc2, 0)
            self.assertIn("TAG_VALUE_MISMATCH", error_codes(data2))

        if DEFAULT_AQ_ROOT.is_dir():
            td3, lang_copy3, aq_copy3 = self._make_fixture(include_aq=True)
            with td3:
                assert aq_copy3 is not None
                ct = aq_copy3 / "crates/core/src/kova_bridge/canonical_tags.rs"
                self._replace_exact(ct, "WakeSource::Mail => 2,", "WakeSource::Mail => 19,")
                self._replace_exact(
                    ct,
                    "2 => Some(TicketActivity::Working),",
                    "2 => Some(TicketActivity::Stopped),",
                )
                rc3, data3 = run_validator(lang_copy3, aq_root=aq_copy3, extra_args=["--fail-at-end"])
                self.assertNotEqual(rc3, 0)
                codes = error_codes(data3)
                self.assertIn("AQ_ENCODE_TAG_MISMATCH", codes)
                self.assertIn("AQ_DECODE_TAG_MISMATCH", codes)

    def test_08_wrong_needs_word_tag_fails_closed(self) -> None:
        """ABI v18 NeedsWordTag discriminant drift in lib.rs must fail closed."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            p = lang_copy / "rust_bridge/rust_crate/src/lib.rs"
            self._replace_exact(
                p,
                "pub enum NeedsWordTag {\n    None = 0,\n    ManyTurns = 1,\n    Consent = 2,\n}",
                "pub enum NeedsWordTag {\n    None = 0,\n    ManyTurns = 2,\n    Consent = 1,\n}",
            )
            rc, data = run_validator(lang_copy)
            self.assertNotEqual(rc, 0)
            self.assertIn("RUST_CRATE_ENUM_MISMATCH", error_codes(data))

    def test_09_abi_version_mismatch_build_rs_lib_rs_bridge_fails_closed(self) -> None:
        """ABI version drift in build.rs (17 vs 18), lib.rs, or bridge.kova must fail closed."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            b = lang_copy / "rust_bridge/rust_crate/build.rs"
            self._replace_exact(b, "UINT32_C(18)", "UINT32_C(17)")
            rc, data = run_validator(lang_copy)
            self.assertNotEqual(rc, 0)
            codes = error_codes(data)
            self.assertTrue({"BUILD_RS_ABI_MISMATCH", "BUILD_RS_UINT32_C_MISMATCH"} & codes)

        td2, lang_copy2, _ = self._make_fixture(include_aq=False)
        with td2:
            lib = lang_copy2 / "rust_bridge/rust_crate/src/lib.rs"
            self._replace_exact(
                lib,
                "pub const EXPECTED_ABI_VERSION: u32 = 18;",
                "pub const EXPECTED_ABI_VERSION: u32 = 17;",
            )
            rc2, data2 = run_validator(lang_copy2)
            self.assertNotEqual(rc2, 0)
            self.assertIn("LIB_RS_ABI_MISMATCH", error_codes(data2))

        td3, lang_copy3, _ = self._make_fixture(include_aq=False)
        with td3:
            br = lang_copy3 / "rust_bridge/kova_ffi/src/bridge.kova"
            self._replace_exact(
                br,
                "export c const AQ_BRIDGE_ABI_VERSION: u32 = 18",
                "export c const AQ_BRIDGE_ABI_VERSION: u32 = 19",
            )
            rc3, data3 = run_validator(lang_copy3)
            self.assertNotEqual(rc3, 0)
            self.assertIn("EXPORT_CONST_MISMATCH", error_codes(data3))

    def test_10_missing_and_extra_export_c_fn_fail_closed(self) -> None:
        """Missing or extra export c fn between bridge.kova, lib.rs, and manifest fails closed."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            br = lang_copy / "rust_bridge/kova_ffi/src/bridge.kova"
            self._replace_exact(
                br,
                "export c fn aq_bridge_abi_version() u32 {",
                "fn aq_bridge_abi_version() u32 {",
            )
            rc, data = run_validator(lang_copy, extra_args=["--fail-at-end"])
            self.assertNotEqual(rc, 0)
            codes = error_codes(data)
            self.assertIn("MISSING_BRIDGE_EXPORTS", codes)
            self.assertIn("EXTRA_RUST_EXTERN_C", codes)

        td2, lang_copy2, _ = self._make_fixture(include_aq=False)
        with td2:
            br2 = lang_copy2 / "rust_bridge/kova_ffi/src/bridge.kova"
            br2.write_text(
                br2.read_text(encoding="utf-8")
                + "\nexport c fn aq_bridge_rogue_extra(x: u8) bool {\n    return x == 0\n}\n",
                encoding="utf-8",
            )
            rc2, data2 = run_validator(lang_copy2, extra_args=["--fail-at-end"])
            self.assertNotEqual(rc2, 0)
            codes2 = error_codes(data2)
            self.assertIn("EXTRA_BRIDGE_EXPORTS", codes2)
            self.assertIn("MISSING_RUST_EXTERN_C", codes2)

    def test_11_ffi_arity_param_and_return_mismatch_fail_closed(self) -> None:
        """Arity, parameter type, or return type mismatch between bridge.kova and lib.rs fails closed."""
        # Arity mismatch
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            lib = lang_copy / "rust_bridge/rust_crate/src/lib.rs"
            self._replace_exact(
                lib,
                "pub fn aq_bridge_budget_reached(units: u64, partial: bool, budget_cents: u32) -> bool;",
                "pub fn aq_bridge_budget_reached(units: u64, partial: bool, budget_cents: u32, extra: u8) -> bool;",
            )
            rc, data = run_validator(lang_copy)
            self.assertNotEqual(rc, 0)
            self.assertIn("FFI_ARITY_MISMATCH", error_codes(data))

        # Parameter type mismatch
        td2, lang_copy2, _ = self._make_fixture(include_aq=False)
        with td2:
            lib2 = lang_copy2 / "rust_bridge/rust_crate/src/lib.rs"
            self._replace_exact(
                lib2,
                "pub fn aq_bridge_budget_reached(units: u64, partial: bool, budget_cents: u32) -> bool;",
                "pub fn aq_bridge_budget_reached(units: u64, partial: bool, budget_cents: u64) -> bool;",
            )
            rc2, data2 = run_validator(lang_copy2)
            self.assertNotEqual(rc2, 0)
            self.assertIn("FFI_PARAM_TYPE_MISMATCH", error_codes(data2))

        # Return type mismatch
        td3, lang_copy3, _ = self._make_fixture(include_aq=False)
        with td3:
            lib3 = lang_copy3 / "rust_bridge/rust_crate/src/lib.rs"
            self._replace_exact(
                lib3,
                "pub fn aq_bridge_team_run_is_terminal(state_tag: u8) -> bool;",
                "pub fn aq_bridge_team_run_is_terminal(state_tag: u8) -> u8;",
            )
            rc3, data3 = run_validator(lang_copy3)
            self.assertNotEqual(rc3, 0)
            self.assertIn("FFI_RETURN_TYPE_MISMATCH", error_codes(data3))

    def test_12_narrowed_decimal_canon_exponent_fails_closed(self) -> None:
        """R3-04: narrowing decimal_canon exponent (10000 < 10256) fails closed everywhere."""
        # Narrow in Kova only
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            dc = lang_copy / "libs/json_guard/src/decimal_canon.kova"
            self._replace_exact(
                dc,
                "pub const MAX_DECIMAL_EXPONENT: i64 = 10256",
                "pub const MAX_DECIMAL_EXPONENT: i64 = 10000",
            )
            rc, data = run_validator(lang_copy)
            self.assertNotEqual(rc, 0)
            codes = error_codes(data)
            self.assertIn("DECIMAL_CONST_MISMATCH", codes)
            self.assertIn("DECIMAL_EXP_BELOW_LEGACY_FLOOR", codes)

        # Narrow BOTH manifest AND Kova -> legacy compatibility floor MUST still fail closed!
        td2, lang_copy2, _ = self._make_fixture(include_aq=False)
        with td2:
            mf = lang_copy2 / "specs/abi-manifest.json"
            mdata = json.loads(mf.read_text(encoding="utf-8"))
            mdata["decimal_canon"]["max_exponent"] = 10000
            mf.write_text(json.dumps(mdata, indent=2), encoding="utf-8")
            dc2 = lang_copy2 / "libs/json_guard/src/decimal_canon.kova"
            self._replace_exact(
                dc2,
                "pub const MAX_DECIMAL_EXPONENT: i64 = 10256",
                "pub const MAX_DECIMAL_EXPONENT: i64 = 10000",
            )
            rc2, data2 = run_validator(lang_copy2, extra_args=["--fail-at-end"])
            self.assertNotEqual(rc2, 0)
            self.assertIn("DECIMAL_EXP_NARROWED", error_codes(data2))

        # Narrow in aq-core json_numbers.rs
        if DEFAULT_AQ_ROOT.is_dir():
            td3, lang_copy3, aq_copy3 = self._make_fixture(include_aq=True)
            with td3:
                assert aq_copy3 is not None
                jn = aq_copy3 / "crates/core/src/json_numbers.rs"
                self._replace_exact(
                    jn,
                    "const MAX_DECIMAL_EXPONENT: i64 = 10_256;",
                    "const MAX_DECIMAL_EXPONENT: i64 = 10_000;",
                )
                rc3, data3 = run_validator(lang_copy3, aq_root=aq_copy3)
                self.assertNotEqual(rc3, 0)
                self.assertIn("AQ_DECIMAL_CONST_MISMATCH", error_codes(data3))

    def test_13_requires_on_export_c_fn_fails_closed(self) -> None:
        """Adding //@ requires on any export c fn must fail closed immediately."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            br = lang_copy / "rust_bridge/kova_ffi/src/bridge.kova"
            self._replace_exact(
                br,
                "//@ ensures result <==> (state_tag == 4 || state_tag == 5)\nexport c fn aq_bridge_team_run_is_terminal",
                "//@ requires state_tag <= 6\n//@ ensures result <==> (state_tag == 4 || state_tag == 5)\nexport c fn aq_bridge_team_run_is_terminal",
            )
            rc, data = run_validator(lang_copy)
            self.assertNotEqual(rc, 0)
            self.assertIn("FFI_BOUNDARY_REQUIRES", error_codes(data))

    def test_14_fail_at_end_vs_fail_fast_and_failing_evidence(self) -> None:
        """--fail-at-end reports all failing surfaces; default stops on first failing surface."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            self._replace_exact(
                lang_copy / "aq_pilot/core/src/canonical_tags.kova",
                "pub const WAKE_SOURCE_USER: u8 = 0",
                "pub const WAKE_SOURCE_USER: u8 = 77",
            )
            self._replace_exact(
                lang_copy / "rust_bridge/rust_crate/build.rs",
                "UINT32_C(18)",
                "UINT32_C(16)",
            )
            self._replace_exact(
                lang_copy / "libs/json_guard/src/decimal_canon.kova",
                "pub const MAX_DECIMAL_EXPONENT: i64 = 10256",
                "pub const MAX_DECIMAL_EXPONENT: i64 = 10000",
            )

            ev_fail = Path(td.name) / "fail_evidence.json"
            rc_fast, data_fast = run_validator(lang_copy)
            rc_all, data_all = run_validator(
                lang_copy,
                extra_args=["--fail-at-end", f"--evidence-out={ev_fail}"],
            )
            self.assertNotEqual(rc_fast, 0)
            self.assertNotEqual(rc_all, 0)
            # Fail-fast stops at canonical_tags_kova (surface #2)
            fast_surfaces = {e["surface"] for e in data_fast["errors"]}
            all_surfaces = {e["surface"] for e in data_all["errors"]}
            self.assertEqual(fast_surfaces, {"canonical_tags_kova"})
            self.assertEqual(
                all_surfaces,
                {"canonical_tags_kova", "rust_crate", "decimal_canon_kova"},
            )
            ev_disk = json.loads(ev_fail.read_text(encoding="utf-8"))
            self.assertEqual(ev_disk["schema"], "kova-evidence-v1")
            self.assertFalse(ev_disk["ok"])
            self.assertEqual(ev_disk["status"], "fail")

    def test_15_missing_aq_root_fails_closed(self) -> None:
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            rc, data = run_validator(lang_copy, aq_root=Path(td.name) / "does_not_exist")
            self.assertNotEqual(rc, 0)
            self.assertIn("MISSING_AQ_ROOT", error_codes(data))

    def test_16_missing_extra_rust_extern_c_and_trouble_kind_fail_closed(self) -> None:
        """Missing/extra extern \"C\" in lib.rs and swapped TroubleKindTag discriminants fail closed."""
        td, lang_copy, _ = self._make_fixture(include_aq=False)
        with td:
            lib = lang_copy / "rust_bridge/rust_crate/src/lib.rs"
            self._replace_exact(
                lib,
                "        pub fn aq_bridge_abi_version() -> u32;\n",
                "",
            )
            rc, data = run_validator(lang_copy, extra_args=["--fail-at-end"])
            self.assertNotEqual(rc, 0)
            codes = error_codes(data)
            self.assertIn("MISSING_RUST_EXTERN_C", codes)
            self.assertIn("RUST_EXTERN_COUNT_MISMATCH", codes)

        td2, lang_copy2, _ = self._make_fixture(include_aq=False)
        with td2:
            lib2 = lang_copy2 / "rust_bridge/rust_crate/src/lib.rs"
            self._replace_exact(
                lib2,
                "        pub fn aq_bridge_abi_version() -> u32;\n",
                "        pub fn aq_bridge_abi_version() -> u32;\n        pub fn aq_bridge_phantom_rust_only(x: u8) -> bool;\n",
            )
            rc2, data2 = run_validator(lang_copy2, extra_args=["--fail-at-end"])
            self.assertNotEqual(rc2, 0)
            self.assertIn("EXTRA_RUST_EXTERN_C", error_codes(data2))

        td3, lang_copy3, _ = self._make_fixture(include_aq=False)
        with td3:
            lib3 = lang_copy3 / "rust_bridge/rust_crate/src/lib.rs"
            self._replace_exact(
                lib3,
                "    NeedsWord = 12,\n    Consent = 13,",
                "    NeedsWord = 13,\n    Consent = 12,",
            )
            rc3, data3 = run_validator(lang_copy3)
            self.assertNotEqual(rc3, 0)
            self.assertIn("RUST_CRATE_ENUM_MISMATCH", error_codes(data3))


if __name__ == "__main__":
    unittest.main()
