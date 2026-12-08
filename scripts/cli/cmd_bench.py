"""Build and run selected benchmark executables."""

import typer

from .cmd_build import _build_targets, _ensure_configured
from .engine_contract import load_repo_spec
from .preset import (
    _COMPILER,
    _DEBUG,
    _DEV,
    _DPDK,
    _FULL,
    _PRESET,
    _RELWITHDEBINFO,
    _SANITIZER,
    _resolve_mode,
)
from .utils import (
    _BUILD_DIR,
    _JOBS,
    _TARGETS,
    _VERBOSE,
    _runtime_command,
    ninja_executable_map,
    parse_targets,
    runtime_execution_context,
)


def bench_cmd(
    ctx: typer.Context,
    target: _TARGETS = None,
    build_dir: _BUILD_DIR = None,
    preset: _PRESET = None,
    compiler: _COMPILER = None,
    debug: _DEBUG = False,
    dev: _DEV = False,
    sanitizer: _SANITIZER = "asan-ubsan",
    relwithdebinfo: _RELWITHDEBINFO = False,
    full: _FULL = False,
    dpdk: _DPDK = False,
    parallel: _JOBS = None,
    filter_pattern: str | None = typer.Option(None, "--filter"),
    list_targets: bool = typer.Option(False, "--list"),
    all_targets: bool = typer.Option(False, "--all"),
    verbose: _VERBOSE = False,
):
    """Run named benchmark targets with an optional benchmark filter."""
    targets = parse_targets(target)
    if not targets and not list_targets and not all_targets:
        raise ValueError("Select benchmark targets with -t, --list, or --all")
    if targets and all_targets:
        raise ValueError("Choose -t or --all")
    spec = load_repo_spec()
    name = _resolve_mode(
        spec, compiler, preset, debug, dev, sanitizer, relwithdebinfo, full, dpdk
    )
    directory = _ensure_configured(
        name,
        ctx.obj,
        spec,
        build_dir=build_dir,
        components={"bench": True},
    )
    available = {
        k: p
        for k, p in ninja_executable_map(directory).items()
        if "bench" in k.lower() or "benches" in p.relative_to(directory).parts
    }
    if list_targets:
        ctx.obj.table("Benchmarks", ["Target"], [[key] for key in sorted(available)])
        return
    targets = sorted(available) if all_targets else targets
    if not targets or set(targets) - available.keys():
        raise ValueError(
            f"Unknown or empty benchmark selection; available: {', '.join(sorted(available))}"
        )
    _build_targets(directory, ctx.obj, spec, name, targets, parallel, verbose)
    extra = [f"--benchmark_filter={filter_pattern}"] if filter_pattern else []
    with runtime_execution_context(directory, spec) as env:
        for selected in targets:
            ctx.obj.run_command(
                _runtime_command([available[selected], *extra], spec), env=env
            )
