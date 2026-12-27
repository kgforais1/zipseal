# Plan: publish zipseal-gui in the Microsoft Store (MSIX)

Date: 2026-12-27
Status: draft
Linked: `TODO.md` "Plan and submit the Windows Store MSIX route";
[the distribution investigation](../investigations/2026-12-26-distribution-and-signing.md);
[the GUI executables plan](2026-11-02-gui-executables.md)

## Goal

Ship the Windows GUI, `zipseal-gui`, as a free Microsoft Store app packaged
as MSIX, for a one-person hobby project with no legal entity, no code-signing
certificate and no Store fee. The Store re-signs the package after
certification, so Store installs avoid SmartScreen/antivirus warnings and get
Store updates. GitHub Releases keeps the unsigned zip as the direct download
and for platforms/stores the app is not in yet.

The first Store package will be built by the first release tag after this
plan lands (not v0.4.0, whose tag predates MSIX packaging). The Store listing
is submitted by the maintainer through Partner Center; the code and runbook
make that a short, repeatable process.

## What the Store route means for a hobbyist (read this first)

- **Account: free Individual developer account.** Register at
  <https://storedeveloper.microsoft.com> with a Microsoft account and choose
  **Individual**. In 2026 both Individual and Company registration are free
  (the old $19/$99 fees are gone); a Company account is only needed to
  publish as a business and requires a D-U-N-S number or business documents.
  Individual verification uses a government-issued ID and a selfie on a
  phone. No company, D-U-N-S number, tax setup or legal entity is needed for
  a free individual app.
- **Choose the account type and publisher display name carefully.** Per
  Microsoft's account documentation, an Individual account publishes under
  your own name (or the publisher display name you choose during
  onboarding), and the account type/publisher display name cannot be changed
  later. If publishing as "zipseal" under a business name matters, that is a
  Company account; otherwise use Individual.
- **Signing is free.** Upload an unsigned `.msix`; the Store validates it,
  then replaces any signature with a Microsoft certificate after
  certification. Do not buy a code-signing certificate for this route.
- **No MSI/EXE installer work.** We do not have an installer, and the Store
  MSI/EXE path would require us to buy a certificate and host a signed
  installer anyway. MSIX is the simpler path.
- **What Microsoft asks for:** an app name reservation (prefer `zipseal`;
  pick another available name if taken), package identity values from
  Partner Center, a Store listing (description, category, at least one
  screenshot, Store logo, age rating questionnaire), and a contact/Support
  URL (GitHub Issues works). A privacy policy URL is only required if the app
  collects or transmits personal data; zipseal does not, and it has no
  network code or telemetry. The listing may also ask an encryption/export
  question because zipseal writes AES-256 zips; answer truthfully (standard
  open-source AES, no proprietary crypto).
- **Time and cost:** $0; identity verification can take time, and first
  certification usually takes a few business days. A certified MSIX update
  also requires a Store submission per release; Store users update
  automatically.
- **Store listing assets are uploaded, not committed.** The repo policy
  forbids raster files (`.png`, `.jpg`), so only generated build assets go
  into `build/`; screenshots and Store logos live in Partner Center.

## Store submission manual steps (maintainer)

These are the human-only steps; the code chunks below prepare everything
else. Record the results (except any sign-in credentials) in
`dev-docs/releasing.md` under "Microsoft Store (MSIX)".

- [ ] **M1. Register for free.** Sign in at
      <https://storedeveloper.microsoft.com> with a Microsoft account, choose
      Individual, and complete ID/selfie verification. Add MFA to the account.
      Never put the password or verification codes in the repo, a prompt, or
      the runbook.
- [ ] **M2. Reserve the app name and capture identity.** In Partner Center,
      reserve the app name `zipseal` (fallback: an available variant such as
      `zipseal AES Zip`). Open the app's identity details and record the
      exact case-sensitive values:
      - Package/Identity **Name** (assigned by the Store, not free-form);
      - **Publisher** (usually `CN=<something>`);
      - **Publisher display name**;
      - Display name, package family name, and the Store app ID if shown.
      Add those public values to `packaging/windows/store-identity.json`
      (chunk 1 below). They are not secrets, but every character and case
      must match the manifest.
