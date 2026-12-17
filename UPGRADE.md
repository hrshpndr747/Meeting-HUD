# Update to Meeting HUD 1.6.0

This update is for an existing Windows source installation with a working `.venv`. For first-time setup see [SETUP.md](SETUP.md).

1. Close the HUD with its close button. Minimizing leaves it running.
2. Download the GitHub ZIP and extract it to a separate staging folder outside the current installation. Open PowerShell in the extracted folder containing `Update-MeetingHUD.ps1`.
3. Run the command below, replacing the sample path with the folder used by your existing shortcut.

```powershell
.\Update-MeetingHUD.ps1 -TargetDirectory "C:\path\to\existing\Meeting-HUD"
```

The updater checks the release hashes and the target, backs up replaced files and user settings, then verifies the installed version. It retires only known, unmodified 1.5 translation modules and tests. If it reports an older or customized file, review it separately. A stale translation test may still be discovered by Python. Keep the printed backup folder until checks pass.

Your existing environment, local models, optional native libraries, logs, shortcut, preferences and encrypted keys remain in place. No new Python packages are needed. Saved caption settings and model IDs still apply. Obsolete dictation and translation choices are ignored. Chat starts locally unless you explicitly select a new chat provider. Configure it before a meeting because saving settings restarts the app.

## Check the installation

In the updated installation folder, run the following commands.

```powershell
.\.venv\Scripts\python.exe main.py --version
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe main.py --diagnose --report logs\installation-diagnostics.json
.\.venv\Scripts\python.exe main.py --smoke-ui
```

Expect **Meeting HUD 1.6.0**. Smoke mode opens the protected window without starting capture, chat or model workers. Close it and reopen using the existing shortcut. See [TESTING-1.6.md](TESTING-1.6.md) for live checks. The optional [installation prompt](ANTIGRAVITY-INSTALL-PROMPT.md) covers the same workflow.

## Rollback

A failed copy or version check triggers a scoped rollback. For a manual restore, first close the HUD and supervisor. Read the backup's `update-record.json`. Copy entries with `existed` set to true from the backup's `application` folder to the recorded target, including retired modules. Remove only update-created entries marked false. Verify hashes against the backup. Preserve the environment, model caches and unrelated files. Restore user settings separately only if needed. Encrypted credentials remain tied to the original Windows account.
