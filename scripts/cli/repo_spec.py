"""Development commands supported by zerolog."""

from .engine_contract import RepoSpec
from .verify_hooks import zerolog_verify_hook

REPO_SPEC = RepoSpec(
    name="zerolog",
    description="Build and verify the zerolog C++26 logging library.",
    cmake_options={"tests": "ZEROLOG_BUILD_TESTS", "bench": "ZEROLOG_BUILD_BENCHES"},
    sanitizer_cache_var="ZEROLOG_ENABLE_SANITIZERS",
    toolchain_cache_var="ZEROLOG_TOOLCHAIN_NAME",
    supported_sanitizers=("asan-ubsan",),
    supports_relwithdebinfo=False,
    isolate_runtime_shm=False,
    tool_env_overrides={
        "clang-tidy": ("ZEROLOG_CLANG_TIDY_BIN",),
        "toolchain_root": ("ZEROLOG_TOOLCHAIN_ROOT",),
    },
    format_roots=("include", "src", "tests", "benches", "examples"),
    doc_default_paths=("README.md", "README.zh-CN.md"),
    verify_hook=zerolog_verify_hook,
)