- [ ] **M3. Prepare the listing draft.** Write the Store description
      (reuse the README), category (Utilities/Productivity), features, and
      capture screenshots of the real Windows app (at least one; 4 is
      recommended: empty window, inputs selected, password/progress, finished
      archive). Generate the Store logo from the icon assets. Upload them in
      Partner Center; do not commit raster files. Set price **Free**, all
      markets. Complete the age-rating questionnaire. Answer "no data
      collected"; use the GitHub Issues URL as support/website and, if a
      privacy URL is required, add a short text privacy statement in
      `user-docs/` and link to it.
- [ ] **M4. Submit the package and certify.** Download the unsigned
      `zipseal-gui-<version>-windows-x64.msix` artifact from the latest tag
      (or a `workflow_dispatch` rehearsal), upload it in Partner Center,
      include notes for certification describing the package as a full-trust
      Win32 desktop app (Tkinter GUI packaged as MSIX, `runFullTrust`
      required), and submit. Fix any certification/listing feedback and
      resubmit. Once certified, publish the listing.
- [ ] **M5. Store acceptance (clean Windows 11 VM).** Install from the Store
      listing (not from our GitHub artifact), confirm no SmartScreen warning,
      launch, create an archive with a generated password, open it in 7-Zip,
      and confirm files. Record the date, Windows build, Store version and
      Store link in `dev-docs/releasing.md`, and add the Store link to
      `README.md`, `user-docs/gui.md` and `user-docs/troubleshooting-app.md`.

## Design

### Identity and manifest

- `packaging/windows/store-identity.json` holds the public Partner Center
  values: `identity_name`, `publisher`, `publisher_display_name`,
  `display_name` (default `zipseal`), `description` and `application_id`
  (`App`). Committed once M2 assigns them; tests use a fixture identity. No
  signing key or certificate ever enters the repo or CI secrets.
