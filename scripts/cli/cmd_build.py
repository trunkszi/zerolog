"""Configure the selected build tree and build explicit Ninja targets."""

import os

import typer

from .build_reuse import verify_build_reuse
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
    get_preset_toolchain_name,
)
from .toolchains import get_toolchain_root
from .utils import (
    _BUILD_DIR,
    _JOBS,
    _TARGETS,
    _VERBOSE,
    PROJECT_ROOT,
    _read_cmake_cache_value,
    configured_build_directory,
    find_clang_tool,
    get_build_concurrency,
    list_ninja_targets,
    ninja_executable_map,
    parse_targets,
    prepare_build_environment,
)


def _ensure_configured(
    preset,
    out,
    spec,
    *,
    build_dir=None,
    no_build=False,
    components=None,
    env_flags=None,
):
    external = build_dir if build_dir is not None else os.environ.get("DO_BUILD_DIR")
    directory = configured_build_directory(
        external if external else PROJECT_ROOT / "build" / preset
    )
    cache = directory / "CMakeCache.txt"
    requested = {
        spec.cmake_options[key]: value
        for key, value in (components or {}).items()
        if key in spec.cmake_options
    }
    if cache.is_file():
        enabled = {"ON", "TRUE", "1", "YES", "Y"}
        configured = all(
            (_read_cmake_cache_value(cache, key) or "").upper() in enabled
            if value
            else (_read_cmake_cache_value(cache, key) or "").upper() not in enabled
            for key, value in requested.items()
        )
        if external or no_build or configured:
            return directory
        if not directory.is_relative_to(PROJECT_ROOT.resolve()):
            raise ValueError(
                f"Cannot reconfigure an implicit build tree outside this checkout: {directory}"
            )
    elif no_build:
        raise ValueError(f"No configured build directory: {directory}")
    env = prepare_build_environment(directory, spec, preset)
    if env_flags:
        for key, value in env_flags.items():
            env[key] = f"{env.get(key, '')} {value}".strip()
    get_preset_toolchain_name(preset, spec)
    env.setdefault(
        "TOOLCHAIN_ROOT",
        str(get_toolchain_root(spec.tool_env_overrides.get("toolchain_root", ()))),
    )
    command = [
        "cmake",
        "--preset",
        preset,
        "-B",
        directory,
        "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
    ]
    for variable, value in requested.items():
        command.append(f"-D{variable}={'ON' if value else 'OFF'}")
    if variable := spec.vcpkg_concurrency_cache_var:
        command.append(f"-D{variable}={env['VCPKG_MAX_CONCURRENCY']}")
    out.run_command(command, cwd=PROJECT_ROOT, env=env)
    return directory


def _build_targets(
    directory, out, spec, preset, targets, parallel, verbose=False, *, all_targets=False
):
    if not targets and not all_targets:
        raise ValueError("No build targets selected")
    jobs = get_build_concurrency(spec, parallel)
    command = [
        "cmake",
        "--build",
        directory,
        "--parallel",
        str(jobs),
        "--target",
        *(("all",) if all_targets else targets),
    ]
    if verbose:
        command.append("--verbose")
    out.run_command(command, env=prepare_build_environment(directory, spec, preset))


def build_cmd(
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
    list_targets: bool = typer.Option(False, "--list"),
    all_targets: bool = typer.Option(False, "--all"),
    strip: bool = typer.Option(False, "--strip"),
    verbose: _VERBOSE = False,
):
    """Build named targets or list the available target names."""
    targets = parse_targets(target)
    if not targets and not list_targets and not all_targets:
        raise ValueError("Select build targets with -t, --list, or --all")
    if targets and all_targets:
        raise ValueError("Choose -t or --all")
    spec = load_repo_spec()
    name = _resolve_mode(
        spec, compiler, preset, debug, dev, sanitizer, relwithdebinfo, full, dpdk
    )
    directory = _ensure_configured(name, ctx.obj, spec, build_dir=build_dir)
    available = dict(list_ninja_targets(directory))
    unknown = set(targets) - available.keys()
    if unknown:
        raise ValueError(f"Unknown build targets: {', '.join(sorted(unknown))}")
    if list_targets:
        ctx.obj.table(
            "Build targets",
            ["Name", "Kind"],
            [(k, v) for k, v in available.items() if not targets or k in targets],
        )
        return

    executable_map = ninja_executable_map(directory) if strip else {}
    strip_paths = [executable_map[t] for t in targets if t in executable_map]
    if strip and all_targets:
        strip_paths = list(executable_map.values())
    tool = find_clang_tool("llvm-strip", spec) if strip else None
    if strip and (not strip_paths or tool is None):
        raise ValueError("--strip requires an executable target and llvm-strip")
    _build_targets(
        directory,
        ctx.obj,
        spec,
        name,
        targets,
        parallel,
        verbose,
        all_targets=all_targets,
    )
    if spec.verify_build_reuse_enabled:
        verify_build_reuse(directory)
    for binary in strip_paths:
        if binary.is_file():
            ctx.obj.run_command([tool, "--strip-debug", binary])
        elif not all_targets:
            raise ValueError(f"Executable not found after build: {binary}")
