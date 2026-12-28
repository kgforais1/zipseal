"""Tests for the Microsoft Store MSIX manifest, identity and staging."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, relative: str):
    path = REPO_ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_msix = _load("packaging_msix", "packaging/msix.py")
_icons = _load("packaging_icons", "packaging/icons.py")
_build = _load("packaging_build_for_msix", "packaging/build.py")

IDENTITY = _msix.StoreIdentity(
    identity_name="KevinGrizzard.Zipseal",
    publisher="CN=2116AE5B-9FAC-41EB-A2B5-F1C493DC6CF7",
    publisher_display_name="Kevin Grizzard",
    display_name="zipseal",
    description="Write files and folders into AES-256 encrypted zips.",
    application_id="App",
)
NS = {
    "appx": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
}


def test_store_identity_json_is_complete_and_loads() -> None:
    identity = _msix.load_identity()
    assert identity.identity_name == "KevinGrizzard.Zipseal"
    assert identity.publisher == "CN=2116AE5B-9FAC-41EB-A2B5-F1C493DC6CF7"
    assert identity.publisher_display_name == "Kevin Grizzard"
    assert identity.display_name == "zipseal"
    assert identity.application_id == "App"
    assert identity.package_family_name == "KevinGrizzard.Zipseal_4kqm9gaf52bz4"


def test_store_version_mapping_is_monotonic_and_avoids_major_zero() -> None:
    assert _msix.store_version("0.4.0") == "1.4.0.0"
    assert _msix.store_version("0.4.1") == "1.4.1.0"
    assert _msix.store_version("1.0.0") == "2.0.0.0"
    assert _msix.store_version("2.3.4") == "3.3.4.0"
    versions = [_msix.store_version(v) for v in ("0.4.0", "0.4.1", "0.5.0", "1.0.0", "2.0.0")]
    as_tuples = [tuple(int(part) for part in version.split(".")) for version in versions]
    assert as_tuples == sorted(as_tuples) and len(set(as_tuples)) == len(as_tuples)
    assert all(version.endswith(".0") and not version.startswith("0.") for version in versions)


@pytest.mark.parametrize(
    "version",
    ["", "0", "0.4", "0.4.0.0", "v0.4.0", "0.4.0-rc1", "0.4.x", "0.4.0 ", "0.4.0\n"],
)
def test_store_version_rejects_non_three_number_versions(version: str) -> None:
    with pytest.raises(SystemExit, match="three ASCII numbers"):
        _msix.store_version(version)


@pytest.mark.parametrize("version", ["65535.0.0", "0.65536.0", "0.0.65536"])
def test_store_version_rejects_out_of_range_components(version: str) -> None:
    with pytest.raises(SystemExit, match="outside the MSIX range"):
        _msix.store_version(version)


def test_render_manifest_has_store_identity_and_full_trust_application() -> None:
    manifest = _msix.render_manifest(IDENTITY, "0.4.0")
    root = ET.fromstring(manifest)  # noqa: S314  # nosec B314 - trusted rendered template in this test
    identity = root.find("appx:Identity", NS)
    assert identity is not None
    assert identity.attrib == {
        "Name": "KevinGrizzard.Zipseal",
        "Publisher": "CN=2116AE5B-9FAC-41EB-A2B5-F1C493DC6CF7",
        "Version": "1.4.0.0",
        "ProcessorArchitecture": "x64",
    }
    properties = root.find("appx:Properties", NS)
    assert properties is not None
    assert properties.findtext("appx:DisplayName", namespaces=NS) == "zipseal"
    assert properties.findtext("appx:PublisherDisplayName", namespaces=NS) == "Kevin Grizzard"
    assert properties.findtext("appx:Logo", namespaces=NS) == r"Assets\StoreLogo.png"
    resource = root.find("appx:Resources/appx:Resource", NS)
    assert resource is not None
    assert resource.attrib == {"Language": "en-us"}
    family = root.find("appx:Dependencies/appx:TargetDeviceFamily", NS)
    assert family is not None
    assert family.attrib == {
        "Name": "Windows.Desktop",
        "MinVersion": "10.0.19041.0",
        "MaxVersionTested": "10.0.26100.0",
    }
    application = root.find("appx:Applications/appx:Application", NS)
    assert application is not None
    assert application.attrib == {
        "Id": "App",
        "Executable": r"zipseal-gui\zipseal-gui.exe",
        "EntryPoint": "Windows.FullTrustApplication",
    }
    visual = application.find("uap:VisualElements", NS)
    assert visual is not None
    assert visual.attrib["Square150x150Logo"] == r"Assets\Square150x150Logo.png"
    assert visual.attrib["Square44x44Logo"] == r"Assets\Square44x44Logo.png"
    assert visual.attrib["BackgroundColor"] == "transparent"
    capability = root.find("appx:Capabilities/rescap:Capability", NS)
    assert capability is not None
    assert capability.attrib == {"Name": "runFullTrust"}
    assert root.attrib.get("IgnorableNamespaces") is None
    assert [child.tag.split("}")[-1] for child in root] == [
        "Identity",
        "Properties",
        "Resources",
        "Dependencies",
        "Applications",
        "Capabilities",
    ]
    properties_tags = [child.tag.split("}")[-1] for child in properties]
    assert properties_tags == ["DisplayName", "PublisherDisplayName", "Description", "Logo"]


def test_render_manifest_escapes_xml_values() -> None:
    tricky = replace(
        IDENTITY,
        display_name="Zip & Seal <test>",
        publisher_display_name='A "B" & C',
        description="A & B < C > D",
    )
    root = ET.fromstring(_msix.render_manifest(tricky, "0.4.0"))  # noqa: S314  # nosec B314 - trusted rendered template in this test
    assert root.findtext("appx:Properties/appx:DisplayName", namespaces=NS) == "Zip & Seal <test>"
    assert root.findtext("appx:Properties/appx:PublisherDisplayName", namespaces=NS) == 'A "B" & C'
    assert root.findtext("appx:Properties/appx:Description", namespaces=NS) == "A & B < C > D"


def _write_identity(tmp_path: Path, **overrides: object) -> Path:
    data: dict[str, object] = {
        "identity_name": "KevinGrizzard.Zipseal",
        "publisher": "CN=2116AE5B-9FAC-41EB-A2B5-F1C493DC6CF7",
        "publisher_display_name": "Kevin Grizzard",
        "display_name": "zipseal",
        "description": "Write encrypted zips.",
        "application_id": "App",
    }
    data.update(overrides)
    path = tmp_path / "store-identity.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_load_identity_accepts_a_valid_file(tmp_path: Path) -> None:
    assert _msix.load_identity(_write_identity(tmp_path)) == IDENTITY.__class__(
        identity_name="KevinGrizzard.Zipseal",
        publisher="CN=2116AE5B-9FAC-41EB-A2B5-F1C493DC6CF7",
        publisher_display_name="Kevin Grizzard",
        display_name="zipseal",
        description="Write encrypted zips.",
        application_id="App",
    )


def test_load_identity_defaults_application_id(tmp_path: Path) -> None:
    path = _write_identity(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["application_id"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert _msix.load_identity(path).application_id == "App"


def test_load_identity_missing_file_fails(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="is missing; record the Partner Center identity"):
        _msix.load_identity(tmp_path / "missing.json")


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("identity_name", "TODO", "looks like a placeholder"),
        ("identity_name", "Kevin Grizzard", "invalid characters"),
        ("publisher", "CN=PLACEHOLDER", "looks like a placeholder"),
        ("publisher", "2116AE5B", "must be CN=<Store GUID>"),
        ("publisher", "CN=", "must be CN=<Store GUID>"),
        ("publisher", "CN=not-a-guid", "must be CN=<Store GUID>"),
        ("publisher_display_name", "", "non-empty string"),
        ("display_name", "  ", "non-empty string"),
        ("description", "<your description>", "looks like a placeholder"),
        ("application_id", "Bad App", "invalid characters"),
    ],
)
def test_load_identity_rejects_bad_values(
    tmp_path: Path, field: str, value: str, message: str
) -> None:
    with pytest.raises(SystemExit, match=message):
        _msix.load_identity(_write_identity(tmp_path, **{field: value}))


def test_load_identity_rejects_missing_unknown_and_non_object_json(tmp_path: Path) -> None:
    data_path = _write_identity(tmp_path)
    data = json.loads(data_path.read_text(encoding="utf-8"))
    del data["publisher"]
    data_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit, match="missing identity fields: publisher"):
        _msix.load_identity(data_path)

    data = json.loads(_write_identity(tmp_path).read_text(encoding="utf-8"))
    data["extra"] = "x"
    data_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit, match="unknown identity fields: extra"):
        _msix.load_identity(data_path)

    data_path.write_text("[]", encoding="utf-8")
    with pytest.raises(SystemExit, match="must contain a JSON object"):
        _msix.load_identity(data_path)

    data_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(SystemExit, match="cannot read identity"):
        _msix.load_identity(data_path)


def _fake_icons(tmp_path: Path) -> Path:
    icons_dir = tmp_path / "icons"
    assets = icons_dir / "msix"
    assets.mkdir(parents=True)
    for name, size in _icons.MSIX_ASSETS.items():
        (assets / name).write_bytes(f"{name}:{size}".encode())
    return icons_dir


def test_generate_msix_assets_uses_the_manifest_names(tmp_path: Path, monkeypatch) -> None:
    rendered_dir = tmp_path / "rendered"
    rendered_dir.mkdir()
    calls: list[tuple[int, ...]] = []

    def fake_render(svg, destination, resvg, sizes):  # type: ignore[no-untyped-def]
        calls.append(tuple(sizes))
        paths = {}
        for size in sizes:
            path = destination / _icons.png_name(size)
            destination.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"png-{size}".encode())
            paths[size] = path
        return paths

    monkeypatch.setattr(_icons, "render_pngs", fake_render)
    destination = _icons.generate_msix_assets(
        tmp_path / "x.svg", tmp_path / "build" / "icons", tmp_path / "resvg"
    )
    assert calls == [(44, 50, 150, 300)]
    for name, size in _icons.MSIX_ASSETS.items():
        assert (destination / name).read_bytes() == f"png-{size}".encode()
    assert not list(destination.glob("icon-*.png"))


def _fake_app(tmp_path: Path) -> Path:
    app_dir = tmp_path / "dist" / "0.4.0" / "zipseal-gui"
    app_dir.mkdir(parents=True)
    (app_dir / "zipseal-gui.exe").write_bytes(b"MZ fake exe")
    (app_dir / "_internal").mkdir()
    (app_dir / "_internal" / "python.dll").write_bytes(b"dll")
    return app_dir


def test_stage_package_copies_frozen_tree_manifest_and_assets(tmp_path: Path) -> None:
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    stage = _msix.stage_package(
        version="0.4.0",
        app_dir=app_dir,
        identity=IDENTITY,
        icons_dir=icons_dir,
        stage_dir=tmp_path / "stage",
    )
    assert (stage / "AppxManifest.xml").is_file()
    assert (stage / "zipseal-gui" / "zipseal-gui.exe").read_bytes() == b"MZ fake exe"
    assert (stage / "zipseal-gui" / "_internal" / "python.dll").is_file()
    for name in _msix.PACKAGE_ASSETS:
        assert (stage / "Assets" / name).is_file()
    assert not (stage / "Assets" / _msix.LISTING_ASSET).exists()
    root = ET.fromstring((stage / "AppxManifest.xml").read_text(encoding="utf-8"))  # noqa: S314  # nosec B314 - trusted staged manifest in this test
    identity = root.find("appx:Identity", NS)
    assert identity is not None
    assert identity.attrib["Version"] == "1.4.0.0"


def test_generate_icons_renders_msix_assets_only_for_windows(tmp_path: Path, monkeypatch) -> None:
    calls: list[str] = []

    def fake_fetch(_tools: Path) -> Path:
        return tmp_path / "resvg"

    def fake_render(svg, icons_dir, resvg, sizes=_icons.PNG_SIZES):  # type: ignore[no-untyped-def]
        icons_dir.mkdir(parents=True, exist_ok=True)
        paths = {}
        for size in sizes:
            path = icons_dir / _icons.png_name(size)
            path.write_bytes(f"png-{size}".encode())
            paths[size] = path
        return paths

    def fake_pack_ico(sources, destination):  # type: ignore[no-untyped-def]
        destination.write_bytes(b"ico")
        return destination

    monkeypatch.setattr(_icons, "fetch_resvg", fake_fetch)
    monkeypatch.setattr(_icons, "render_pngs", fake_render)
    monkeypatch.setattr(_icons, "pack_ico", fake_pack_ico)
    monkeypatch.setattr(_icons, "generate_msix_assets", lambda *a, **k: calls.append("msix"))
    svg = tmp_path / "icon.svg"
    svg.write_text("<svg/>")
    icons_dir = tmp_path / "icons"
    _icons.generate_icons("linux", icons_dir=icons_dir, tools_dir=tmp_path / "tools", svg=svg)
    assert calls == []
    _icons.generate_icons("windows", icons_dir=icons_dir, tools_dir=tmp_path / "tools", svg=svg)
    assert calls == ["msix"]


def test_stage_package_replaces_a_previous_stage_file_or_directory(tmp_path: Path) -> None:
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    stage_dir = tmp_path / "stage"
    stage_dir.mkdir()
    (stage_dir / "stale.txt").write_text("old")
    stage = _msix.stage_package(
        version="0.4.0",
        app_dir=app_dir,
        identity=IDENTITY,
        icons_dir=icons_dir,
        stage_dir=stage_dir,
    )
    assert stage == stage_dir
    assert not (stage / "stale.txt").exists()

    stage_dir = tmp_path / "stage-file"
    stage_dir.write_text("not a directory")
    stage = _msix.stage_package(
        version="0.4.0",
        app_dir=app_dir,
        identity=IDENTITY,
        icons_dir=icons_dir,
        stage_dir=stage_dir,
    )
    assert stage.is_dir()
    assert (stage / "AppxManifest.xml").is_file()


def test_stage_package_cleans_up_after_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    stage_dir = tmp_path / "stage"

    def failing_render(_identity, _version):  # type: ignore[no-untyped-def]
        raise RuntimeError("simulated manifest failure")

    monkeypatch.setattr(_msix, "render_manifest", failing_render)
    with pytest.raises(RuntimeError, match="simulated manifest failure"):
        _msix.stage_package(
            version="0.4.0",
            app_dir=app_dir,
            identity=IDENTITY,
            icons_dir=icons_dir,
            stage_dir=stage_dir,
        )
    assert not stage_dir.exists()


def test_main_stages_and_reports_the_store_version(
    tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    identity_path = _write_identity(tmp_path, package_family_name="Test.Zipseal_abc123")
    stage_root = tmp_path / "msix"
    monkeypatch.setattr(_msix, "DEFAULT_IDENTITY", identity_path)
    monkeypatch.setattr(_msix, "DEFAULT_ICONS_DIR", icons_dir)
    monkeypatch.setattr(_msix, "DEFAULT_STAGE_ROOT", stage_root)
    _msix.main(["--version", "0.4.0", "--app-dir", str(app_dir)])
    output = capsys.readouterr().out
    assert "staged zipseal 0.4.0 as Store 1.4.0.0" in output
    assert (stage_root / "0.4.0" / "stage" / "AppxManifest.xml").is_file()
    assert _msix.read_version() == _build.read_version()


def test_main_stages_test_identity_package(
    tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    stage_root = tmp_path / "msix"
    monkeypatch.setattr(_msix, "DEFAULT_ICONS_DIR", icons_dir)
    monkeypatch.setattr(_msix, "DEFAULT_STAGE_ROOT", stage_root)
    _msix.main(["--version", "0.4.0", "--app-dir", str(app_dir), "--test-identity"])
    assert "staged zipseal 0.4.0 as Store 1.4.0.0" in capsys.readouterr().out
    manifest = (stage_root / "0.4.0" / "test-stage" / "AppxManifest.xml").read_text(
        encoding="utf-8"
    )
    assert 'Name="Zipseal.Test"' in manifest
    assert (
        'Publisher="CN=11111111-1111-4111-8111-111111111111, '
        'OID.2.25.311729368913984317654407730594956997722=1"'
    ) in manifest


def test_main_pack_selects_store_and_test_identity_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    identity_path = _write_identity(tmp_path)
    stage_root = tmp_path / "msix"
    dist_root = tmp_path / "dist"
    monkeypatch.setattr(_msix, "DEFAULT_IDENTITY", identity_path)
    monkeypatch.setattr(_msix, "DEFAULT_ICONS_DIR", icons_dir)
    monkeypatch.setattr(_msix, "DEFAULT_STAGE_ROOT", stage_root)
    monkeypatch.setattr(_msix, "DEFAULT_DIST_ROOT", dist_root)
    seen: list[tuple[Path, Path]] = []

    def fake_pack(*, stage: Path, output: Path, makeappx: Path | None = None) -> Path:
        seen.append((stage, output))
        return output

    monkeypatch.setattr(_msix, "pack_package", fake_pack)
    _msix.main(["--version", "0.4.0", "--app-dir", str(app_dir), "--pack"])
    assert seen[-1][1] == dist_root / "0.4.0" / "zipseal-gui-0.4.0-windows-x64.msix"
    assert seen[-1][0] == stage_root / "0.4.0" / "stage"

    _msix.main(["--version", "0.4.0", "--app-dir", str(app_dir), "--test-identity", "--pack"])
    assert seen[-1][1] == stage_root / "0.4.0" / "zipseal-gui-test.msix"
    assert seen[-1][0] == stage_root / "0.4.0" / "test-stage"


def test_pack_package_calls_makeappx_and_publishes_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = tmp_path / "build" / "msix" / "0.4.0" / "stage"
    stage.mkdir(parents=True)
    tool = tmp_path / "makeappx.exe"
    tool.write_bytes(b"tool")
    output = tmp_path / "dist" / "zipseal-gui-0.4.0-windows-x64.msix"
    calls: list[list[str]] = []

    def fake_run(command, check, capture_output):  # type: ignore[no-untyped-def]
        assert check is True and capture_output is True
        calls.append([str(part) for part in command])
        Path(command[5]).write_bytes(b"PK fake msix")

    monkeypatch.setattr(_msix.subprocess, "run", fake_run)
    assert _msix.pack_package(stage=stage, output=output, makeappx=tool) == output
    assert output.read_bytes() == b"PK fake msix"
    assert calls == [
        [str(tool), "pack", "/d", str(stage), "/p", str(stage.parent / "out" / output.name), "/o"]
    ]
    assert not (stage.parent / "out" / output.name).exists()


def test_pack_package_cleans_up_after_makeappx_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = tmp_path / "stage"
    stage.mkdir()
    tool = tmp_path / "makeappx.exe"
    tool.write_bytes(b"tool")
    output = tmp_path / "fixture.msix"

    def failing_run(command, check, capture_output):  # type: ignore[no-untyped-def]
        Path(command[5]).write_bytes(b"partial")
        raise subprocess.CalledProcessError(1, command, stderr=b"bad manifest\n")

    monkeypatch.setattr(_msix.subprocess, "run", failing_run)
    with pytest.raises(SystemExit, match="makeappx failed: bad manifest"):
        _msix.pack_package(stage=stage, output=output, makeappx=tool)
    assert not output.exists()
    assert not (stage.parent / "out" / output.name).exists()


def test_pack_package_cleans_up_when_publish_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = tmp_path / "stage"
    stage.mkdir()
    tool = tmp_path / "makeappx.exe"
    tool.write_bytes(b"tool")
    output = tmp_path / "fixture.msix"

    def fake_run(command, check, capture_output):  # type: ignore[no-untyped-def]
        Path(command[5]).write_bytes(b"PK fake")

    monkeypatch.setattr(_msix.subprocess, "run", fake_run)
    monkeypatch.setattr(
        _msix.os, "replace", lambda src, dst: (_ for _ in ()).throw(OSError("cross-device"))
    )
    with pytest.raises(SystemExit, match="cannot publish"):
        _msix.pack_package(stage=stage, output=output, makeappx=tool)
    assert not output.exists()
    assert not (stage.parent / "out" / output.name).exists()


# test_main_rejects_makeappx_without_output was removed with the free-form CLI path flags.


def test_pack_package_validates_inputs(tmp_path: Path) -> None:
    tool = tmp_path / "makeappx.exe"
    tool.write_bytes(b"tool")
    stage = tmp_path / "stage"
    with pytest.raises(SystemExit, match="stage directory .* is missing"):
        _msix.pack_package(stage=stage, output=tmp_path / "a.msix", makeappx=tool)
    stage.mkdir()
    with pytest.raises(SystemExit, match="must end in .msix"):
        _msix.pack_package(stage=stage, output=tmp_path / "a.msi", makeappx=tool)
    with pytest.raises(SystemExit, match="makeappx not found at"):
        _msix.pack_package(stage=stage, output=tmp_path / "a.msix", makeappx=tmp_path / "nope")


@pytest.mark.windows
@pytest.mark.skipif(sys.platform != "win32", reason="uses makeappx.exe from the Windows SDK")
def test_makeappx_packs_and_unpacks_a_fixture_package(tmp_path: Path) -> None:
    try:
        makeappx = _msix.find_makeappx()
    except SystemExit:
        pytest.skip("makeappx.exe is not installed on this Windows runner")
    png = bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000d49444154789c636000000002000155b1e4c50000000049454e44ae426082"
    )
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    for name in _icons.MSIX_ASSETS:
        (icons_dir / "msix" / name).write_bytes(png)
    identity = replace(
        IDENTITY,
        identity_name="Zipseal.Test",
        publisher="CN=11111111-1111-1111-1111-111111111111",
        publisher_display_name="Zipseal Test",
        package_family_name="",
    )
    stage = _msix.stage_package(
        version="0.4.0",
        app_dir=app_dir,
        identity=identity,
        icons_dir=icons_dir,
        stage_dir=tmp_path / "stage",
    )
    output = tmp_path / "fixture.msix"
    packed = _msix.pack_package(stage=stage, output=output, makeappx=makeappx)
    assert packed.is_file()
    assert packed.read_bytes()[:2] == b"PK"
    unpacked = tmp_path / "unpacked"
    subprocess.run(
        [str(makeappx), "unpack", "/p", str(packed), "/d", str(unpacked), "/o"],
        check=True,
        capture_output=True,
    )
    assert (unpacked / "AppxManifest.xml").is_file()
    assert (unpacked / "zipseal-gui" / "zipseal-gui.exe").is_file()


@pytest.mark.windows
@pytest.mark.skipif(sys.platform != "win32", reason="uses makeappx.exe from the Windows SDK")
def test_makeappx_rejects_malformed_manifest(tmp_path: Path) -> None:
    try:
        makeappx = _msix.find_makeappx()
    except SystemExit:
        pytest.skip("makeappx.exe is not installed on this Windows runner")
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    for name in _icons.MSIX_ASSETS:
        (icons_dir / "msix" / name).write_bytes(b"png")
    stage = _msix.stage_package(
        version="0.4.0",
        app_dir=app_dir,
        identity=IDENTITY,
        icons_dir=icons_dir,
        stage_dir=tmp_path / "stage",
    )
    manifest = stage / "AppxManifest.xml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace("</Package>", "<Broken>"), encoding="utf-8"
    )
    output = tmp_path / "broken.msix"
    with pytest.raises(SystemExit, match="makeappx failed"):
        _msix.pack_package(stage=stage, output=output, makeappx=makeappx)
    assert not output.exists()
    assert not (stage.parent / "out" / output.name).exists()


def test_overlap_check_treats_case_variants_as_overlap(tmp_path: Path) -> None:
    assert _msix._overlaps(tmp_path / "Stage", tmp_path / "stage")
    assert _msix._overlaps(tmp_path / "stage" / "child", tmp_path / "STAGE")
    assert not _msix._overlaps(tmp_path / "stage-one", tmp_path / "stage")
    assert _msix._overlaps(tmp_path / "child", Path(tmp_path.anchor))


def test_find_makeappx_sorts_sdk_versions_numerically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for version in ("10.0.26100.9", "10.0.26100.10"):
        exe = tmp_path / "Windows Kits" / "10" / "bin" / version / "x64" / "makeappx.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"tool")
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path))
    found = _msix.find_makeappx()
    assert found.parents[1].name == "10.0.26100.10"


def test_stage_package_rejects_a_filesystem_root_stage(tmp_path: Path) -> None:
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    with pytest.raises(SystemExit, match="filesystem root as stage"):
        _msix.stage_package(
            version="0.4.0",
            app_dir=app_dir,
            identity=IDENTITY,
            icons_dir=icons_dir,
            stage_dir=Path(tmp_path.anchor),
        )


def test_stage_package_rejects_overlapping_stage_paths(tmp_path: Path) -> None:
    app_dir = _fake_app(tmp_path)
    icons_dir = _fake_icons(tmp_path)
    app_before = sorted(p.relative_to(tmp_path) for p in app_dir.rglob("*"))
    icons_before = sorted(p.relative_to(tmp_path) for p in icons_dir.rglob("*"))
    overlapping = [
        tmp_path / "dist" / "0.4.0",  # ancestor of app_dir
        app_dir,  # equals app_dir
        app_dir / "_internal",  # inside app_dir
        icons_dir,  # equals icons_dir
        icons_dir.parent,  # ancestor of icons_dir
    ]
    for stage_dir in overlapping:
        with pytest.raises(SystemExit, match="overlaps"):
            _msix.stage_package(
                version="0.4.0",
                app_dir=app_dir,
                identity=IDENTITY,
                icons_dir=icons_dir,
                stage_dir=stage_dir,
            )
    assert sorted(p.relative_to(tmp_path) for p in app_dir.rglob("*")) == app_before
    assert sorted(p.relative_to(tmp_path) for p in icons_dir.rglob("*")) == icons_before


def test_stage_package_rejects_missing_app_and_assets(tmp_path: Path) -> None:
    icons_dir = _fake_icons(tmp_path)
    missing_app = tmp_path / "missing-app"
    with pytest.raises(SystemExit, match="frozen app directory"):
        _msix.stage_package(
            version="0.4.0",
            app_dir=missing_app,
            identity=IDENTITY,
            icons_dir=icons_dir,
            stage_dir=tmp_path / "stage",
        )

    app_dir = _fake_app(tmp_path)
    (app_dir / "zipseal-gui.exe").unlink()
    with pytest.raises(SystemExit, match="zipseal-gui.exe is missing"):
        _msix.stage_package(
            version="0.4.0",
            app_dir=app_dir,
            identity=IDENTITY,
            icons_dir=icons_dir,
            stage_dir=tmp_path / "stage",
        )

    app_dir = _fake_app(tmp_path / "other")
    (icons_dir / "msix" / "StoreLogo.png").unlink()
    with pytest.raises(SystemExit, match="missing MSIX assets.*StoreLogo.png"):
        _msix.stage_package(
            version="0.4.0",
            app_dir=app_dir,
            identity=IDENTITY,
            icons_dir=icons_dir,
            stage_dir=tmp_path / "stage",
        )