- New `packaging/msix.py` (keep `packaging/build.py` under its file-size
  warning; do not grow it further):
  - Reads the version from `pyproject.toml` (or `--version` for tests) and
    maps `X.Y.Z` to the four-part MSIX version `X.Y.Z.0`; rejects values that
    are not numeric sections in 0..65535, because Store versioning is strict
    (fourth section must stay 0; every submission must increase).
  - Renders `AppxManifest.xml` from a committed template
    `packaging/windows/AppxManifest.xml` using the identity values with XML
    escaping:
    - `Package/Identity` `Name`, `Publisher`, `Version` and
      `ProcessorArchitecture="x64"`;
    - `Properties` `DisplayName`, `PublisherDisplayName`, `Logo`
      (`Assets\StoreLogo.png`), `Description`;
    - `Dependencies/TargetDeviceFamily Name="Windows.Desktop"
      MinVersion="10.0.17763.0" MaxVersionTested="10.0.26100.0"` (Windows 10
      1809+; confirm against the clean-VM acceptance and document any bump);
    - `Applications/Application Id="App"
      Executable="zipseal-gui\zipseal-gui.exe"
      EntryPoint="Windows.FullTrustApplication"` with `uap:VisualElements`
      (`DisplayName`, `Description`, `BackgroundColor="transparent"`,
      `Square150x150Logo="Assets\Square150x150Logo.png"`,
      `Square44x44Logo="Assets\Square44x44Logo.png"`); the full-trust entry
      point is the documented equivalent of `uap10:TrustLevel="mediumIL"`
      plus `uap10:RuntimeBehavior="packagedClassicApp"`;
    - `Capabilities` with `rescap:Capability Name="runFullTrust"`; notes for
      certification explain that the app is a packaged full-trust Win32
      desktop app.
  - Stages the package directory under `build/msix/<version>/` (never inside
    the repo's tracked paths): copies `dist/<version>/zipseal-gui/` as-is
    (bundled Python, Tk/Tcl and the windowed `zipseal-gui.exe`), adds
    `AppxManifest.xml` and generated assets, and packs with `makeappx.exe
    pack /d <stage> /p <output> /o`. Writes to a `.partial` output and
    renames only on success, removing partial files on failure like
    `build.py`.
  - `makeappx.exe` is preinstalled on the `windows-2025` runner (Windows SDK
    10.0.26100 at `%ProgramFiles(x86)%\Windows Kits\10\bin\10.0.26100.0\x64`);
    resolve the newest installed SDK or a `--makeappx` override. No new
    download is needed; if the SDK is ever absent, add a checksum-pinned
    BuildTools package rather than an unpinned download.
  - CLI shape: `packaging/msix.py --version X --app-dir <dir> --identity
    <json> --icons-dir <dir> --output <file>` plus `--test-identity` for the
    Windows smoke; `--keep-stage` optional for debugging.
  - Assets: extend the existing pinned `resvg` flow in `packaging/icons.py`
    (already used by `build.py --target windows`) to render the MSIX sizes
    from `src/zipseal/icon.svg` into `build/icons/msix/`: StoreLogo 50x50,
    Square44x44Logo 44x44, Square150x150Logo 150x150 and a 300x300 Store
    listing/logo PNG; add wide tile only if Partner Center requires it.
    Assets are generated, never committed (repo raster policy).

### CI and release pipeline

- `release.yml`'s `build-windows` job (after the zip build/smoke): run
  `packaging/msix.py` with the real `store-identity.json` to produce
  `dist/<version>/zipseal-gui-<version>-windows-x64.msix`; add the filename
  and SHA-256 to `build-info-windows.json`; upload it as the action artifact
  `zipseal-gui-windows-msix`. Keep it out of the public GitHub Release assets
  and `SHA256SUMS` (an unsigned MSIX is not a user-installable download;
  Store users get the re-signed package). Update the release workflow's
  tests and comments so the artifact list stays accurate.
- Add a **test-signed install smoke** in the same Windows job: build a
  second package with a fixture identity (`CN=zipseal-test`), sign with a
  throwaway self-signed test cert created in the job, trust it on the runner
  only, `Add-AppxPackage`, resolve the installed location, run the packaged
  `zipseal-gui.exe --self-test` and `--gui-smoke` (same exit-code checks as
  the zip smoke), launch it and confirm it stays alive, then uninstall the
  package and remove the test cert. This proves the MSIX layout and packaged
  app actually work before a tag; tag/dispatch only.
- `tests/test_packaging_msix.py` (new; adjust `test_packaging.py`/workflow
  tests as needed):
  - pure unit tests on all platforms: version `X.Y.Z -> X.Y.Z.0` and invalid
    versions; manifest XML parses and has the exact identity, publisher,
    architecture, TargetDeviceFamily, Application path/EntryPoint, capability
    and asset paths; XML escaping; identity validation; staging includes the
    frozen tree and all asset files; partial output cleanup; no secrets in
    identity/artifact.
  - `@pytest.mark.windows` integration test on the Windows CI leg: with a
    fixture identity and a tiny staged tree, invoke the resolved
    `makeappx.exe pack` and unpack/reject malformed manifest, skipping only
    if no SDK is present. This runs on every PR's `windows-2025` leg instead
    of waiting for a tag.
  - Windows smoke-side assertions for `--self-test`/`--gui-smoke` argument
    handling live in the existing packaging/test helpers where possible.

### Runbook and user docs

- `dev-docs/releasing.md` gains a "Microsoft Store (MSIX)" section: account
  choice/MFA, exact identity values and where they live, how to download the
  MSIX workflow artifact (`gh run download <run-id> -n
  zipseal-gui-windows-msix`), upload/submit/certify/publish, how updates
  work (new version/release tag, new artifact, Partner Center submission,
  never reuse a Store version), and the M5 acceptance record. Note that Store
  publication is manual first; the Store submission API could automate it
  later without changing packaging.
- After M5: update `README.md`, `user-docs/gui.md` and
  `user-docs/troubleshooting-app.md` with the Store install option (and keep
  the unsigned zip as the direct download), update `CHANGELOG.md`, delete the
  finished `TODO.md` item, mark this plan complete and move it to
  `dev-docs/plans/archive/`.

## Risks and things to verify in the spike

- **Individual publisher identity is permanent.** Confirm the publisher
  display name during onboarding; account type and publisher display name
  cannot be changed later. Choose Individual (no company/D-U-N-S needed) and
  record the exact values.
- **`runFullTrust` restricted capability.** Desktop apps legitimately need
  this and Store accepts MSIX desktop packages, but certification may ask
  why; the certification notes must state that it is a packaged Win32
  desktop app with its own UI and file access.
- **PyInstaller/Tk inside MSIX.** Confirm the frozen app starts from its
  installed package location, finds its bundled icon/Tcl/Tk, can read inputs
  and write temp/output files in user-chosen folders, and works with the
  GUI smoke on Windows 11. Test-signed install smoke catches this on
  `windows-2025`; if the full-trust package changes behavior, fix it before
  Store submission rather than weakening checks.
- **Store review timing and policy.** Certification can take a few business
  days and can request listing/capability changes; keep the GitHub zip
  available in parallel. Antivirus/SmartScreen friction on the unsigned zip
  should not be "fixed" by buying a certificate for the Store route.
- **Store update lag.** Store users receive a version only after each
  manual submission/certification, so Store release notes and README should
  say Store updates follow GitHub releases by a few days.
- **Encryption/export question.** Answer accurately in Partner Center;
  standard AES-256 in an open-source zip tool is not proprietary or export
  controlled beyond standard self-classification. Record the answer in
  `releasing.md` if Partner Center asks.
- **Account identity choices are user decisions.** Do not create an account,
  accept terms, upload packages, or publish the Store listing on the
  maintainer's behalf; the plan prepares code and a runbook only.

## Chunks (each a commit, each reviewed)

- [ ] **1. Store identity, manifest and staging builder.** Add
      `packaging/windows/store-identity.json` (after M2 values are known, or
      an explicit placeholder noted in the plan until then; no fake values
      shipped in a release), `packaging/windows/AppxManifest.xml` template,
      `packaging/msix.py`, MSIX asset rendering in `packaging/icons.py`, and
      `tests/test_packaging_msix.py` unit tests. No workflow changes yet.
- [ ] **2. Pack and Windows integration test.** Add the `makeappx` pack path
      and the `windows-2025` makeappx test (fixture identity + tiny staged
      tree), plus the asset-size/manifest validation tests. Verify the
      generated Store package structure on a Windows runner.
- [ ] **3. Release workflow MSIX artifact and install smoke.** Extend
      `build-windows` to build the real MSIX, record `msix`/`msix_sha256` in
      `build-info-windows.json`, upload `zipseal-gui-windows-msix`, and run
      the test-signed install/self-test/gui-smoke/launch/uninstall smoke.
      Update workflow/artifact tests and `tests/test_packaging.py` as needed;
      run a `workflow_dispatch` rehearsal on `main` to verify both the
      artifact and smoke.
- [ ] **4. Runbook and listing copy.** Add the Microsoft Store section and
      M5 acceptance template to `dev-docs/releasing.md`; draft the Store
      description/feature list/category/age-rating answers and note the
      screenshot/logo upload checklist (no raster files committed).
- [ ] **5. Manual Store submission and acceptance.** Maintainer completes
      M1–M4 with the packaged artifact, then M5 from the Store listing.
      Record the date, Store link, Windows build and result in
      `dev-docs/releasing.md`; update user docs/changelog, delete the TODO
      item, mark this plan complete and archive it.

## Verification

- `uv run pytest tests/test_packaging_msix.py`
- `uv run pytest` (all fast tests; packaging unit tests run on macOS/Linux,
  `windows` integration/makeappx runs on `windows-2025`)
- `uv run --group ci pytest -q --cov=zipseal` (coverage gate; generated
  packaging code included, no `# pragma` to hide branches)
- `uv run basedpyright` (and build group where Pillow is needed)
- `uv run --group ci pre-commit run --all-files`
- Windows CI: `windows-2025` job builds the zip and MSIX, runs the
  test-signed install smoke, and prints the MSIX SHA-256; `workflow_dispatch`
  on `main` is the tag rehearsal.
- Store acceptance is manual M5 on a clean Windows 11 VM; do not mark the
  plan complete until it is recorded.
