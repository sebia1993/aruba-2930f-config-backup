# Aruba 2930F Config Backup

The Windows desktop application lives in `src/aruba2930f_backup`. The portable
browser application lives in `local-web/`, with its own copy of the SSH core.
Use Python 3.14. Start the local web UI with `local-web/Start-Local-Web.cmd` in
the portable distribution or run `python local-web/server.py` from source.

Run `python -m pytest` for the desktop application. From `local-web`, set
`PYTHONPATH=core` and run `python -m unittest discover -s tests`. The Windows
CI also exercises browser flows and the packaged runtime. Use temporary data
directories, simulated switches and documentation addresses in tests. Keep
credentials, device output, inventories and generated packages out of Git.

Read `local-web/AGENTS.md` for packaging and release instructions. For Ping behavior and field validation, consult `docs/PING_TEST_DEVELOPMENT_PLAN_KO.md`.
Run device commands only on explicit operator action or within a bounded test
the operator started. Preserve existing SSH trust, authorization and shared job
coordination. Field verification and publication are separate from development.

## Windows user experience and distribution verification

The primary current product is the local web application. Its default Windows
11 x64 download is `Aruba2930F.exe`: double-clicking installs for the current
user if needed, updates an older installation while preserving user data, or
opens an equal/newer installed version without reinstalling. The installed
entry is `Aruba2930F.App.exe`. Users must not need Python, development tools,
environment changes, extraction commands, or terminal commands to run it.

Read `docs/WINDOWS_DISTRIBUTION.md` before changing packaging, entry points,
installation detection, version routing, app activation or release automation.
Product identity comes from `packaging/windows-product.json`. Preserve stable
AppId, data folder and single-instance identifiers across upgrades. Program
files belong under the user's Programs folder; database, trust pins, outputs,
logs and browser profile remain outside the installation tree.

Never force-kill an active device job to update or uninstall. Check the native
app mutex AND the canonical data-directory lock, including the old portable
app. Unknown or newer incomplete installations must not be overwritten by an
older EXE. An interrupted-install marker is a version floor. Installer options
and application options have separate allowlists; explicit options never bypass
version checks. No Windows service is needed for this interactive application.

Validate the final public EXE, not only Python modules or the inner setup.
Record its SHA-256 and the tested source commit. Exercise first installation,
automatic launch, same-version reuse, existing-window restoration, update,
repair, downgrade rejection, uninstall, and preserved data with a disposable
standard-user profile. Keep test identities, switches and data synthetic.
Packaging-transition fixtures use current source at different version numbers;
do not describe them as historical-release regression evidence.

GitHub-hosted Windows Server tests do not prove a Windows 11 client desktop
test. Report automated results, actual Windows 11 checks and real-device checks
separately. Publish only artifacts whose provenance and successful lifecycle
report match their exact bytes, through the existing reviewed main-release gate.
Development on a feature branch does not itself authorize merging, tagging,
release publication or sending mail.

For WIN-DIST-001, the user applied common development instructions v2.7 on
2026-11-30, explicitly including the final verified release and one completion
email. Follow the existing merge/protection policy and all release gates; keep
recipient details outside this public repository. Use DEVELOPMENT_LOG.md and
the feature PR as the progress record, with exact source SHA, commands, actual
results and KST timestamp. Do not make documentation-only commits to retrigger
CI. Batch related fixes, wait for the candidate's current CI, and distinguish
implementation, automated verification and user field verification. Record the
12 applicable quality areas and requirement-to-evidence mapping in the detailed
Windows distribution policy. Never substitute an Actions artifact for the final
GitHub Release asset or record email success without a confirmed send result.
