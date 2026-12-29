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
through the chosen provider page — GitHub Sponsors preferred, with a PayPal
donation link as fallback if GitHub Sponsors approval is delayed or rejected —
from a clearly optional link/button, without adding in-app payments, without
unlocking anything, and without collecting or transmitting data from the app.
Keep the first Microsoft Store listing donation-free so it is not coupled to
commerce review; add the link later through a normal Store app update.

## Policy constraints (checked 2026-12-28)

Microsoft Store Policies 7.20, §10.8 Financial Transactions (§10.8.2):

- Voluntary donations with **nothing digital in return** must use the
  Microsoft payment request API or a **secure third-party purchase API**.
  If the user gets digital goods/services in return (features, badge, ad
  removal, etc.) the Microsoft Store in-product purchase API is required.
  Everything in this plan is a pure tip: no features, badges, benefits or
  other returns, and the app says so.
- For an allowed third-party purchase API, identify the commerce provider,
  authenticate/confirm on the provider's page, and **note third-party
  purchase use in Partner Center** during submission. After installation,
  users may be directed to a browser to complete the transaction.
- The in-product control must name the provider before handoff: label it
  **“Support zipseal on GitHub Sponsors”** or **“Support zipseal via PayPal”**
  (or equivalent copy naming the chosen provider). The click is the
  user-initiated handoff; the provider authenticates, confirms and processes
  the payment on its own HTTPS page. The app does not collect payment data.
- This is a personal support link, not a charitable fundraiser; do not call
  it a charity or imply Microsoft sponsors/fundraisers it.
- There is no simple first-party Store "tip jar": Store consumable IAPs are
  for digital goods/services and using one as a pure donation risks
  certification rejection. Do not implement Store IAP.
- §10.8.4 metadata: the Store description must describe the optional
  external donation accurately and the actual amount model/price range shown
  by the configured provider page (for example “user chooses the amount” if
  there is no fixed tier), and must not imply digital goods or features in
  return.

**Provider choice and fallback:** GitHub Sponsors is preferred. A PayPal
donation/payment link is an acceptable fallback if GitHub Sponsors approval
is still pending or is rejected. The first release with a Support control
uses exactly one provider (do not show both in v1 unless the Store
declaration explicitly covers both): the UI label, fixed URL, privacy text,
Store description/Partner Center declaration, and tests all name that
provider. Switching providers later requires a new app release and Store
update/declaration. Whichever provider is chosen must be set up for
voluntary personal support with no benefits/rewards/tiers, and its page
shows the amount options and confirmation; GitHub Sponsors or PayPal handles
authentication, card/PCI compliance and its own privacy policy.

The chosen provider hosts/authenticates/confirms the payment on its own site;
zipseal only opens that fixed HTTPS URL in the user's default browser.

## Ordering with the Store plan (hard gate)

- **First Store publication stays donation-free and is a prerequisite.**
  Complete the existing [Windows Store MSIX plan](2026-12-27-windows-store-msix.md)
  M3–M5 first (listing, submission/certification, clean-VM acceptance) with
  the current UI and README. The first Store-submitted tag, MSIX package and
  Store listing must not contain the Support link or donation wording.
- **Chunk 1 must not merge to `main` or cut a release before that gate.**
  It may be prepared and reviewed on a branch, but the first post-packaging
  release tag used for the first Store submission must precede the Support
  link. Verify before merging chunk 1 that the initial Store package and
  listing are live/done and contain no Support link (README included).
  When the initial M5 archives the Store plan, update its inbound links in
  this plan, `dev-docs/releasing.md` and `CHANGELOG.dev.md` from
  `dev-docs/plans/2026-12-27-windows-store-msix.md` to the archived
  `dev-docs/plans/archive/2026-12-27-windows-store-msix.md` (with correct
  relative prefixes). When either plan is moved to `plans/archive/`, its own
  outbound relative links must be rewritten too (for example `../investigations/…`
  becomes `../../investigations/…`, and a link to an active sibling plan becomes
  `../<plan>.md`); verify the moved file's links before committing.
- **Add the donation link in a later tagged release and Store update.** Store
  apps can be updated by submitting a new package version in Partner Center
  (new pyproject version, new release tag, new MSIX artifact, updated
  listing/privacy/commerce declarations, submit, certify, publish). Store
  users receive the update after certification; users of the GitHub
  zip/DMG/AppImage get it in that same normal release. No Store re-onboarding
  is needed.
- Record the later Store update steps in `dev-docs/releasing.md` when the
  link ships; do not mix them into the initial M3–M4 submission unless the
  link is actually present in that submitted build.

