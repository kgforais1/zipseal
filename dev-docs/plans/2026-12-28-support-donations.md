# Plan: voluntary "Support zipseal" donation link

Date: 2026-12-28
Status: draft
Linked: `TODO.md` "Add a voluntary Support zipseal link";
[Microsoft Store MSIX plan](2026-12-27-windows-store-msix.md);
[Desktop GUI plan](2026-10-10-gui.md);
[distribution investigation](../investigations/2026-12-26-distribution-and-signing.md);
`user-docs/privacy.md`, `dev-docs/releasing.md`

## Goal

Let people who want to support zipseal make a voluntary personal donation
through GitHub Sponsors from a clearly optional link/button, without adding
in-app payments, without unlocking anything, and without collecting or
transmitting data from the app. Keep the first Microsoft Store listing
donation-free so it is not coupled to commerce review; add the link later
through a normal Store app update.

## Policy constraints (checked 2026-12-28)

Microsoft Store Policies 7.20, §10.8 Financial Transactions (§10.8.2):

- Voluntary donations with **nothing digital in return** must use the
  Microsoft payment request API or a **secure third-party purchase API**.
  If the user gets digital goods/services in return (features, badge, ad
  removal, etc.) the Microsoft Store in-product purchase API is required.
  Everything in this plan is a pure tip: no features, badges or other
  returns, and the app says so.
- For an allowed third-party purchase API, identify the commerce provider,
  authenticate/confirm on the provider's page, and **note third-party
  purchase use in Partner Center** during submission. After installation,
  users may be directed to a browser to complete the transaction.
- This is a personal support link, not a charitable fundraiser; do not call
  it a charity or imply Microsoft sponsors/fundraisers it.
- There is no simple first-party Store "tip jar": Store consumable IAPs are
  for digital goods/services and using one as a pure donation risks
  certification rejection. Do not implement Store IAP.

GitHub Sponsors is the provider: GitHub hosts/authenticates/confirms the
payment and handles card/PCI and privacy on its own site; zipseal only opens
that fixed HTTPS URL in the user's default browser.

## Ordering with the Store plan

- **First Store publication stays donation-free.** Complete the existing
  [Windows Store MSIX plan](2026-12-27-windows-store-msix.md) M3–M5 first
  (listing, submission/certification, clean-VM acceptance) with the current
  UI. This avoids adding third-party commerce declarations and reviewer
  questions to the first certification.
- **Add the donation link in a later release.** Store apps can be updated by
  submitting a new package version in Partner Center (new pyproject version,
  new release tag, new MSIX artifact, update listing/privacy/commerce
  declarations, submit, certify, publish). Store users receive the update
  after certification; users of the GitHub zip/DMG/AppImage get it in that
  same normal release. No Store re-onboarding is needed.
- Record the later Store update steps in `dev-docs/releasing.md` when the
  link ships; do not mix them into the initial M3–M4 submission unless the
  link is actually present in that submitted build.

## Coordination with other plans/docs

- **GUI plan (`2026-10-10-gui.md`):** the GUI stays one window with the
  existing controls; add one subtle optional “Support zipseal” link/button
  (footer/status row or similar non-blocking place) with no modal nag and no
  startup popups. No new third-party dependency; `webbrowser` is stdlib. Keep
  the GUI plan's security rules: no settings persistence, no password/path
  changes, no archive logic in the view.
- **MSIX/Store plan (`2026-12-27-windows-store-msix.md`):** its M3/M4 steps
  remain the source for the first listing. When this plan ships, its update
  steps apply: Partner Center description must mention the optional external
  support link (in-app purchase functionality/price ranges per policy if
  applicable), the privacy URL points to the updated policy, and the
  third-party purchase declaration checkbox/notes are selected. Re-run the
  normal WACK/test-signed MSIX check and Store acceptance for the update.
- **Privacy (`user-docs/privacy.md`):** the app itself still makes no network
  connection and collects no data. Clicking Support opens the system browser
  at a fixed GitHub Sponsors URL; the app sends nothing else. GitHub handles
  the donation and has its own privacy policy. Add this sentence and keep the
  no-telemetry claim true.
- **Distribution investigation:** donation link is optional support, not a
  replacement for Store/winget/Scoop/AppImageHub distribution; no overlap
  with those TODO items.
