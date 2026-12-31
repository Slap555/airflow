# Windows UI-TARS visual fallback

The optional UI-TARS 1.5 7B path runs only for an Actions turn that the local selector could not
turn into a verified target. It does not replace UI Automation or the native action guards. It
captures the verified foreground window into memory, refuses a tree with redacted branches, and
rechecks window identity and geometry before and after the capture. A model click is accepted only
if its normalized point falls inside exactly one enabled, visible, named UIA button in the same
snapshot. The usual overlay and native focus, token, password, geometry and double Escape checks
still run before any input. Unsupported actions, ambiguous points and missing UIA buttons do not
produce desktop input.

To configure a controlled test, set `AIRFLOW_UI_TARS_ENABLED=1`, enable the existing Airflow cloud
consent, and supply `MODAL_KEY` and `MODAL_SECRET` in the launching process's private environment.
The endpoint and model identifier are fixed in `runtime/host/windows/tars.py`. Keep credentials out
of the repository, terminal history, screenshots and diagnostic logs. `AIRFLOW_ENABLE_SENDINPUT=1`
and a DLL built with `desktop-input` remain necessary for a real click; without both, the model's
UIA-backed suggestion is preview only. No screenshot is saved to disk by this path.

The Modal deployment has not yet passed a live startup and inference test. First verify the
service independently with the user's credentials, then test a harmless visible button with
input disabled. Check its actual chat response format and coordinate convention before enabling
input in a controlled application. The code does not assume a successful server response or
automatically retry actions after a provider error.
