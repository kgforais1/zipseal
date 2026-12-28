# Plan: publish zipseal-gui in the Microsoft Store (MSIX)

Date: 2026-12-27
Status: in-progress
Linked: `TODO.md` "Submit the Windows Store MSIX route";
[the distribution investigation](../investigations/2026-12-26-distribution-and-signing.md);
[the GUI executables plan](2026-11-02-gui-executables.md)

## Goal

Ship the Windows GUI, `zipseal-gui`, as a free Microsoft Store app packaged
as MSIX, for a one-person hobby project with no legal entity, no code-signing
certificate and no Store fee. The Store re-signs the package after
certification, so Store installs avoid SmartScreen/antivirus warnings and get
Store updates. GitHub Releases keeps the unsigned zip as the direct download.

The first Store package will be built by the first release tag after this
plan lands (not v0.4.0, whose tag predates MSIX packaging). The Store listing
is submitted by the maintainer through Partner Center; the code and runbook
make that a short, repeatable process. Since the Store rejects a zero major
version, the package uses the explicit Store-version mapping in Design.

## What the Store route means for a hobbyist (read this first)

- **Account: free Individual developer account.** Register at
  <https://storedeveloper.microsoft.com> with a Microsoft account and choose
  **Individual**. In 2026 both Individual and Company registration are free
  (the old $19/$99 fees are gone); a Company account is only needed to
  publish as a business and requires a D-U-N-S number or business documents.
  Individual verification uses a government-issued ID and a selfie on a
  phone. No company, D-U-N-S number, tax setup or legal entity is needed for
  a free individual app.
- **Choose the account type, country and publisher display name carefully.**
  Per Microsoft's account documentation, an Individual account publishes
  under your own name (or the publisher display name you choose during
  onboarding), and the account type, publisher display name and country
  cannot be changed later. If publishing as "zipseal" under a business name
  matters, that is a Company account; otherwise use Individual.
- **Signing is free.** Upload an unsigned `.msix`; the Store validates it,
  then replaces any signature with a Microsoft certificate after
  certification. Do not buy a code-signing certificate for this route.
- **No MSI/EXE installer work.** We do not have an installer, and the Store
  MSI/EXE path would require us to buy a certificate and host a signed
  installer anyway. MSIX is the simpler path.
- **What Microsoft asks for:** an app name reservation (prefer `zipseal`;
  pick another available name if taken), package identity values from
  Partner Center, a Store listing (description, category, at least one
  screenshot, Store logo, age rating questionnaire), and a contact/support
  URL (GitHub Issues works). Screenshots must be at least 1366x768 PNG (at
  least one; four recommended); the Partner Center app tile/Store listing
  logo is 300x300 PNG, separate from the 50x50 package `StoreLogo.png`.
  A privacy policy URL is required for Store listing of Win32/Desktop Bridge
  apps (they can access personal information), so include
  `https://github.com/kgforais1/zipseal/blob/main/user-docs/privacy.md` from
  the start rather than waiting to be asked. zipseal has no network code or
  telemetry, so the policy statement is short.
- **Encryption/export declaration:** zipseal does encrypt files (AES-256,
  WinZip AE-2, using non-proprietary bundled Python libraries
  (`stream-zip`/`stream-unzip` with `pycryptodome`)).
  Microsoft's export guidance lists encryption of data/files as a governed
  use, so answer the Partner Center encryption/export question truthfully
  and record the answer and any self-classification in
  `dev-docs/releasing.md`; do not claim the app is automatically exempt.
- **Time and cost:** $0; identity verification can take time, and first
  certification usually takes a few business days. A certified MSIX update
  also requires a Store submission per release; Store users update
  automatically after certification.
- **Store listing assets are uploaded, not committed.** The repo policy
  forbids raster files (`.png`, `.jpg`), so only generated build assets go
  into `build/`; screenshots and Store logos live in Partner Center.

## Store submission manual steps (maintainer)

These are the human-only steps; the code chunks below prepare everything
else. Record the results (except any sign-in credentials) in
`dev-docs/releasing.md` under "Microsoft Store (MSIX)".

- [x] **M1. Register for free.** Sign in at
      <https://storedeveloper.microsoft.com> with a Microsoft account, choose
      Individual, and complete ID/selfie verification. Add MFA to the account.
      Never put the password or verification codes in the repo, a prompt, or
      the runbook.
