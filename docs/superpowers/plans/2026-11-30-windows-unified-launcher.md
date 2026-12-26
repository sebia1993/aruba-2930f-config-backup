# Windows unified installer/launcher implementation plan

**Goal:** Apply the user's 16 Windows distribution requirements to the active
local web product while retaining the existing desktop compatibility package.

**Spec:** The user request and `docs/WINDOWS_DISTRIBUTION.md`.

**Architecture:** A C# `asInvoker` download EXE embeds an Inno Setup installer.
The installed C# application entry starts the existing embedded CPython web
application. Program files and persistent user state remain separate. The
wrapper, installer and running application share explicit lifecycle gates.

**Tech stack:** .NET Framework supplied with Windows 11, Inno Setup 6, existing
CPython 3.14.3 x64 embedded distribution, standard-library Windows integration.

## Decisions and constraints

- Base: `main` at `9cff97524d20f171becebc0ee4381931bf204893`.
- Isolated branch: `feature/windows-unified-launcher`; the user's branch field
  was a placeholder. No existing feature branch or main is changed directly.
- Latest primary distribution is local-web 1.34.0; this feature is web 1.35.0.
  Desktop 0.11.0 and its independent version/tag channel remain compatible.
- Public artifact: `Aruba2930F.exe`; actual installed entry:
  `Aruba2930F.App.exe`. Distinct names prevent accidental wrapper recursion.
- Program root: `%LOCALAPPDATA%\Programs\Aruba2930FLocalWeb`.
- Keep `%LOCALAPPDATA%\Aruba2930FLocalWeb\data` unchanged. Do not copy live
  SQLite files, rewrite trust pins, delete logs, or migrate into ProgramData.
- No service, auto-start, automatic network access, device commands or forced
  application termination. The user's 2026-11-30 application of common v2.7
  instructions includes final release publication and one completion email
  after all applicable gates, through the repository's existing merge policy.
- Default per-user install requires no UAC, Python installation, shell command,
  environment variable or package manager on an end user's computer.
- Numeric version gating applies to every public operation and the inner setup.
- Unknown installed version is a repair blocker, never permission to overwrite.
- The existing portable source payload content checks and lockfiles remain gates.

## Task 1 — Runtime activation and coordination

Files: `local-web/server.py`, `local-web/localweb/windows_shell.py`, focused tests.

- [ ] Test configured paths, owned browser-window activation and cleanup.
- [ ] Keep data-directory locking and add installed-mode named application mutex.
- [ ] Open installed UI in an Edge app window with a dedicated per-user profile;
  restore the existing matching window on repeated launches.
- [ ] Keep portable behavior; make errors reflect the launch form actually used.
- [ ] Verify no job/authentication lifecycle changes; record host limitations.

## Task 2 — Launcher policy and app entry

Files: `tools/download-launcher.cs`, tests and manifest, `tools/app-launcher.cs`.

- [ ] Test state policy, malformed/incomplete metadata, explicit option routing,
  numeric comparison, every downgrade path and Windows quoting.
- [ ] Classify missing, complete, incomplete-with-known-version and unknown state.
- [ ] Inspect complete payload manifest and registry version floor.
- [ ] Serialize user operations, preserve runtime locks, extract verified setup.
- [ ] Keep install switches separate from allowlisted application arguments.
- [ ] Launch only after setup success and installed payload revalidation.

## Task 3 — Product config and installer build

Files: `packaging/windows-product.json`, `tools/windows_product.py`,
`tools/build-installer.ps1`, `tools/windows-installer.iss`, focused Python tests.

- [ ] Test config/code generation, path safety and manifest coverage.
- [ ] Compile product constants, app entry, launcher policy tests and public EXE.
- [ ] Reuse verified portable ZIP as staging input; bundle all runtime/resources.
- [ ] Inno enforces per-user fixed paths, active-app blocking, downgrade prevention,
  completion marker, uninstaller and shortcuts; preserve all user data.
- [ ] Generate digest/provenance for final EXE; never ship the inner setup separately.

## Task 4 — Final EXE validation and CI/release integration

Files: `tools/hosted_standard_user_validation.ps1`,
`tools/installed_distribution_validation.py`, `.github/workflows/ci.yml`, docs.

- [ ] Drive the actual final download EXE for first install, direct startup,
  repeated startup, version retention, incomplete repair, update and uninstall.
- [ ] Use an isolated Windows test account with a real profile where supported;
  record OS/build and identity. Use temporary/synthetic state, no device access.
- [ ] Test preserved SQLite/trust/history sentinels; prohibit repair of a newer
  partial installation by an older download EXE.
- [ ] CI upload includes public EXE, digest and lifecycle evidence.
- [ ] Existing web publication gate consumes the verified EXE as primary download
  and keeps the compatibility ZIP; never publish on a feature branch.
- [ ] Update AGENTS, detailed policy and user-facing launch instructions.

## Review focus

1. A portable server already using canonical data must block file replacement.
2. A malformed/missing marker must not permit downgrade using an old download.
3. Simultaneous first starts must yield one setup and one application server.
4. Browser activation must match the app's profile, not a coincidental page title.
5. Interrupted setup must not leave a completed-install marker; uninstall must
   not erase DBs, host keys, backup output or browser profile.

## Evidence ledger

- Initial inspection: no current installer or Windows service; web data already
  separate from binary payload. AWQM reference observed at
  `5c04e35ba40c5dc629076e41534cca16ed4b2f56` on `feature/unified-launcher`.
- Ruling: apply to active local web product — matches main and current releases;
  bundling the older Qt GUI would change the default user experience.
- Ruling: implement in the new feature branch and open review/build evidence;
  release publication remains separately gated by existing main release policy.
