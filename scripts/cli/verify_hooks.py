"""Run selected native codegen or Tier 2 audits."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .commands import tier2
from .engine_contract import VerifyGateResult, VerifyRequest
from .utils import prepare_build_environment

_PROBES = (
    "abi_sys",
    "ring_registry",
    "encode_format",
    "producer_consumer",
    "sink",
    "hot_path",
)
_TESTS = {f"zerolog_{probe}_codegen": probe for probe in _PROBES}
_TIER1 = ("tier1", "abi", "asm", "mca", "size")
_TIER2 = ("tier2", "gem5", "pmu")
_HARNESS = "zerolog_gem5_harness"


def _build(req, targets, env):
    if not req.no_build:
        req.out.run_command(
            [
                "cmake",
                "--build",
                req.build_dir,
                "--parallel",
                str(req.jobs),
                "--target",
                *targets,
            ],
            cwd=req.project_root,
            env=env,
        )


def _audit_codegen(req):
    tests = tuple(_TESTS)
    if req.list_only:
        req.out.table(
            "Codegen audits",
            ("Probe", "CTest"),
            [(_TESTS[test], test) for test in tests],
        )
        return {"tests": tests}

    if req.targets:
        selected = req.targets
    elif req.probes:
        selected = tuple(f"zerolog_{name}_codegen" for name in req.probes)
    elif req.all_targets:
        selected = tests
    else:
        raise ValueError("Select -t, --probe, --all, or --list for native codegen")
    if missing := sorted(set(selected) - set(_TESTS)):
        raise ValueError(f"Unknown codegen selection: {', '.join(missing)}")

    targets = []
    for test in selected:
        target = f"zerolog_{_TESTS[test]}_probes"
        targets.extend((target, f"{target}_ir"))
    env = prepare_build_environment(req.build_dir, preset=req.preset)
    _build(req, targets, env)
    selector = "|".join(map(re.escape, selected))
    req.out.run_command(
        [
            "ctest",
            "--test-dir",
            req.build_dir,
            "-R",
            f"^({selector})$" if len(selected) > 1 else f"^{selector}$",
            "--output-on-failure",
            "--no-tests=error",
            "-j",
            "2",
        ],
        cwd=req.project_root,
        env=env,
    )
    return {"tests": selected}


def _audit_tier2(req):
    if req.list_only:
        req.out.table("Tier 2 audits", ("Probe", "Target"), [(tier2.PROBE, _HARNESS)])
        return {"probe": tier2.PROBE}
    if not (
        req.all_targets or req.probes == (tier2.PROBE,) or req.targets == (_HARNESS,)
    ):
        raise ValueError(
            f"Select --probe {tier2.PROBE}, -t {_HARNESS}, or --all for Tier 2"
        )
    if req.gate in ("tier2", "pmu") and req.core != int(tier2.PMU_CORE):
        raise ValueError(f"The PMU audit is configured for core {tier2.PMU_CORE}")

    env = prepare_build_environment(req.build_dir, preset=req.preset)
    _build(req, (_HARNESS,), env)
    binary = req.build_dir / _HARNESS
    if not binary.is_file():
        raise RuntimeError(f"Missing Tier 2 harness: {binary}")

    report = {}
    if req.gate in ("tier2", "gem5"):
        width = tier2.slot_width()
        with TemporaryDirectory(prefix="gem5-", dir=req.build_dir) as temporary:
            samples = []
            for n, marker in tier2.POINTS:
                point = Path(temporary) / marker
                point.mkdir()
                stats = tier2.run_gem5_point(binary, marker, point)
                samples.append((n, tier2.parse_roi(stats)))
        report["linearity"] = tier2.audit_samples(samples, width)["linearity"]
    if req.gate in ("tier2", "pmu"):
        report["hardware_cycles"] = tier2.collect_hardware_tma(binary)["cycles"]
    return report


def zerolog_verify_hook(req: VerifyRequest) -> VerifyGateResult:
    if req.gate in _TIER1:
        summary = _audit_codegen(req)
    elif req.gate in _TIER2:
        summary = _audit_tier2(req)
    else:
        raise ValueError(f"Unknown verification gate: {req.gate}")
    return VerifyGateResult(req.gate, req.preset, str(req.build_dir), summary=summary)
