from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cli import codegen_audit
from cli.engine_contract import VerifyRequest
from cli.repo_spec import REPO_SPEC
from cli.utils import find_clang_tool, get_toolchain_root
from cli.verify_hooks import zerolog_verify_hook


def test_repo_policy(monkeypatch, tmp_path):
    assert REPO_SPEC.name == "zerolog"
    assert REPO_SPEC.cmake_options == {
        "tests": "ZEROLOG_BUILD_TESTS",
        "bench": "ZEROLOG_BUILD_BENCHES",
    }
    assert REPO_SPEC.sanitizer_cache_var == "ZEROLOG_ENABLE_SANITIZERS"
    assert REPO_SPEC.toolchain_cache_var == "ZEROLOG_TOOLCHAIN_NAME"
    assert REPO_SPEC.supported_sanitizers == ("asan-ubsan",)
    assert not REPO_SPEC.supports_relwithdebinfo
    assert not REPO_SPEC.isolate_runtime_shm
    assert REPO_SPEC.format_roots == ("include", "src", "tests", "benches", "examples")
    assert REPO_SPEC.doc_default_paths == ("README.md", "README.zh-CN.md")
    assert REPO_SPEC.verify_hook is zerolog_verify_hook
    tidy = tmp_path / "clang-tidy"
    tidy.touch(mode=0o755)
    monkeypatch.delenv("TOOLCHAIN_ROOT", raising=False)
    monkeypatch.delenv("UARCH_TOOLCHAIN_ROOT", raising=False)
    monkeypatch.delenv("CLANG_TIDY_BIN", raising=False)
    monkeypatch.setenv("ZEROLOG_CLANG_TIDY_BIN", str(tidy))
    monkeypatch.setenv("ZEROLOG_TOOLCHAIN_ROOT", str(tmp_path))
    assert Path(find_clang_tool("clang-tidy", REPO_SPEC)) == tidy
    assert (
        Path(get_toolchain_root(REPO_SPEC.tool_env_overrides["toolchain_root"]))
        == tmp_path
    )


def test_codegen_bridge_parses_objects(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3]))
    audit = Mock()
    monkeypatch.setattr("scripts.cli.commands.core.audit", audit)
    codegen_audit.main(
        [
            "verify",
            "--tier",
            "1",
            "--object",
            "a.o",
            "b.o",
            "--gates",
            "probe.cc",
            "--ir",
            "probe.ll",
        ]
    )
    assert [call.args for call in audit.call_args_list] == [
        ("a.o", "probe.cc", "probe.ll"),
        ("b.o", "probe.cc", "probe.ll"),
    ]
    with pytest.raises(SystemExit):
        codegen_audit.main(
            ["verify", "--tier", "2", "--object", "a.o", "--gates", "probe.cc"]
        )


@pytest.mark.parametrize(
    "selection", [{"targets": ("zerolog_hot_path_codegen",)}, {"probes": ("hot_path",)}]
)
def test_verify_builds_selected_probe(tmp_path, selection):
    out = SimpleNamespace(run_command=Mock())
    result = zerolog_verify_hook(
        VerifyRequest(
            tmp_path,
            tmp_path,
            "clang-glibc-debug",
            "tier1",
            jobs=5,
            out=out,
            **selection,
        )
    )
    build, test = [call.args[0] for call in out.run_command.call_args_list]
    assert build == [
        "cmake",
        "--build",
        tmp_path,
        "--parallel",
        "5",
        "--target",
        "zerolog_hot_path_probes",
        "zerolog_hot_path_probes_ir",
    ]
    assert test == [
        "ctest",
        "--test-dir",
        tmp_path,
        "-R",
        "^zerolog_hot_path_codegen$",
        "--output-on-failure",
        "--no-tests=error",
        "-j",
        "2",
    ]
    assert result.summary["tests"] == ("zerolog_hot_path_codegen",)


def test_verify_lists_and_rejects_unknown(tmp_path):
    out = SimpleNamespace(table=Mock(), run_command=Mock())
    listed = zerolog_verify_hook(
        VerifyRequest(
            tmp_path, tmp_path, "clang-glibc-debug", "tier1", list_only=True, out=out
        )
    )
    assert len(listed.summary["tests"]) == 6
    with pytest.raises(ValueError, match="Unknown"):
        zerolog_verify_hook(
            VerifyRequest(
                tmp_path,
                tmp_path,
                "clang-glibc-debug",
                "tier1",
                targets=("unknown",),
                out=out,
            )
        )
    out.run_command.assert_not_called()


def test_compatibility_entrypoint():
    root = Path(__file__).resolve().parents[3]
    assert (root / "zerolog").readlink() == Path("do")


def test_gem5_builds_only_the_selected_harness(tmp_path, monkeypatch):
    from cli.verify_hooks import tier2

    harness = tmp_path / "zerolog_gem5_harness"
    harness.touch()
    simulation = Mock(return_value="stats")
    counters = {"linearity": {"drift": 0.01}}
    monkeypatch.setattr(tier2, "slot_width", lambda: 6)
    monkeypatch.setattr(tier2, "run_gem5_point", simulation)
    monkeypatch.setattr(tier2, "parse_roi", lambda _: {})
    monkeypatch.setattr(tier2, "audit_samples", lambda samples, width: counters)
    pmu = Mock()
    monkeypatch.setattr(tier2, "collect_hardware_tma", pmu)
    out = SimpleNamespace(run_command=Mock())
    result = zerolog_verify_hook(
        VerifyRequest(
            tmp_path,
            tmp_path,
            "clang-glibc-debug",
            "gem5",
            probes=(tier2.PROBE,),
            jobs=5,
            out=out,
        )
    )
    assert out.run_command.call_args.args[0] == [
        "cmake",
        "--build",
        tmp_path,
        "--parallel",
        "5",
        "--target",
        harness.name,
    ]
    assert simulation.call_count == len(tier2.POINTS)
    assert len({call.args[2] for call in simulation.call_args_list}) == len(
        tier2.POINTS
    )
    assert result.summary == counters
    pmu.assert_not_called()
