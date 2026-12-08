"""Check or format the C++ files owned by repository policy."""

from typing import Annotated

import typer

from .engine_contract import load_repo_spec
from .utils import PROJECT_ROOT, _capture, _cpp_files, find_clang_tool


def format_cmd(
    ctx: typer.Context,
    paths: Annotated[list[str] | None, typer.Argument()] = None,
    check: bool = typer.Option(False, "--check"),
    incremental: bool = typer.Option(False, "--incremental"),
    all_sources: bool = typer.Option(False, "--all"),
):
    """Check formatting or apply clang-format to selected sources."""
    if not (paths or check or incremental or all_sources):
        raise ValueError("Select source paths, --check, --incremental, or --all")
    spec = load_repo_spec()
    tool = find_clang_tool("clang-format", spec)
    if not tool:
        raise ValueError("clang-format is unavailable")
    files = _cpp_files(
        paths
        or [
            PROJECT_ROOT / name
            for name in spec.format_roots
            if (PROJECT_ROOT / name).is_dir()
        ]
    )
    if incremental:
        changed = _capture(["git", "diff", "--name-only", "-z", "HEAD"]).split("\0")
        changed += _capture(
            ["git", "ls-files", "--others", "--exclude-standard", "-z"]
        ).split("\0")
        selected = {(PROJECT_ROOT / name).resolve() for name in changed if name}
        files = [path for path in files if path.resolve() in selected]
    if not files and not incremental:
        raise ValueError("No C++ files selected")
    for offset in range(0, len(files), 64):
        flags = ["--dry-run", "--Werror"] if check else ["-i"]
        ctx.obj.run_command([tool, *flags, *files[offset : offset + 64]])
    ctx.obj.info(f"{'Checked' if check else 'Formatted'} {len(files)} C++ files")
