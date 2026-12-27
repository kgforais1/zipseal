"""Build the Microsoft Store MSIX for zipseal-gui (plan: Windows Store MSIX).

Chunk 1 provides the public Store identity, manifest rendering, the Store
version mapping and staging of the frozen app plus assets. Packing with
Windows' makeappx lives here too; workflow wiring and the install smoke land
in the next chunk.

Public identity values live in `packaging/windows/store-identity.json`; they
are not secrets, but every character and case must match Partner Center. No
placeholder identity is accepted at build time.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from xml.sax.saxutils import escape

PACKAGING_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGING_DIR.parent
MANIFEST_TEMPLATE = PACKAGING_DIR / "windows" / "AppxManifest.xml"
DEFAULT_IDENTITY = PACKAGING_DIR / "windows" / "store-identity.json"
PYPROJECT = REPO_ROOT / "pyproject.toml"
DEFAULT_ICONS_DIR = REPO_ROOT / "build" / "icons"
DEFAULT_DIST_ROOT = REPO_ROOT / "dist"
BUILD_SCRIPT = PACKAGING_DIR / "build.py"
APP_PACKAGE_DIR = "zipseal-gui"
APP_EXECUTABLE = "zipseal-gui.exe"
DEFAULT_STAGE_ROOT = REPO_ROOT / "build" / "msix"

# Asset filenames inside the package; AppTileLogo.png is a Partner Center
# listing upload, not referenced by AppxManifest.xml.
PACKAGE_ASSETS = (
    "StoreLogo.png",
    "Square44x44Logo.png",
    "Square150x150Logo.png",
)
LISTING_ASSET = "AppTileLogo.png"

_REQUIRED_FIELDS = (
    "identity_name",
    "publisher",
    "publisher_display_name",
    "display_name",
    "description",
)
_IDENTITY_FIELDS = (*_REQUIRED_FIELDS, "application_id", "package_family_name")
_PLACEHOLDER_TOKENS = ("@@", "TODO", "PLACEHOLDER", "CHANGEME", "TBD")
_IDENTITY_NAME_RE = re.compile(r"[A-Za-z0-9._-]+")
_APPLICATION_ID_RE = re.compile(r"[A-Za-z0-9._-]+")
_PUBLISHER_RE = re.compile(
    r"CN=[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
)


@dataclass(frozen=True)
class StoreIdentity:
    identity_name: str
    publisher: str
    publisher_display_name: str
    display_name: str
    description: str
    application_id: str = "App"
    package_family_name: str = ""


TEST_IDENTITY = StoreIdentity(
    identity_name="Zipseal.Test",
    publisher=(
        "CN=11111111-1111-4111-8111-111111111111, "
        "OID.2.25.311729368913984317654407730594956997722=1"
    ),
    publisher_display_name="Zipseal Test",
    display_name="zipseal",
    description="zipseal test package",
)


def store_version(version: str) -> str:
    """Map SemVer X.Y.Z to (X+1).Y.Z.0, the Store-safe four-part version.

    The Store rejects a major version of 0. The +1 offset keeps 0.x project
    versions monotonic in the Store (0.4.0 -> 1.4.0.0, 1.0.0 -> 2.0.0.0);
    the fourth section must remain 0.
    """
    major, minor, patch = _version_numbers(version)
    return f"{major + 1}.{minor}.{patch}.0"


def _version_numbers(version: str) -> tuple[int, int, int]:
    parts = version.split(".")
    if len(parts) != 3 or not all(part.isascii() and part.isdigit() for part in parts):
        raise SystemExit(
            f"packaging/msix.py: version {version!r} must be three ASCII numbers X.Y.Z"
        )
    major, minor, patch = (int(part) for part in parts)
    if major > 65534 or minor > 65535 or patch > 65535:
        raise SystemExit(
            f"packaging/msix.py: version {version!r} is outside the MSIX range "
            "after the Store +1 major mapping"
        )
    return major, minor, patch


def _require_text(field: str, value: object, *, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"packaging/msix.py: identity field {field!r} must be a non-empty string")
    text = value.strip()
    upper = text.upper()
    if any(token in upper for token in _PLACEHOLDER_TOKENS) or "<" in text or ">" in text:
        raise SystemExit(
            f"packaging/msix.py: identity field {field!r} looks like a placeholder; "
            "record the real Partner Center value"
        )
    if pattern is not None and pattern.fullmatch(text) is None:
        raise SystemExit(f"packaging/msix.py: identity field {field!r} has invalid characters")
    return text


def load_identity(path: Path = DEFAULT_IDENTITY) -> StoreIdentity:
    """Read and validate the public Partner Center identity JSON."""
    try:
        data = json.loads(
            path.read_text(encoding="utf-8")  # NOSONAR: maintainer-supplied read-only identity JSON
        )
    except FileNotFoundError:
        raise SystemExit(
            f"packaging/msix.py: {path} is missing; record the Partner Center identity values"
        ) from None
    except (OSError, ValueError) as exc:
        raise SystemExit(f"packaging/msix.py: cannot read identity {path}: {exc}") from None
    if not isinstance(data, dict):
        raise SystemExit(f"packaging/msix.py: {path} must contain a JSON object")
    unknown = sorted(set(data) - set(_IDENTITY_FIELDS))
    if unknown:
        raise SystemExit(
            f"packaging/msix.py: {path} has unknown identity fields: {', '.join(unknown)}"
        )
    missing = [field for field in _REQUIRED_FIELDS if field not in data]
    if missing:
        raise SystemExit(
            f"packaging/msix.py: {path} is missing identity fields: {', '.join(missing)}"
        )
    identity_name = _require_text("identity_name", data["identity_name"], pattern=_IDENTITY_NAME_RE)
    publisher = _require_text("publisher", data["publisher"])
    if _PUBLISHER_RE.fullmatch(publisher) is None:
        raise SystemExit("packaging/msix.py: identity field 'publisher' must be CN=<Store GUID>")
    values = {
        "identity_name": identity_name,
        "publisher": publisher,
        "publisher_display_name": _require_text(
            "publisher_display_name", data["publisher_display_name"]
        ),
        "display_name": _require_text("display_name", data["display_name"]),
        "description": _require_text("description", data["description"]),
        "application_id": _require_text(
            "application_id", data.get("application_id", "App"), pattern=_APPLICATION_ID_RE
        ),
        "package_family_name": _require_text(
            "package_family_name",
            data.get("package_family_name", ""),
            pattern=_IDENTITY_NAME_RE,
        )
        if data.get("package_family_name")
        else "",
    }
    return StoreIdentity(**values)


def render_manifest(identity: StoreIdentity, version: str) -> str:
    """Fill the AppxManifest template with escaped identity fields and version."""
    template_path = MANIFEST_TEMPLATE
    try:
        template = template_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SystemExit(f"packaging/msix.py: cannot read {template_path}: {exc}") from None
    replacements = {
        "@@IDENTITY_NAME@@": identity.identity_name,
        "@@PUBLISHER@@": identity.publisher,
        "@@VERSION@@": store_version(version),
        "@@DISPLAY_NAME@@": identity.display_name,
        "@@PUBLISHER_DISPLAY_NAME@@": identity.publisher_display_name,
        "@@DESCRIPTION@@": identity.description,
        "@@APPLICATION_ID@@": identity.application_id,
    }
    rendered = template
    for placeholder, value in replacements.items():
        escaped = escape(value, {'"': "&quot;", "'": "&apos;"})
        rendered = rendered.replace(placeholder, escaped)
    leftover = sorted(set(re.findall(r"@@[A-Z_]+@@", rendered)))
    if leftover or "@@" in rendered:
        names = ", ".join(leftover) or "unmatched @@"
        raise SystemExit(f"packaging/msix.py: unknown manifest placeholders: {names}")
    return rendered


def _remove_stage(stage: Path) -> None:
    if stage.is_dir() and not stage.is_symlink():
        shutil.rmtree(stage)  # NOSONAR: stage is under fixed build/msix/<validated version>
    elif stage.exists() or stage.is_symlink():
        stage.unlink()  # NOSONAR: removes one stale staging entry only


def _overlaps(first: Path, second: Path) -> bool:
    left = os.path.normcase(str(first.resolve())).casefold()
    right = os.path.normcase(str(second.resolve())).casefold()
    try:
        common = os.path.commonpath([left, right])
    except ValueError:  # different Windows drives cannot overlap
        return False
    return common in (left, right)


def stage_package(
    *,
    version: str,
    app_dir: Path,
    identity: StoreIdentity,
    icons_dir: Path,
    stage_dir: Path | None = None,
) -> Path:
    """Stage the frozen tree, manifest and assets under build/msix/<version>/stage."""
    major, minor, patch = _version_numbers(version)
    safe_version = f"{major}.{minor}.{patch}"
    store_version(safe_version)
    if stage_dir is None:
        stage_dir = DEFAULT_STAGE_ROOT / safe_version / "stage"
    stage = stage_dir
    resolved_stage = stage.resolve()
    if resolved_stage == Path(resolved_stage.anchor):
        raise SystemExit(f"packaging/msix.py: refusing to use a filesystem root as stage: {stage}")
    for label, source in (("frozen app", app_dir), ("icons", icons_dir)):
        if _overlaps(stage.resolve(), source.resolve()):
            raise SystemExit(
                f"packaging/msix.py: stage directory {stage} overlaps {label} {source}"
            )
    if not app_dir.is_dir():
        raise SystemExit(f"packaging/msix.py: frozen app directory {app_dir} is missing")
    executable = app_dir / APP_EXECUTABLE
    if not executable.is_file():
        raise SystemExit(f"packaging/msix.py: {executable} is missing")
    assets_dir = icons_dir / "msix"
    missing_assets = [name for name in PACKAGE_ASSETS if not (assets_dir / name).is_file()]
    if missing_assets:
        names = ", ".join(missing_assets)
        raise SystemExit(f"packaging/msix.py: missing MSIX assets under {assets_dir}: {names}")
    _remove_stage(stage)
    try:
        stage.mkdir(parents=True)
        shutil.copytree(app_dir, stage / APP_PACKAGE_DIR)
        assets = stage / "Assets"
        assets.mkdir()
        for name in PACKAGE_ASSETS:
            shutil.copyfile(assets_dir / name, assets / name)
        (stage / "AppxManifest.xml").write_text(
            render_manifest(identity, safe_version), encoding="utf-8"
        )
    except BaseException:
        _remove_stage(stage)
        raise
    return stage


def _sdk_version_key(path: Path) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in path.parents[1].name.split("."))
    except ValueError:
        return (0,)


def find_makeappx(explicit: Path | None = None) -> Path:
    """Find makeappx.exe: explicit path or newest installed Windows SDK copy."""
    if explicit is not None:
        if not explicit.is_file():
            raise SystemExit(f"packaging/msix.py: makeappx not found at {explicit}")
        return explicit
    base = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    candidates = sorted(
        (base / "Windows Kits" / "10" / "bin").glob("*/x64/makeappx.exe"),
        key=_sdk_version_key,
    )
    if candidates:
        return candidates[-1]
    found = shutil.which("makeappx.exe") or shutil.which("makeappx")
    if found:
        return Path(found)
    raise SystemExit("packaging/msix.py: makeappx.exe was not found; install the Windows SDK")


def pack_package(
    *,
    stage: Path,
    output: Path,
    makeappx: Path | None = None,
) -> Path:
    """Pack a staged tree with makeappx, then atomically publish the .msix."""
    if not stage.is_dir():
        raise SystemExit(f"packaging/msix.py: stage directory {stage} is missing")
    if output.suffix.lower() != ".msix":
        raise SystemExit(f"packaging/msix.py: output {output} must end in .msix")
    tool = find_makeappx(makeappx)
    temporary = stage.parent / "out" / output.name
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.unlink(missing_ok=True)
    command = [str(tool), "pack", "/d", str(stage), "/p", str(temporary), "/o"]
    try:
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
        subprocess.run(  # NOSONAR: argument list, no shell; fixed SDK makeappx tool
            command, check=True, capture_output=True
        )
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise SystemExit(f"packaging/msix.py: makeappx could not run: {exc}") from None
    except subprocess.CalledProcessError as exc:
        temporary.unlink(missing_ok=True)
        detail = (exc.stderr or exc.stdout or b"").decode("utf-8", "replace").strip()
        last = detail.splitlines()[-1] if detail else f"exit status {exc.returncode}"
        raise SystemExit(f"packaging/msix.py: makeappx failed: {last}") from None
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        os.replace(
            temporary, output
        )  # NOSONAR: maintainer-supplied output path, .msix suffix checked
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise SystemExit(f"packaging/msix.py: cannot publish {output}: {exc}") from None
    return output


def _load_build() -> ModuleType:
    """Load packaging/build.py by path so version reading matches the freeze."""
    spec = importlib.util.spec_from_file_location("zipseal_packaging_build", BUILD_SCRIPT)
    if spec is None or spec.loader is None:
        raise SystemExit(f"packaging/msix.py: cannot load {BUILD_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_version() -> str:
    """Read the project version through build.py's single implementation."""
    return str(_load_build().read_version(PYPROJECT))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="msix.py",
        description="Stage the Microsoft Store MSIX of zipseal-gui.",
    )
    parser.add_argument("--version", help="project version (default: pyproject.toml)")
    parser.add_argument("--app-dir", type=Path, required=True, help="frozen zipseal-gui directory")
    parser.add_argument("--pack", action="store_true", help="also pack the .msix")
    parser.add_argument(
        "--test-identity",
        action="store_true",
        help="build the fixture test package instead of the Store identity",
    )
    args = parser.parse_args(argv)
    version = args.version or read_version()
    major, minor, patch = _version_numbers(version)
    safe_version = f"{major}.{minor}.{patch}"
    identity = TEST_IDENTITY if args.test_identity else load_identity(DEFAULT_IDENTITY)
    stage_dir = DEFAULT_STAGE_ROOT / safe_version / "test-stage" if args.test_identity else None
    stage = stage_package(
        version=safe_version,
        app_dir=args.app_dir,
        identity=identity,
        icons_dir=DEFAULT_ICONS_DIR,
        stage_dir=stage_dir,
    )
    print(
        f"packaging/msix.py: staged zipseal {safe_version} as Store "
        f"{store_version(safe_version)} in {stage}"
    )
    if args.pack:
        if args.test_identity:
            output = DEFAULT_STAGE_ROOT / safe_version / "zipseal-gui-test.msix"
        else:
            output = (
                DEFAULT_DIST_ROOT / safe_version / f"zipseal-gui-{safe_version}-windows-x64.msix"
            )
        packed = pack_package(stage=stage, output=output)
        print(f"packaging/msix.py: packed {packed}")


if __name__ == "__main__":
    main()
