"""Allowlisted discovery of cleanable Windows temp, browser, GPU, and dev cache targets."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from core.config import TargetDefinition
from core.win_shell import get_fixed_drives


def _dedupe_existing_or_known(paths: list[Path]) -> tuple[Path, ...]:
    """Deduplicate paths case-insensitively while preserving order."""
    seen: set[str] = set()
    out: list[Path] = []
    for p in paths:
        norm = os.path.normcase(os.path.abspath(str(p)))
        if norm not in seen:
            seen.add(norm)
            out.append(p)
    return tuple(out)


def _chromium_cache_paths(user_data_dir: Path) -> tuple[Path, ...]:
    """Return Cache, Code Cache, and GPUCache paths across all Chromium profiles."""
    if not user_data_dir.is_dir():
        return ()
    cache_names = ("Cache", "Code Cache", "GPUCache")
    found: list[Path] = []
    try:
        for entry in os.scandir(user_data_dir):
            if not entry.is_dir(follow_symlinks=False):
                continue
            if entry.name == "Default" or entry.name.startswith("Profile "):
                profile_dir = Path(entry.path)
                for sub in cache_names:
                    candidate = profile_dir / sub
                    if candidate.is_dir():
                        found.append(candidate)
    except OSError:
        return ()
    return tuple(found)


def _firefox_cache_paths(profiles_root: Path) -> tuple[Path, ...]:
    """Return cache2 paths across all Mozilla Firefox profiles."""
    if not profiles_root.is_dir():
        return ()
    found: list[Path] = []
    try:
        for entry in os.scandir(profiles_root):
            if entry.is_dir(follow_symlinks=False):
                candidate = Path(entry.path) / "cache2"
                if candidate.is_dir():
                    found.append(candidate)
    except OSError:
        return ()
    return tuple(found)


def resolve_targets(env: Mapping[str, str] | None = None) -> list[TargetDefinition]:
    """Build the hardcoded allowlisted target definitions from environment variables."""
    environ = env if env is not None else os.environ
    user_profile = Path(environ.get("USERPROFILE") or str(Path.home()))
    local_app_data = Path(environ.get("LOCALAPPDATA") or (user_profile / "AppData" / "Local"))
    roaming_app_data = Path(environ.get("APPDATA") or (user_profile / "AppData" / "Roaming"))
    system_root = Path(environ.get("SystemRoot") or environ.get("WINDIR") or r"C:\Windows")
    program_data = Path(environ.get("ProgramData") or r"C:\ProgramData")

    temp_candidates: list[Path] = []
    for var in ("TEMP", "TMP"):
        val = environ.get(var, "").strip()
        if val:
            temp_candidates.append(Path(val))
    temp_candidates.append(local_app_data / "Temp")
    user_temp_paths = _dedupe_existing_or_known(temp_candidates)

    cargo_home = Path(environ.get("CARGO_HOME") or (user_profile / ".cargo"))
    pip_cache = Path(environ.get("PIP_CACHE_DIR") or (local_app_data / "pip" / "Cache"))
    uv_cache = Path(environ.get("UV_CACHE_DIR") or (local_app_data / "uv" / "cache"))
    npm_cache_env = environ.get("NPM_CONFIG_CACHE", "").strip()
    npm_paths = (
        [Path(npm_cache_env)]
        if npm_cache_env
        else [local_app_data / "npm-cache", roaming_app_data / "npm-cache"]
    )

    # ---- More developer caches -------------------------------------------------------
    gradle_home = Path(environ.get("GRADLE_USER_HOME") or (user_profile / ".gradle"))
    nuget_packages = Path(environ.get("NUGET_PACKAGES") or (user_profile / ".nuget" / "packages"))
    yarn_env = environ.get("YARN_CACHE_FOLDER", "").strip()
    yarn_paths = (
        [Path(yarn_env)]
        if yarn_env
        else [local_app_data / "Yarn" / "Cache", local_app_data / "Yarn" / "Berry" / "cache"]
    )
    gopath_first = (environ.get("GOPATH", "").split(os.pathsep)[0] or "").strip()
    go_mod_cache = Path(
        environ.get("GOMODCACHE") or (Path(gopath_first) if gopath_first else user_profile / "go") / "pkg" / "mod"
    )
    go_build_cache = Path(environ.get("GOCACHE") or (local_app_data / "go-build"))

    pnpm_env = (environ.get("npm_config_store_dir") or environ.get("NPM_CONFIG_STORE_DIR") or "").strip()
    # pnpm's default store is %LOCALAPPDATA%\pnpm\store, but projects on another drive
    # get <drive>:\.pnpm-store so hard links can work.
    pnpm_paths = (
        [Path(pnpm_env)]
        if pnpm_env
        else [local_app_data / "pnpm" / "store"] + [d / ".pnpm-store" for d in get_fixed_drives()]
    )

    conda_env = (environ.get("CONDA_PKGS_DIRS") or "").strip()
    conda_roots = [user_profile / d for d in ("miniconda3", "anaconda3", "miniforge3", "mambaforge")]
    conda_pkgs = (
        [Path(p.strip()) for p in conda_env.split(",") if p.strip()]
        if conda_env
        else [r / "pkgs" for r in conda_roots] + [user_profile / ".conda" / "pkgs"]
    )
    # conda is often not on PATH on Windows (only inside Anaconda Prompt), so also look
    # in the installs the pkgs folders belong to.
    conda_exes = tuple(
        c for r in conda_roots for c in (r / "Scripts" / "conda.exe", r / "condabin" / "conda.bat")
    )

    targets: list[TargetDefinition] = [
        # Tier 1: Core Temp & Trash
        TargetDefinition(
            id="user_temp",
            name="User Temp (%TEMP%)",
            tier=1,
            description="Temporary installer extracts and app scratch files older than your age cutoff.",
            kind="directory",
            paths=user_temp_paths,
            requires_admin=False,
            respect_age_filter=True,
            default_selected=True,
        ),
        TargetDefinition(
            id="recycle_bin",
            name="Windows Recycle Bin",
            tier=1,
            description="Deleted items currently waiting in the Recycle Bin across local drives.",
            kind="recycle_bin",
            requires_admin=False,
            respect_age_filter=False,
            default_selected=True,
        ),
        TargetDefinition(
            id="user_crash_dumps",
            name="User Crash Dumps",
            tier=1,
            description="Local application crash dump files in %LOCALAPPDATA%\\CrashDumps.",
            kind="directory",
            paths=(local_app_data / "CrashDumps",),
            requires_admin=False,
            respect_age_filter=True,
            default_selected=True,
        ),
        # Tier 2: Windows & System Caches
        TargetDefinition(
            id="win_thumb_cache",
            name="Windows Thumbnail & Icon Cache",
            tier=2,
            description="Unlocked Explorer thumbnail and icon cache databases (rebuilt automatically).",
            kind="glob_files",
            paths=(local_app_data / "Microsoft" / "Windows" / "Explorer",),
            file_globs=("thumbcache_*.db", "iconcache_*.db"),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
        ),
        TargetDefinition(
            id="win_temp",
            name="Windows System Temp",
            tier=2,
            description="System-wide installer and service temp leftovers in C:\\Windows\\Temp.",
            kind="directory",
            paths=(system_root / "Temp",),
            requires_admin=True,
            respect_age_filter=True,
            default_selected=False,
        ),
        TargetDefinition(
            id="windows_update_dl",
            name="Windows Update Download Cache",
            tier=2,
            description="Superseded Windows Update downloads in SoftwareDistribution\\Download.",
            kind="directory",
            paths=(system_root / "SoftwareDistribution" / "Download",),
            requires_admin=True,
            respect_age_filter=False,
            default_selected=False,
        ),
        TargetDefinition(
            id="delivery_opt_cache",
            name="Delivery Optimization Cache",
            tier=2,
            description="Windows P2P update cache inside NetworkService DeliveryOptimization.",
            kind="directory",
            paths=(
                system_root
                / "ServiceProfiles"
                / "NetworkService"
                / "AppData"
                / "Local"
                / "Microsoft"
                / "Windows"
                / "DeliveryOptimization"
                / "Cache",
            ),
            requires_admin=True,
            respect_age_filter=False,
            default_selected=False,
        ),
        TargetDefinition(
            id="wer_reports",
            name="Windows Error Reporting Archives",
            tier=2,
            description="Archived Windows Error Reporting crash logs in ProgramData.",
            kind="directory",
            paths=(
                program_data / "Microsoft" / "Windows" / "WER" / "ReportArchive",
                program_data / "Microsoft" / "Windows" / "WER" / "ReportQueue",
            ),
            requires_admin=True,
            respect_age_filter=False,
            default_selected=False,
        ),
        # Tier 3: Browser, App & GPU Caches
        TargetDefinition(
            id="chrome_cache",
            name="Google Chrome Cache",
            tier=3,
            description="Web, Code, and GPU caches across all Chrome profiles (keeps cookies & logins).",
            kind="directory",
            paths=_chromium_cache_paths(local_app_data / "Google" / "Chrome" / "User Data"),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
            app_label="Chrome",
            process_names=("chrome.exe",),
        ),
        TargetDefinition(
            id="edge_cache",
            name="Microsoft Edge Cache",
            tier=3,
            description="Web, Code, and GPU caches across all Edge profiles (keeps cookies & logins).",
            kind="directory",
            paths=_chromium_cache_paths(local_app_data / "Microsoft" / "Edge" / "User Data"),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
            app_label="Edge",
            process_names=("msedge.exe",),
        ),
        TargetDefinition(
            id="brave_cache",
            name="Brave Browser Cache",
            tier=3,
            description="Web, Code, and GPU caches across all Brave profiles (keeps cookies & logins).",
            kind="directory",
            paths=_chromium_cache_paths(
                local_app_data / "BraveSoftware" / "Brave-Browser" / "User Data"
            ),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
            app_label="Brave",
            process_names=("brave.exe",),
        ),
        TargetDefinition(
            id="firefox_cache",
            name="Mozilla Firefox Cache",
            tier=3,
            description="Disk cache across all Firefox profiles (keeps bookmarks & logins).",
            kind="directory",
            paths=_firefox_cache_paths(local_app_data / "Mozilla" / "Firefox" / "Profiles"),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
            app_label="Firefox",
            process_names=("firefox.exe",),
        ),
        TargetDefinition(
            id="vscode_cache",
            name="VS Code Caches",
            tier=3,
            description="VS Code Cache, CachedData, and CachedExtensionVSIXs.",
            kind="directory",
            paths=(
                roaming_app_data / "Code" / "Cache",
                roaming_app_data / "Code" / "CachedData",
                roaming_app_data / "Code" / "CachedExtensionVSIXs",
            ),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
            app_label="VS Code",
            process_names=("code.exe",),
        ),
        TargetDefinition(
            id="discord_cache",
            name="Discord Cache",
            tier=3,
            description="Discord Cache, Code Cache, and GPUCache.",
            kind="directory",
            paths=(
                roaming_app_data / "discord" / "Cache",
                roaming_app_data / "discord" / "Code Cache",
                roaming_app_data / "discord" / "GPUCache",
            ),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
            app_label="Discord",
            process_names=("discord.exe",),
        ),
        TargetDefinition(
            id="gpu_shader_cache",
            name="GPU & DirectX Shader Caches",
            tier=3,
            description="DirectX, NVIDIA, and AMD compiled shader caches (regenerated when needed).",
            kind="directory",
            paths=(
                local_app_data / "D3DSCache",
                local_app_data / "NVIDIA" / "DXCache",
                local_app_data / "NVIDIA" / "GLCache",
                local_app_data / "AMD" / "DxCache",
            ),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
        ),
        # Tier 4: Developer & Package Caches
        TargetDefinition(
            id="pip_cache",
            name="Python pip Cache",
            tier=4,
            description="Downloaded Python wheel and sdist cache (PIP_CACHE_DIR or default).",
            kind="directory",
            paths=(pip_cache,),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
        ),
        TargetDefinition(
            id="uv_cache",
            name="Python uv Cache",
            tier=4,
            description="uv package cache (UV_CACHE_DIR or default).",
            kind="directory",
            paths=(uv_cache,),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
        ),
        TargetDefinition(
            id="cargo_cache",
            name="Rust Cargo Registry Cache",
            tier=4,
            description="Downloaded .crate tarballs in CARGO_HOME\\registry\\cache.",
            kind="directory",
            paths=(cargo_home / "registry" / "cache",),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
        ),
        TargetDefinition(
            id="npm_cache",
            name="Node npm Cache",
            tier=4,
            description="npm package tarball cache (NPM_CONFIG_CACHE or default).",
            kind="directory",
            paths=_dedupe_existing_or_known(npm_paths),
            requires_admin=False,
            respect_age_filter=False,
            default_selected=False,
        ),
        TargetDefinition(
            id="yarn_cache",
            name="Yarn Cache",
            tier=4,
            description="Yarn package cache, Classic and Berry (YARN_CACHE_FOLDER or default). Projects re-download on next install.",
            kind="directory",
            paths=_dedupe_existing_or_known(yarn_paths),
        ),
        TargetDefinition(
            id="pnpm_store",
            name="pnpm Store (unused packages)",
            tier=4,
            description="Packages no project links to any more. Cleaned with pnpm's own “pnpm store prune”, so projects keep working.",
            kind="tool_prune",
            paths=_dedupe_existing_or_known(pnpm_paths),
            tool="pnpm",
            tool_args=("store", "prune"),
            tool_per_path=True,
        ),
        TargetDefinition(
            id="gradle_cache",
            name="Gradle Caches",
            tier=4,
            description="Downloaded dependencies and build caches in GRADLE_USER_HOME\\caches. Gradle re-downloads what it needs.",
            kind="directory",
            paths=(gradle_home / "caches",),
            app_label="Gradle daemons or your Java IDE",
            process_names=("java.exe", "javaw.exe", "studio64.exe", "idea64.exe"),
        ),
        TargetDefinition(
            id="maven_repo",
            name="Maven Local Repository",
            tier=4,
            description="Downloaded artifacts in .m2\\repository. Anything you installed yourself with “mvn install” is here too and needs rebuilding.",
            kind="directory",
            paths=(user_profile / ".m2" / "repository",),
            app_label="your Java IDE",
            process_names=("idea64.exe", "eclipse.exe", "java.exe"),
        ),
        TargetDefinition(
            id="nuget_cache",
            name="NuGet Package Caches",
            tier=4,
            description="Global NuGet packages plus HTTP and plugin caches (same as “dotnet nuget locals all --clear”).",
            kind="directory",
            paths=_dedupe_existing_or_known(
                [nuget_packages, local_app_data / "NuGet" / "v3-cache", local_app_data / "NuGet" / "plugins-cache"]
            ),
            app_label="Visual Studio or dotnet",
            process_names=("devenv.exe", "dotnet.exe", "msbuild.exe"),
        ),
        TargetDefinition(
            id="go_mod_cache",
            name="Go Module Cache",
            tier=4,
            description="Downloaded Go modules in GOMODCACHE (same as “go clean -modcache”). Re-downloaded on next build.",
            kind="directory",
            paths=(go_mod_cache,),
        ),
        TargetDefinition(
            id="go_build_cache",
            name="Go Build Cache",
            tier=4,
            description="Compiled build outputs in GOCACHE (same as “go clean -cache”). The next build is slower once.",
            kind="directory",
            paths=(go_build_cache,),
        ),
        TargetDefinition(
            id="conda_pkgs",
            name="Conda Package Cache (unused)",
            tier=4,
            description="Downloaded package archives and packages no environment uses. Cleaned with “conda clean --all --yes”, so environments keep working.",
            kind="tool_prune",
            paths=_dedupe_existing_or_known(conda_pkgs),
            tool="conda",
            tool_args=("clean", "--all", "--yes"),
            tool_candidates=conda_exes,
        ),
    ]
    return targets


def get_target_map(env: Mapping[str, str] | None = None) -> dict[str, TargetDefinition]:
    """Return a target_id -> TargetDefinition lookup dictionary."""
    return {t.id: t for t in resolve_targets(env=env)}