## Coordination with other plans/docs

- **GUI plan (`2026-10-10-gui.md`):** the GUI stays one window with the
  existing controls; add one subtle optional button naming the chosen
  provider (“Support zipseal on GitHub Sponsors” or “Support zipseal via
  PayPal”) in a footer/status row or similar non-blocking place with no
  modal nag and no startup popups. No new third-party dependency;
  `webbrowser` is stdlib. Keep the GUI plan's security rules: no settings
  persistence, no password/path changes, no archive logic in the view.
- **SPEC.md §5.1 and user docs:** adding a GUI control is a behavior change.
  Update `SPEC.md` §5.1 and `user-docs/gui.md` in the same implementation
  commit (optional control, fixed URL, click-only browser handoff, no
  telemetry/password/archive effect) and bump `Last reviewed:` markers.
- **MSIX/Store plan (`2026-12-27-windows-store-msix.md`):** its M3/M4 steps
  remain the source for the first listing. When this plan ships, its update
  steps apply: Partner Center description mentions the optional external
  donation via the chosen provider (GitHub Sponsors or PayPal; no digital
  goods/services in return, actual amount model/price range), the privacy URL points to the updated policy,
  and the third-party purchase declaration checkbox/notes are selected.
  Re-run the normal WACK/test-signed MSIX check and Store acceptance for the
  update; assert the downloaded MSIX comes from a release-tag run (never a
  `workflow_dispatch` rehearsal artifact).
- **Privacy (`user-docs/privacy.md`):** rewrite the opening rather than only
  appending a sentence so there is no contradiction: zipseal itself makes no
  network requests, sends no telemetry and collects no data; clicking Support
  asks the system browser to open the fixed chosen-provider URL (GitHub
  Sponsors or PayPal) and the app sends nothing else; the provider handles
  the donation under its own privacy policy. Update
  `user-docs/troubleshooting-app.md`'s no-network-request
  wording the same way, and update `dev-docs/releasing.md`'s Store privacy
  answers/notes to distinguish zipseal's lack of telemetry from the optional
  provider browser handoff.
- **Distribution investigation:** donation link is optional support, not a
  replacement for Store/winget/Scoop/AppImageHub distribution; no overlap
  with those TODO items.
- Do not add multiple providers (for example GitHub Sponsors and PayPal
  together) in v1: one chosen provider keeps the policy declaration and Store
  review simple. If GitHub Sponsors approval is pending, ship the planned
  first support release with the PayPal fallback instead, or wait for
  approval; record the decision in the release/Store notes.

## Design

### Link and provider

- Maintainer sets up the chosen provider: enable GitHub Sponsors for the
  account (`kgforais1`) preferred, or configure a PayPal donation/payment
  link as fallback if GitHub Sponsors approval is still pending or rejected.
  Finish payout/tax/2FA, verify no benefits/rewards/tiers, and record the
  chosen provider name, one canonical HTTPS URL, and the actual amount
  model/price range for the Store listing. If no-benefits cannot be
  guaranteed, use the other provider/configuration or keep the Store build
  donation-free.
- Commit the URL as one constant in `src/zipseal/gui.py` (for example
  `SUPPORT_URL`) so front ends/docs/tests refer to one value; never accept it
  from user input or build it from environment variables.
- Add a `View` method in `gui_view.py` for the action (keeps Tk/browser logic
  testable) wired to a subtle **“Support zipseal on GitHub Sponsors”** or
  **“Support zipseal via PayPal”** button naming the chosen provider, that
  calls `webbrowser.open(SUPPORT_URL)` only when clicked. Treat a
  `False` return value or any `webbrowser.Error`/exception as a user-facing
  failure: show a short generic message in the existing status/log area, no
  traceback, no retry loop, no network request in the app, no archive/password
  effect. The control is always present in normal builds (no “disabled when
  absent” state; no build-channel flag).
- Add a short “Support zipseal” section/link to `README.md`, `user-docs/`
  (where it fits without cluttering install instructions), and, if GitHub
  Sponsors is the chosen provider, optionally `.github/FUNDING.yml`
  (`github: [kgforais1]`) so GitHub shows Sponsor. Wording: “zipseal is free;
  optional support via [chosen provider], no features unlocked.”

### Store update (later)

- After code/docs land and a new release tag is cut, upload that tag's MSIX
  (never a `workflow_dispatch` rehearsal artifact); assert the tag/version
  matches `pyproject.toml` before download/upload.