- [x] **M2. Reserve the app name and capture identity.** In Partner Center,
      reserve the app name `zipseal` (fallback: an available variant such as
      `zipseal AES Zip`). Open the app's identity details and record the
      exact case-sensitive values: Package/Identity **Name** (assigned by the
      Store, not free-form), **Publisher** (usually `CN=<something>`),
      **Publisher display name**, display name and package family name.
      Commit those public values in `packaging/windows/store-identity.json`
      in chunk 1. They are not secrets, but every character and case must
      match the manifest. **M1–M2 is a prerequisite for chunks 1 and 3; no
      placeholder identity is committed or shipped.**
- [ ] **M3. Prepare the listing draft.** Write the Store description
      (reuse the README), category (Utilities/Productivity), features, and
      capture screenshots of the real Windows app (at least one; four
      recommended: empty window, inputs selected, password/progress, finished
      archive; 1366x768 minimum PNG). Upload the 300x300 app tile/logo
      generated from the icon assets (not committed) and the screenshots in
      Partner Center. Set price **Free**, all markets. Complete the
      age-rating questionnaire. Answer the encryption/export question as
      above (declare AES-256 file encryption; record the exact answer and
      classification in `releasing.md`). Answer "no data collected" for
      privacy and use the GitHub Issues URL as support/website. Provide
      `user-docs/privacy.md`'s public HTTPS URL in the listing from the
      start: `https://github.com/kgforais1/zipseal/blob/main/user-docs/privacy.md`.
- [ ] **M4. Submit the package and certify.** Download the unsigned
      `zipseal-gui-<version>-windows-x64.msix` artifact from the first
      release tag created after this packaging landed (a `workflow_dispatch`
      artifact is for rehearsal only and must not be submitted, because a
      dispatch on `main` before the next version bump builds the old tag's
      version with the new workflow). Upload it in Partner Center, and
      complete **Submission options → Restricted capabilities**: declare
      `runFullTrust` and justify it as a packaged full-trust Win32 desktop
      app (Tkinter GUI, file access chosen by the user). Notes for
      certification can carry the same explanation. Run the Windows App
      Certification Kit (WACK) against a test-signed copy of this
      real-identity package before
      submitting on the Windows 11 VM or a runner where `appcert.exe` is
      available, and record the result. Submit; fix any
      certification/listing feedback and resubmit. Once certified, publish
      the listing.
- [ ] **M5. Store acceptance (clean Windows 11 VM).** Install from the Store
      listing (not from our GitHub artifact), confirm no SmartScreen warning,
      launch, create an archive with a generated password, open it in 7-Zip,
      and confirm the files. Record the date, Windows build, Store version
      and Store link in `dev-docs/releasing.md`, and add the Store link to
      `README.md`, `user-docs/gui.md` and `user-docs/troubleshooting-app.md`.

## Design

### Identity and manifest

- `packaging/windows/store-identity.json` holds the public Partner Center
  values: `identity_name`, `publisher`, `publisher_display_name`,
  `display_name` (default `zipseal`), `description`, `application_id`
  (`App`; optional, default `App`) and `package_family_name` (optional;
  recorded for the runbook and the chunk 3 install smoke — not a manifest
  field). Committed once M2 assigns them; tests use a fixture identity. No
  signing key or certificate ever enters the repo or CI secrets. A missing
  file or any placeholder/sentinel value is a clear error from
  `packaging/msix.py`; there is no fallback to fake values in a release.
- **Store-version mapping:** the Store rejects a major version of 0, while
  the project is still 0.x. Map SemVer `X.Y.Z` to the four-part MSIX
  version `(X+1).Y.Z.0`: `0.4.0 -> 1.4.0.0`, `0.4.1 -> 1.4.1.0`, and
  `1.0.0 -> 2.0.0.0` (monotonic for SemVer, and the fourth section stays 0).
  Validate numeric sections in 0..65535 and `X <= 65534`; reject other
  shapes. Store users will see e.g. `1.4.x` for tag `v0.4.x`; document the
  mapping table and this display difference in `releasing.md`.
