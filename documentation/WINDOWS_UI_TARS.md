# Windows UI-TARS visual fallback

The optional UI-TARS 1.5 7B path runs only for an Actions turn that the local selector could not
turn into a verified target. It does not replace UI Automation or the native action guards. It
captures the verified foreground window into memory, refuses a tree with redacted branches, and
rechecks window identity and geometry before and after the capture. A model click is accepted only
if its normalized point stays inside the verified window. A unique UIA button uses the usual
button action. Otherwise, the native MTA worker verifies the current window, process token,
password state, UIA ancestry and physical point before the bounded coordinate click. The overlay
appears before delivery. Unsupported actions and points outside the window produce no input.

Common spoken scroll requests in Spanish and English take a local route before Qwen or UI-TARS.
One turn moves one wheel detent at the center of the verified window. The native worker checks
the window, token, password state, point and double Escape generation again immediately before
the wheel event. The overlay still previews the point when input is disabled. This does not yet
implement drag, arbitrary keyboard shortcuts or scrolling across multiple displays.

To configure a controlled test, set `AIRFLOW_UI_TARS_ENABLED=1`, enable the existing Airflow cloud
consent, and supply `MODAL_KEY` and `MODAL_SECRET` in the launching process's private environment.
The endpoint and model identifier are fixed in `runtime/host/windows/tars.py`. Keep credentials out
of the repository, terminal history, screenshots and diagnostic logs. `AIRFLOW_ENABLE_SENDINPUT=1`
and a DLL built with `desktop-input` remain necessary for a real click; without both, the model's
UIA-backed suggestion is preview only. No screenshot is saved to disk by this path.

The code does not assume a successful server response or automatically retry actions after a
provider error. Test the model's response format and coordinate convention with input disabled
before enabling a controlled action on a physical machine.