- In Partner Center update the listing description/privacy URL/contact and
  complete the third-party purchase declaration (identify the chosen provider
  — GitHub Sponsors or PayPal — as provider; user confirms on the provider's
  page in the browser; no digital goods/services in return; record the actual
  amount model/price range). Record the declaration, answers and submission
  date in `dev-docs/releasing.md`'s Microsoft Store section.
- Re-run WACK on a test-signed copy of the updated real-identity MSIX, submit,
  certify, publish, and record the clean-VM Store update acceptance.
- If certification rejects the external donation link, stop and decide with
  the maintainer: use the Microsoft payment request API (payment processor
  backend), or gate/hide the Support button in Store builds (requires an
  explicit build-channel flag and separate Store artifact; do not silently
  ship a mismatched UI). Do not switch to a Store consumable IAP tip jar.

## Tests and verification

- Tk view test in `tests/test_gui_view.py` (`@pytest.mark.gui`):
  monkeypatch `webbrowser.open` in the view module; clicking the Support
  button calls it with the exact `SUPPORT_URL`; opening never happens on
  startup; a `False` return and a raised `webbrowser.Error`/exception each
  show a status/log message without traceback and leave archive controls
  untouched.
- Unit test for `SUPPORT_URL` (fixed HTTPS URL of the chosen provider, no
  user input) and the browser-failure helper in a headless test where possible.
- Verify no network code is added to `src/zipseal/` beyond the browser
  handoff (no `urllib`/`http`/socket); privacy page and troubleshooting page
  state that the app opens the external browser only on click.
- Packaging/Store: `uv run pytest`, basedpyright, pre-commit; frozen-app
  smoke still passes; Store update uses normal tagged release workflow (MSIX
  artifact, WACK, Partner Center submission).
- Manual: click Support on macOS, Windows (Store build after update) and
  Linux/AppImage (or headless Linux browser smoke), confirm the default
  browser opens the chosen provider's page; no archive/password UI changes;
  donate-free flow remains unchanged.

## Chunks (each a commit, each reviewed)

- [ ] **Prerequisite gate (maintainer).** Finish initial Store M3–M5
  (donation-free listing/package accepted and live, README/listing contain no
  Support link) before merging chunk 1 or cutting a release with it. When M5
  archives the Store plan, update inbound links here, in
  `dev-docs/releasing.md` and in `CHANGELOG.dev.md` to the archive path.
- [ ] **0. Maintainer setup (manual).** Enable GitHub Sponsors, finish
  payout/tax/2FA, verify no benefits/rewards/tiers, and record the canonical
  URL and actual amount model/price range. If GitHub Sponsors approval is
  still pending or rejected at first support release time, configure the
  PayPal donation-link fallback instead and record that provider choice; no
  credentials in repo.
- [ ] **1. Support link and UI.** Add `SUPPORT_URL` in `gui.py`, the optional
  provider-named Support control (“Support zipseal on GitHub Sponsors” or
  “Support zipseal via PayPal”) and browser-error handling in
  `gui_view.py`, tests (`test_gui_view.py` + unit), `SPEC.md` §5.1,
  `user-docs/gui.md`, `user-docs/troubleshooting-app.md`, `user-docs/privacy.md`
  (reconciled no-network wording), `user-docs/README.md` (privacy summary
  distinguishes zipseal's own no-network/no-telemetry behavior from the
  optional browser handoff to the selected provider — GitHub Sponsors or
  PayPal), README/user-docs links, `.github/FUNDING.yml` only if GitHub
  Sponsors is selected, `dev-docs/releasing.md` privacy/update wording, and
  `CHANGELOG.md`/`CHANGELOG.dev.md` entries. Merge/release only after the
  prerequisite gate.
- [ ] **2. Release and Store update.** Cut the first release after the
  initial Store publication containing the Support link; run normal release
  checks; upload its tag MSIX in a new Partner Center submission with
  updated description/privacy URL and the third-party purchase declaration;
  run WACK/test-signed check; certify/publish; record Store update acceptance
  and declaration in `dev-docs/releasing.md`; update TODO/changelog; rewrite
  this plan's outbound relative links for `plans/archive/` and verify them
  before moving, then archive this plan.

## Verification commands

- `uv run pytest` (fast suite; add GUI view tests under the `gui` marker where
  a real Tk display is needed)
- `uv run pytest -m gui` (Tk view smoke)
- `uv run basedpyright`
- `uv run --group ci pre-commit run --all-files`
- `uv run --group ci pytest -q --cov=zipseal` (99% gate)
- Store: normal tagged release build (dispatch is rehearsal only; assert
  tag/version), WACK, Partner Center certification/update acceptance.