- New `packaging/msix.py` (keep `packaging/build.py` under its file-size
  warning; do not grow it further):
  - Reads the version from `pyproject.toml` (or `--version` for tests) and
    applies the mapping above.
  - Renders `AppxManifest.xml` from a committed template
    `packaging/windows/AppxManifest.xml` using the identity values with XML
    escaping:
    - `Package/Identity` `Name`, `Publisher`, `Version` and
      `ProcessorArchitecture="x64"`;
    - `Properties` in the documented order: `DisplayName`,
      `PublisherDisplayName`, `Description`, `Logo`
      (`Assets\StoreLogo.png`, 50x50);
    - `Resources/Resource Language="en-us"`;
    - `Dependencies/TargetDeviceFamily Name="Windows.Desktop"
      MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0"` (Windows 10
      2004 floor; like the macOS 11.0 floor in `build.py`, the Windows 10
      floor is unverified until tested on Windows 10 — document that and
      record the clean-VM result);
    - `Applications/Application Id="App"
      Executable="zipseal-gui\zipseal-gui.exe"
      EntryPoint="Windows.FullTrustApplication"` with `uap:VisualElements`
      (`DisplayName`, `Description`, `BackgroundColor="transparent"`,
      `Square150x150Logo="Assets\Square150x150Logo.png"`,
      `Square44x44Logo="Assets\Square44x44Logo.png"`). EntryPoint
      `Windows.FullTrustApplication` is Microsoft's documented equivalent of
      `uap10:RuntimeBehavior="packagedClassicApp"` plus
      `uap10:TrustLevel="mediumIL"`; do not also set the redundant uap10
      attributes;
    - `Capabilities` with `rescap:Capability Name="runFullTrust"`; notes for
      certification and the Restricted capabilities form explain that it is
      a packaged full-trust Win32 desktop app.
  - Stages the package directory under `build/msix/<version>/` (never
    inside the repo's tracked paths): copies `dist/<version>/zipseal-gui/`
    as-is (bundled Python, Tk/Tcl and the windowed `zipseal-gui.exe`), adds
    `AppxManifest.xml` and generated assets. Packing (chunk 2) invokes
    `makeappx.exe pack /d <stage> /p build/msix/<version>/out/<name>.msix /o`,
    keeping the `.msix` extension makeappx needs; only on success does it
    atomically move the file into `dist/<version>/<name>.msix`. Failures
    remove the staging/output files and leave no final MSIX.
  - `makeappx.exe` is preinstalled on the `windows-2025` runner (Windows SDK
    10.0.26100 at `%ProgramFiles(x86)%\Windows Kits\10\bin\10.0.26100.0\x64`);
    resolve the newest installed SDK; `find_makeappx` has an internal explicit
    path argument for tests, not a CLI flag. No new
    download is needed; if the SDK is ever absent, add a checksum-pinned
    BuildTools package rather than an unpinned download.
  - CLI shape: `packaging/msix.py --version X --app-dir <dir> [--pack]`
    (version defaults to build.py's pyproject reader). Paths come from fixed
    repo locations instead of free-form CLI paths: identity
    `packaging/windows/store-identity.json`, icons `build/icons`, staging
    `build/msix/<validated version>/stage`, packed output
    `dist/<version>/zipseal-gui-<version>-windows-x64.msix`. Chunk 3 adds
    `--test-identity` (a boolean selecting the built-in fixture identity) for
    the Windows install smoke.
  - `packaging/windows/AppxManifest.xml`: `Properties` in documented order
    (DisplayName, PublisherDisplayName, Description, Logo). No
    `IgnorableNamespaces` (uap/rescap elements are schema-defined).
  - Assets: extend the existing pinned `resvg` flow in `packaging/icons.py`
    (already used by `build.py --target windows`) to render the MSIX sizes
    from `src/zipseal/icon.svg` into `build/icons/msix/`: StoreLogo 50x50,
    Square44x44Logo 44x44, Square150x150Logo 150x150 and a 300x300 Partner
    Center listing/app-tile logo (not in the package manifest). Add a wide
    tile only if Partner Center requires one. Assets are generated, never
    committed (repo raster policy; `build/` is gitignored).

### CI and release pipeline

- `release.yml`'s `build-windows` job (after the zip build/smoke): run
  `packaging/msix.py` with the real `store-identity.json` to produce
  `dist/<version>/zipseal-gui-<version>-windows-x64.msix`. Upload it as the
  action artifact `zipseal-gui-windows-msix`, and write its filename/SHA-256
  to a separate workflow-only artifact `zipseal-gui-windows-msix-info.json`.
  Leave `build-info-windows.json` and `publish` unchanged: `publish` embeds
  and uploads `build-info-windows.json` and hashes it in `SHA256SUMS`, so
  MSIX metadata there would become public release content. The unsigned MSIX
  stays out of the public GitHub Release assets and `SHA256SUMS` (it is not
  user-installable without Store re-signing; Store users get the signed
  package).
- Add an **unsigned install smoke** in the same Windows job: build a second
  package with a fixture identity (`identity_name` e.g. `Zipseal.Test`,
  `publisher` `CN=<GUID>, OID.2.25.311729368913984317654407730594956997722=1`
  — the unsigned-package OID required by Windows for `-AllowUnsigned`
  registration; the Store identity does not use it) and install it on the
  `windows-2025` Server 2025 runner with `Add-AppxPackage -Path <msix>
  -AllowUnsigned` (no certificate needed if the runner/cmdlet accepts it;
  verify on the first CI run). Resolve the installed location, run the packaged
  `zipseal-gui.exe --self-test` and `--gui-smoke` (same exit-code checks as
  the zip smoke), launch it and confirm it stays alive. Always clean up in a
  `finally`/PowerShell `try/finally`: stop the process and
  `Get-AppxPackage | Remove-AppxPackage`. If `-AllowUnsigned` is rejected,
  fall back to a separate **signed** fixture package whose manifest
  `Publisher` matches the test certificate subject exactly and does not carry
  the unsigned OID marker (`CN=zipseal-test`): build it with that publisher,
  `New-SelfSignedCertificate -Subject "CN=zipseal-test" -Type
  CodeSigningCert -CertStoreLocation Cert:\CurrentUser\My`, export the
  `.cer`, import it into `Cert:\LocalMachine\TrustedPeople` (not
  TrustedRoot), sign with the SDK's `signtool.exe` (resolve from the same
  SDK `bin\...\x64`, not `PATH`; `sign /fd SHA256 /sha1 <thumbprint>`), then
  `Add-AppxPackage`; remove the package and both certs in `finally`. Record
  which path passed. This smoke proves layout/install/launch before a tag
  (tag/dispatch only).
- Add `*.msix`, `*.msixbundle` and `*.appx` to
  `.gitignore`, `.forbidden-paths` and `tests/test_packaging.py`'s artifact
  globs/names so a stray package cannot be committed.
- `tests/test_packaging_msix.py` (new; adjust `test_packaging.py`/workflow
  tests as needed):
  - pure unit tests on all platforms: Store version mapping including
    `0.4.0 -> 1.4.0.0`, monotonic examples, invalid/out-of-range rejection;
    manifest XML parses and has the exact identity, publisher, architecture,
    `Resources`, TargetDeviceFamily, Application path/EntryPoint, capability
    and asset paths; XML escaping; identity validation including missing and
    placeholder values; staging includes the frozen tree and all asset files;
    pack-output cleanup and atomic move with a fake makeappx; no secrets in
    identity/artifact.
  - Windows integration test in the same file, following
    `tests/test_fs_windows.py`: `@pytest.mark.windows` plus
    `skipif(sys.platform != "win32")` (the `windows` marker is not deselected
    by default, so it is collected everywhere and skipped off Windows), and
    skip if no SDK/makeappx is present. With a fixture identity and a tiny
    staged tree, invoke the resolved `makeappx.exe pack`, verify the output
    and reject a malformed manifest. This executes on the `windows-2025` leg
    of every PR instead of waiting for a tag.
  - Verify in chunk 2 whether `appcert.exe` (Windows App Certification Kit,
    typically `%ProgramFiles(x86)%\Windows Kits\10\App Certification
    Kit\appcert.exe`) exists on `windows-2025`; wire a WACK check into CI if
    available, otherwise keep WACK as an M4 manual pre-submission check.
- Coverage note: the 99% gate (`pyproject.toml` `source = ["zipseal"]`,
  `--cov=zipseal`) measures `src/zipseal` only. `packaging/msix.py`,
  `packaging/icons.py` and the tests are not in that coverage number; they
  are gated by pytest and `basedpyright` (whose config includes `packaging`),
  so tests must cover their branches directly.

### Runbook and user docs

- `dev-docs/releasing.md` gains a "Microsoft Store (MSIX)" section: account
  choice/MFA, exact identity values and where they live, the Store version
  mapping table (`0.x -> 1.x`), how to download the MSIX and its info
  artifact (`gh run download <run-id> -n zipseal-gui-windows-msix`), the
  Restricted capabilities declaration, the encryption/export answer, WACK,
  upload/submit/certify/publish, how updates work (new version/release tag,
  new artifact, Partner Center submission, never reuse a Store version), and
  the M5 acceptance record. Note that Store publication is manual first; the
  Store submission API could automate it later without changing packaging.
- After M5: update `README.md`, `user-docs/gui.md` and
  `user-docs/troubleshooting-app.md` with the Store install option (and keep
  the unsigned zip as the direct download), add `user-docs/privacy.md` if
  Partner Center asks for a privacy URL, update `CHANGELOG.md`, delete the
  finished `TODO.md` item, mark this plan complete and move it to
  `dev-docs/plans/archive/`. Bump each modified doc's `Last reviewed:` date.
- Log the internal chunks 1–4 in `CHANGELOG.dev.md` (user-visible Store
  availability and docs go in `CHANGELOG.md` after M5). No `SPEC.md` change
  is needed: this is a distribution channel, not app behavior.

## Risks and things to verify in the spike

- **Individual publisher identity is permanent.** Confirm the publisher
  display name during onboarding; account type, publisher display name and
  country cannot be changed later. Choose Individual (no company/D-U-N-S
  needed) and record the exact values.
- **`runFullTrust` restricted capability.** Desktop apps legitimately need
  this and Store accepts MSIX desktop packages, but certification requires
  the separate Submission options → Restricted capabilities declaration as
  well as notes; state that it is a packaged Win32 desktop app with its own
  UI and user-selected file access.
- **Encryption/export declaration.** Do not imply exemption: zipseal
  encrypts files with standard AES-256, using bundled Python libraries
  (`stream-zip`/`stream-unzip` with `pycryptodome`). Answer the Partner
  Center question and record the exact answer
  and any self-classification in `releasing.md`.
- **PyInstaller/Tk inside MSIX.** Confirm the frozen app starts from its
  installed package location, finds its bundled icon/Tcl/Tk, can read inputs
  and write temp/output files in user-chosen folders, and works with the GUI
  smoke on Windows 11. The install smoke catches this on `windows-2025`; if
  the full-trust package changes behavior, fix it before Store submission
  rather than weakening checks. Verify `Add-AppxPackage -AllowUnsigned` or
  the signed fallback on the runner.
- **Store review timing and policy.** Certification can take a few business
  days and can request listing/capability changes; keep the GitHub zip
  available in parallel. Antivirus/SmartScreen friction on the unsigned zip
  should not be "fixed" by buying a certificate for the Store route.
- **Store update lag and version display.** Store users receive a version
  only after each manual submission/certification, and see the mapped
  `(major+1).minor.patch.0` version; Store release notes and README should
  say Store updates follow GitHub releases by a few days and explain the
  mapping.
- **Account identity choices are user decisions.** Do not create an account,
  accept terms, upload packages, or publish the Store listing on the
  maintainer's behalf; the plan prepares code and a runbook only. M1–M2 must
  finish before the real identity config is committed; no placeholders.

## Chunks (each a commit, each reviewed)

- [x] **Prerequisite M1–M2 (maintainer).** Register the free Individual
      account and reserve the app name; record the exact Partner Center
      identity values for chunk 1. No code placeholder is committed.
- [x] **1. Store identity, manifest and staging builder.** Add
      `packaging/windows/store-identity.json` with the M2 values,
      `packaging/windows/AppxManifest.xml` template, `packaging/msix.py`
      (manifest generation, version mapping, staging; packing API stubbed or
      built in chunk 2), MSIX asset rendering in `packaging/icons.py`, and
      `tests/test_packaging_msix.py` unit tests. No workflow changes yet.
- [ ] **2. Pack and Windows integration test.** Implement the `makeappx`
      pack path and atomic move/cleanup, add the `windows-2025` makeappx
      integration test (fixture identity + tiny staged tree), verify whether
      `appcert.exe` is present for WACK, and add the `.msix` artifact ignore
      policy plus `tests/test_packaging.py` artifact-list updates. Unit tests
      and the Windows makeappx pack/unpack/malformed-manifest integration
      tests pass locally and on PR CI (`windows-2025`); `appcert.exe`
      availability on the runner is still unverified, so WACK stays a manual
      M4 step (with a test-signed copy per the runbook) and this box stays
      unticked until that sub-item is recorded.
- [x] **3. Release workflow MSIX artifact and install smoke.** Extend
      `build-windows` to build the real MSIX with the M2 identity, upload
      `zipseal-gui-windows-msix` and the separate
      `zipseal-gui-windows-msix-info.json`, and run the unsigned install/
      self-test/gui-smoke/launch/uninstall smoke. Update workflow/artifact
      tests (no separate tests needed; `tests/test_packaging_msix.py` covers
      the units and the workflow is validated by CI); run a
      `workflow_dispatch` rehearsal on `main` to verify both artifact and
      smoke. Verified by run 52223483071: `build-windows` built the 0.4.0
      rehearsal MSIX and passed the install/self-test/gui-smoke/launch smoke
      on `windows-2025`; the run's `build-macos` job was cancelled for runner
      capacity (unrelated to Windows). The 0.4.0 artifact is rehearsal-only;
      submit only the next release tag's MSIX.
- [x] **4. Runbook and listing copy.** Add the Microsoft Store section,
      version mapping, Restricted capabilities/encryption/WACK instructions
      and M5 template to `dev-docs/releasing.md`; put the Store
      description/feature list/category/age-rating answers and
      screenshot/logo checklist in that section; add `user-docs/privacy.md`
      if a privacy URL is needed; log chunk work in `CHANGELOG.dev.md` and
      bump `Last reviewed:` dates in touched docs.
- [ ] **5. Manual Store submission and acceptance.** Maintainer completes
      M3–M4 with the packaged artifact, then M5 from the Store listing.
      Record the date, Store link, Windows build and result in
      `dev-docs/releasing.md`; update `README.md`/user docs/changelog,
      delete the TODO item, mark this plan complete and archive it.

## Verification

- `uv run pytest tests/test_packaging_msix.py` (unit tests on every
  platform; Windows integration collected and skipped off Windows)
- `uv run pytest` (all fast tests)
- `uv run --group ci pytest -q --cov=zipseal` (coverage gate for
  `src/zipseal`; new packaging code is outside that source list and is gated
  by its own tests and `basedpyright`; no `# pragma` to hide branches)
- `uv run basedpyright` (and `uv run --group build --group ci basedpyright`
  where Pillow is needed)
- `uv run --group ci pre-commit run --all-files`
- Windows CI: `windows-2025` runs the makeappx integration test and, in the
  release/dispatch workflow, builds the zip and MSIX, runs the install
  smoke, and prints the MSIX SHA-256; `workflow_dispatch` on `main` is the
  tag rehearsal.
- Store acceptance is manual M5 on a clean Windows 11 VM after M4
  certification; do not mark the plan complete until it is recorded.

## References (checked 2026-12-27)

- [MSIX app package requirements](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/app-package-requirements)
- [Create an app submission](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/create-app-submission)
- [Manual desktop MSIX conversion](https://learn.microsoft.com/en-us/windows/msix/desktop/desktop-to-uwp-manual-conversion)
- [Application manifest element (EntryPoint/uap10 combinations)](https://learn.microsoft.com/en-us/uwp/schemas/appxpackage/uapmanifestschema/element-application)
- [Enter app properties (privacy URL)](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/enter-app-properties)
- [Export restrictions on cryptography](https://learn.microsoft.com/en-us/windows/apps/develop/security/export-restrictions-cryptography)
- [Windows App Certification Kit](https://learn.microsoft.com/en-us/windows/uwp/debug-test-perf/windows-app-certification-kit)
- [MSIX troubleshooting guide](https://learn.microsoft.com/en-us/windows/msix/msix-troubleshooting-guide)
- [Add-AppxPackage cmdlet (Server 2025)](https://learn.microsoft.com/en-us/powershell/module/appx/add-appxpackage?view=windowsserver2025-ps)