- Do not add a `Buy Me a Coffee`/PayPal mix or multiple providers in v1: one
  provider (GitHub Sponsors) keeps policy/declaration simple.

## Design

### Link and provider

- Maintainer creates/enables GitHub Sponsors for the account (`kgforais1`),
  sets payout/tax/2FA, and provides one canonical HTTPS sponsor URL. Commit
  it as one constant in `src/zipseal/gui.py` (for example `SUPPORT_URL`) so
  both front ends/docs/tests refer to one value; never accept it from user
  input or build it from environment variables.
- Add a `Support zipseal` action in the GUI (`gui_view.py`) that calls
  `webbrowser.open(SUPPORT_URL)` only when clicked. Catch `webbrowser.Error`
  (and browser launch failure) and show a short message in the existing
  status/log area; no traceback, no retry loop, no network request in the
  app. The button is always optional; nothing changes in archive behavior.
- Add a short “Support zipseal” section/link to `README.md`, `user-docs/`
  (where it fits without cluttering install instructions), and optionally
  `.github/FUNDING.yml` (`github: [kgforais1]`) so GitHub shows Sponsor.
  Wording: “zipseal is free; optional support via GitHub Sponsors, no
  features unlocked.”

### Store update (later)

- After code/docs land and a new release is cut, upload that tag's MSIX.
- In Partner Center update the listing description/privacy URL/contact as
  needed and complete the third-party purchase declaration (identify GitHub
  Sponsors as provider; user confirms on GitHub in the browser; no digital
  return). Record the declaration and submission date in
  `dev-docs/releasing.md`'s Microsoft Store section.
- Re-run WACK on a test-signed copy of the updated real-identity MSIX, submit,
  certify, publish, and record the clean-VM Store update acceptance.
- If certification rejects the external donation link, stop and decide with
  the maintainer: use the Microsoft payment request API (payment processor
  backend), or gate/hide the Support button in Store builds (requires a
  build-channel flag and separate Store artifact; do not silently ship a
  mismatched UI). Do not switch to a Store consumable IAP tip jar.

## Tests and verification

- Unit tests for the GUI: clicking Support calls `webbrowser.open` with the
  exact `SUPPORT_URL`; opening does not happen on startup; a failing
  `webbrowser.open` shows a user-facing message and does not break the view;
  the action remains disabled only if the link is absent (it should always
  exist in normal builds). Run headless/view tests with Tk where needed;
  keep `--gui-smoke`/`--self-test` working.
- Verify no network code is added to `src/zipseal/` beyond the browser
  handoff (no `urllib`/`http`/socket); privacy page says the app opens the
  external browser only on click.
- Packaging/Store: `uv run pytest`, basedpyright, pre-commit; frozen-app
  smoke still passes; Store update uses normal release workflow (MSIX artifact,
  WACK, Partner Center submission).
- Manual: click Support on macOS/Windows (Store build after update) and
  confirm browser opens the GitHub Sponsors page; no archive or password UI
  changes; donate-free flow remains unchanged.

## Chunks (each a commit, each reviewed)

- [ ] **0. Maintainer setup (manual).** Enable GitHub Sponsors, finish
  payout/tax/2FA, confirm the canonical sponsor URL. No credentials in repo.
- [ ] **1. Support link and UI.** Add `SUPPORT_URL` in `gui.py`, the optional
  Support action in `gui_view.py` with browser-error handling, tests, README/
  user-docs links, `.github/FUNDING.yml`, privacy-page browser sentence, and
  `CHANGELOG.md`/`CHANGELOG.dev.md` entries. No Store submission yet.
- [ ] **2. Release and Store update.** After the initial Store publication is
  complete, cut the first release containing the Support link; run normal
  release checks; upload its MSIX in a new Partner Center submission with
  updated description/privacy URL and the third-party purchase declaration;
  run WACK/test-signed check; certify/publish; record Store update acceptance
  and declaration in `dev-docs/releasing.md`; update TODO/changelog and
  archive this plan.

## Verification commands

- `uv run pytest` (fast suite; add GUI view tests under the `gui` marker where
  a real Tk display is needed)
- `uv run pytest -m gui` (Tk view smoke)
- `uv run basedpyright`
- `uv run --group ci pre-commit run --all-files`
- `uv run --group ci pytest -q --cov=zipseal` (99% gate)
- Store: normal `workflow_dispatch`/tag release build, WACK, Partner Center
  certification/update acceptance.
