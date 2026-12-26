# Investigation: distribution, signing and promotion options

Date: 2026-12-26
Code: `main` at `4a31267` (v0.4.0 released; PR #63 merged)
Feeds: `TODO.md` "Next"; `dev-docs/releasing.md`;
[`../plans/2026-11-02-gui-executables.md`](../plans/2026-11-02-gui-executables.md)
Sources: official documentation checked 2026-12-26 (links below). No Partner
Center, Store, Homebrew, Flathub or Snap submission was attempted; effort
estimates are planning estimates, not measured work.

## Question

Beyond GitHub Releases, PyPI and the unsigned Windows zip, which signing,
store and promotion channels are worth pursuing, in what order, and what
would each cost in money and work?

## Current state (checked in the repository)

- **CLI:** `zipseal` is on PyPI with Trusted Publishing and PEP 740
  attestations; `uvx zipseal` and `uv tool install zipseal` work. README has
  CI, dependency-audit, Python, AES-256 and license badges. The GitHub
  repository has three topics (`archives`, `utilities`, `zipfile`), no
  homepage URL, 2 stars and 0 forks on 2026-12-26.
- **macOS GUI:** DMG with `zipseal-gui.app`, signed with a Developer ID
  Application certificate, notarized and stapled by `release.yml`'s
  `sign-macos` job using Apple secrets already stored in the `release`
  environment. The README and troubleshooting page already say "signed and
  notarized". The strict M2 clean-account manual check is open in
  `releasing.md`, not a signing gap.
- **Linux GUI:** AppImage and `.tar.gz` (x86_64, glibc 2.35+, v0.3.0+), not
  code-signed; releases include `SHA256SUMS` and GitHub build-provenance
  attestations. No entry found in AppImageHub, Flathub or the Snap Store
  (Snap/Flathub APIs and the AppImageHub feed checked 2026-12-26).
- **Windows GUI:** unsigned x64 zip (v0.4.0+); SmartScreen, Smart App Control
  and antivirus false positives are expected and documented. No Authenticode
  signature, MSIX, Microsoft Store listing, winget or Scoop manifest. M4
  manual acceptance is pending in `TODO.md`/`releasing.md`.

## Findings

| # | Finding | Evidence |
|---|---|---|
| 1 | Microsoft Store MSIX is the cheapest and strongest Windows path: the Store re-signs packages for free, users get no SmartScreen prompt on Store installs, updates are delivered by the Store, and Intune can deploy it. Both individual and company developer accounts are free as of 2026. | [Code signing options](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options) (updated 2026-11-10); [publish first app](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/publish-first-app) (updated 2026-12-04); [individual registration](https://learn.microsoft.com/en-us/windows/apps/publish/whats-new-individual-developer) (updated 2026-04-18); [company registration](https://blogs.windows.com/windowsdeveloper/2026/05/07/publish-to-microsoft-store-as-a-company-now-with-free-registration-and-faster-onboarding/) (2026-05-07). |
| 2 | The Store accepts unsigned MSIX uploads; Microsoft re-signs after certification. A desktop app in MSIX needs the restricted `runFullTrust` capability, which must be declared/justified in the submission; the manifest identity (package name, publisher, version, x64) must match the Partner Center app. | [App package requirements](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/app-package-requirements) (updated 2026-08-24); [app capability declarations](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/app-capability-declarations); [create a submission](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/create-app-submission) (updated 2026-08-24). |
| 3 | The Store MSI/EXE route is worse for zipseal: the publisher must Authenticode-sign the installer and every PE file with a CA-trusted certificate, host a versioned HTTPS installer URL, and the Store does not push updates. We have no installer today. | [Choose a distribution path](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/choose-distribution-path) (updated 2026-10-07); [MSIX app package requirements](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/app-package-requirements). |
| 4 | For direct-download Windows signing, Azure Artifact Signing (formerly Trusted Signing) is Microsoft's recommended service: about $9.99/month (Azure pricing page: Basic 5,000 signatures/month, Premium 100,000 signatures/month), no hardware token, CI-friendly, but paid Azure subscription required; individuals only in the US/Canada (organizations US/Canada/EU/UK). Signing builds SmartScreen reputation over time; new signed releases can still warn. | [Code signing options](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options); [Artifact Signing pricing](https://azure.microsoft.com/en-us/pricing/details/artifact-signing/); [Artifact Signing FAQ](https://learn.microsoft.com/en-us/azure/artifact-signing/faq) (updated 2026-11-20). |
| 5 | OV certificates cost about $150–300/year plus an HSM or hardware token (required by CA/B Forum rules since June 2023) and are worldwide; EV certificates cost $400+/year and since 2024 no longer bypass SmartScreen, so EV is not recommended for this project. | [Code signing options](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options). |
| 6 | SignPath Foundation offers free code signing for qualifying open-source projects, but requires an OSI license, active maintenance, an existing release, documentable reputation, a code-signing policy on the project homepage, MFA, named roles and manual approval per signing. With 2 stars and a young history, acceptance is not assured; apply only if direct-download signing remains a goal. | [SignPath Foundation](https://signpath.org/); [terms](https://signpath.org/terms). |
| 7 | winget supports zip archives with `NestedInstallerType: portable` (Windows Package Manager 1.5+), but `winget-pkgs` requires the installer from the publisher's release location, non-interactive install/uninstall for admin and non-admin, virus-free binaries and a Windows Sandbox test. Updates are PRs against `winget-pkgs` (can be automated). Unsigned binaries may attract antivirus validation friction. | [Submit your manifest](https://learn.microsoft.com/en-us/windows/package-manager/package/repository) (updated 2026-07-14); [installer manifest schema](https://github.com/microsoft/winget-pkgs/blob/master/doc/manifest/schema/1.12.0/installer.md). |
| 8 | Scoop Extras accepts GUI manifests with `url`/`hash`/`extract_dir`/`shortcuts` and `autoupdate`; contribution is a simple PR, no signing requirement, and suits the existing zip directly. | [Scoop concepts](https://scoop.sh/); [ScoopInstaller/Extras](https://github.com/ScoopInstaller/Extras). |
| 9 | macOS signing/notarization is already complete in `release.yml`; the remaining macOS work is the strict M2 acceptance and keeping the $99/year Apple Developer Program membership active. App Store distribution is not a fit: the app is sold nowhere, is not sandboxed, and users pick arbitrary input/output files. | [Apple Developer Program enrollment](https://developer.apple.com/help/account/membership/program-enrollment/); `release.yml` `sign-macos`; `releasing.md`. |
| 10 | Official `homebrew/cask` requires notability (30 forks/watchers or 75 stars; self-submission 90 forks/watchers or 225 stars) plus livecheck and Gatekeeper-passing download. zipseal (2 stars, 0 forks) is not eligible now. A personal tap (`brew tap kgforais1/zipseal`) is allowed at any time but has little discovery. | [Package Acceptance Policy](https://docs.brew.sh/Package-Acceptance-Policy); [Acceptable Casks](https://docs.brew.sh/Acceptable-Casks); [How to create and maintain a tap](https://docs.brew.sh/How-to-Create-and-Maintain-a-Tap). |
| 11 | AppImageHub is a free, low-effort catalog: one data file PR linking the release page. Its test requires the AppImage to start without network access and show its main window within 30 seconds, plus a passing desktop file and icon, and it prefers AppStream metainfo. zipseal has no network dependency, but record an offline start before relying on the entry. | [Distributing AppImages](https://docs.appimage.org/packaging-guide/distribution.html); [AppImageHub data](https://github.com/AppImage/appimage.github.io). |
| 12 | Flathub is not a quick win: builds must be entirely from source with no precompiled binaries (so the PyInstaller freeze is out), dependencies and runtime must be source-built, sandbox portals are mandatory, the project needs a meaningful release history, and the AI policy forbids AI agents from opening/automating submissions and requires human-authored manifests. A Tkinter app would also need portal-based file access instead of native Tk dialogs to work well in the sandbox. Defer. | [Flathub requirements](https://docs.flathub.org/docs/for-app-authors/requirements) (checked 2026-12-26). |
| 13 | Snap Store has a free publisher account and strict confinement with interfaces such as `home` and `x11`; packaging the frozen tree needs a snapcraft spike and a strict-confinement/Tk file-dialog test (external drives, portals). No Snap packaging exists today. Lower priority than AppImageHub, optional if Linux desktop demand appears. | [Snap confinement](https://snapcraft.io/docs/explanation/security/snap-confinement/); [home interface](https://snapcraft.io/docs/reference/interfaces/home-interface/); [x11 interface](https://snapcraft.io/docs/reference/interfaces/x11-interface/). |
| 14 | Cheap promotion gaps: GitHub repository homepage URL is blank and only three topics are set; PyPI classifiers omit Windows; README already has badges and copy-paste install commands. Screenshots/logos for the Store must be uploaded to Partner Center (repo policy blocks committed raster images). | GitHub API for `kgforais1/zipseal` (2026-12-26); `pyproject.toml`; `README.md`. |

## Cost and effort

| Option | Money | Effort (planning) | Payoff | Recommendation |
|---|---:|---:|---|---|
| Microsoft Store MSIX | $0 (Store re-signs) | 2–4 person-days for manifest, logos, `makeappx`, local sideload test, Store listing/age rating, plus a few business days certification | No SmartScreen prompt for Store installs, automatic updates, Store search and Intune | **Do first** |
| AppImageHub entry + AppStream metainfo | $0 | 0.5–1 day | Free Linux catalog listing and metadata for software centers | **Do next** |
| winget manifest | $0 | 0.5–1 day (then automation) | `winget install` discoverability for Windows power users | Do after Store/signing; cheap but validation can reject unsigned binaries |
| Scoop Extras manifest | $0 | ~0.5 day | Easy zip install/update for Scoop users | Do alongside winget |
| SignPath Foundation | $0 if accepted | 1–2 days setup, review may take time | Signed direct-download PE files under a trusted OSS identity | Apply if direct zip remains important; acceptance uncertain at current notability |
| Azure Artifact Signing | ~$9.99/month + paid Azure sub | 1–2 days integration/validation | Reduces SmartScreen severity but warnings persist until reputation builds | Only if direct downloads stay primary and eligibility fits; not needed for Store |
| OV / EV certificate | $150–300/yr + HSM / $400+/yr | 1–3 days plus token/HSM handling | OV equals Artifact Signing reputation; EV no longer bypasses SmartScreen | Avoid |
| Homebrew tap (own) | $0 | ~0.5 day | `brew` install for a small audience | Optional; official cask blocked by notability |
| Flathub | $0 | multi-day to multi-week | Large Linux catalog | Defer until source-build packaging, sandbox portals and project history exist; human-only submission |
| Snap Store | $0 | 1–2 days spike + review | Extra Linux catalog | Defer unless Linux demand appears |
| Windows MSI/EXE Store route | signing cost + installer work | 2–4 days | Store listing without MSIX, no auto-updates | Skip; MSIX is simpler and free |

## Recommendation

1. **Windows Store MSIX first.** Register a free developer account (individual
   is simplest; company is free too but needs D-U-N-S or business documents),
   reserve the `zipseal` name, and run a packaging spike
   on `windows-2025`: build an MSIX from the existing PyInstaller onedir
   output with `AppxManifest.xml` (`Windows.Desktop`, x64,
   `runFullTrust` restricted capability, `EntryPoint="Windows.FullTrustApplication"`
   — the documented equivalent of `uap10:TrustLevel="mediumIL"` plus
   `uap10:RuntimeBehavior="packagedClassicApp"`),
   store logos rendered from the existing icon generator, and
   `makeappx.exe`. Install the package in a clean Windows VM (test-signed or
   sandbox/dev mode) and run `--self-test` and the GUI round trip before
   submitting. Note Partner Center identity values in the manifest, then
   submit through Partner Center and cover the listing requirements
   (description, screenshots, category, age rating; privacy policy not needed
   if nothing is collected). Keep the GitHub zip as the direct-download
   fallback; Store updates require a Store submission per release and
   certification takes a few business days.
2. **Low-cost discovery in parallel:** add an AppImageHub data PR (after
   confirming the offline start) and AppStream metainfo; add winget and Scoop manifests; set the GitHub repository
   homepage and more topics (`aes-256`, `file-encryption`, `zip`,
   `encryption`, `desktop-app`, `tkinter`); add the Windows OS classifier to
   `pyproject.toml`.
3. **Direct-download signing only if needed:** if Windows users keep
   downloading the zip, apply to SignPath Foundation (free if accepted) or use
   Azure Artifact Signing (~$9.99/month, US/Canada individual or eligible
   organization). Sign every release; do not buy EV. This does not replace the
   Store route and does not guarantee immediate SmartScreen trust.
4. **macOS:** no signing/notarization project is needed; keep the existing
   Developer ID/notary setup and close the strict M2 clean-account check.
   Consider a personal Homebrew tap now or the official cask after notability
   thresholds; skip the Mac App Store.
5. **Linux:** AppImageHub + AppStream first; defer Flathub (source build,
   portals, human-only AI policy) and Snap (spike needed), and add AUR/Nix
   only on demand from users.

## Sources

All checked 2026-12-26. Microsoft docs show their update dates above; policy
and pricing details can change.

- Microsoft Learn: [code signing options](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options),
  [publish first app](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/publish-first-app),
  [choose distribution path](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/choose-distribution-path),
  [MSIX app package requirements](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/app-package-requirements),
  [create app submission](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/create-app-submission),
  [app capability declarations](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/app-capability-declarations),
  [individual registration](https://learn.microsoft.com/en-us/windows/apps/publish/whats-new-individual-developer),
  [Artifact Signing FAQ](https://learn.microsoft.com/en-us/azure/artifact-signing/faq),
  [winget manifest submission](https://learn.microsoft.com/en-us/windows/package-manager/package/repository),
  [winget installer schema](https://github.com/microsoft/winget-pkgs/blob/master/doc/manifest/schema/1.12.0/installer.md).
- Microsoft: [Artifact Signing pricing](https://azure.microsoft.com/en-us/pricing/details/artifact-signing/),
  [company registration blog](https://blogs.windows.com/windowsdeveloper/2026/05/07/publish-to-microsoft-store-as-a-company-now-with-free-registration-and-faster-onboarding/).
- SignPath: [Foundation](https://signpath.org/), [terms](https://signpath.org/terms).
- Apple: [Developer Program enrollment](https://developer.apple.com/help/account/membership/program-enrollment/).
- Homebrew: [Package Acceptance Policy](https://docs.brew.sh/Package-Acceptance-Policy),
  [Acceptable Casks](https://docs.brew.sh/Acceptable-Casks),
  [Adding Software](https://docs.brew.sh/Adding-Software-to-Homebrew),
  [taps](https://docs.brew.sh/How-to-Create-and-Maintain-a-Tap).
- Flathub: [requirements](https://docs.flathub.org/docs/for-app-authors/requirements).
- AppImage: [distributing AppImages](https://docs.appimage.org/packaging-guide/distribution.html),
  [AppImageHub](https://github.com/AppImage/appimage.github.io).
- Scoop: [concepts](https://scoop.sh/), [Extras bucket](https://github.com/ScoopInstaller/Extras).
- Snap: [confinement](https://snapcraft.io/docs/explanation/security/snap-confinement/),
  [home interface](https://snapcraft.io/docs/reference/interfaces/home-interface/),
  [x11 interface](https://snapcraft.io/docs/reference/interfaces/x11-interface/).
