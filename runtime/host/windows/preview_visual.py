from __future__ import annotations

from typing import TYPE_CHECKING

from . import tars
from .feedback import PreviewFailure, Reason, model_step, observe
from .openflow import OpenRequest, open_app
from .selection import select_open, select_target
from .preview_conversation import show_answer
from .conversation import Intent, classify
from .fastpress import quick_target
from .fastscroll import ScrollDecision, quick_scroll

if TYPE_CHECKING:
    from .escape import NativeEscapeWatcher
    from .preview import VoicePreview
    from .preview_screen import PreviewScreen
    from .preview_setup import Selector

RESULT_SECONDS = 8
ACTION_PREVIEW_SECONDS = 0.4
SCROLL_PREVIEW_SECONDS = 0.15


def select_and_show(preview: VoicePreview, text: str, code: str, selector: Selector,
                    wording: dict[str, str], watcher: NativeEscapeWatcher) -> None:
    """Plan against the current window, refreshing after an incidental focus change."""
    for _ in range(2):
        preview._check()
        preview._note(wording["seeing"], RESULT_SECONDS)
        screen = observe(preview.host.preview_reader.capture)
        scroll = quick_scroll(text, screen, wording)
        if scroll is not None:
            try:
                show_scroll(preview, screen, scroll, wording, watcher)
            except PreviewFailure as error:
                if error.reason == Reason.FOCUS_CHANGED:
                    continue
                raise
            return
        quick = quick_target(text, screen.snapshot, wording)
        if quick is not None:
            try:
                preview._show_target(screen, quick, wording, watcher)
            except PreviewFailure as error:
                if error.reason == Reason.FOCUS_CHANGED:
                    continue
                raise
            return
        if screen.snapshot.elements:
            model_step(lambda: selector.prime(screen.snapshot), Reason.SELECTOR)
            actions = model_step(lambda: list(selector.plan(code, text, screen.snapshot, [])), Reason.SELECTOR)
            if (name := select_open(actions)) is not None:
                open_app(preview, OpenRequest(name, text, getattr(getattr(selector, "last", None), "text", None)))
                return
            target = select_target(actions)
        else:
            target = None
        current = observe(preview.host.preview_reader.capture)
        if current.tree.target.hwnd != screen.tree.target.hwnd:
            continue
        if target is None and classify(text, wording) == Intent.ACTION and tars.enabled():
            preview._check()
            visual = None
            try:
                visual = model_step(lambda: observe(lambda: preview.ask_visual(
                    screen, preview.host.preview_reader, text, preview._check)), Reason.SELECTOR)
            except PreviewFailure as error:
                if error.reason == Reason.FOCUS_CHANGED:
                    continue
                if error.reason != Reason.SELECTOR:
                    raise
            if visual is not None:
                try:
                    if isinstance(visual, tars.VisualAnswer):
                        show_answer(preview, visual.text)
                    elif visual.button is None:
                        show_visual(preview, screen, visual, wording, watcher)
                    else:
                        preview._show_target(screen, visual.button, wording, watcher)
                except PreviewFailure as error:
                    if error.reason == Reason.FOCUS_CHANGED:
                        continue
                    raise
                return
        if target is None:
            answer = (wording["no_action"] if classify(text, wording) == Intent.ACTION else
                      preview.respond(text, code, wording, preview._check))
            preview._check()
            show_answer(preview, answer)
            return
        try:
            preview._show_target(screen, target, wording, watcher)
        except PreviewFailure as error:
            if error.reason == Reason.FOCUS_CHANGED:
                continue
            raise
        return
    raise PreviewFailure(Reason.FOCUS_CHANGED)


def show_scroll(preview: VoicePreview, screen: PreviewScreen, scroll: ScrollDecision,
                wording: dict[str, str], watcher: NativeEscapeWatcher) -> None:
    """Show a bounded local scroll point before guarded wheel delivery."""
    monitor = screen.geometry.monitor_physical
    scale = screen.geometry.scale_percent / 100
    x, y = scroll.point
    frame = ((x - monitor.left) / scale - 16, (y - monitor.top) / scale - 16, 32.0, 32.0)
    will_scroll = observe(preview.host.actions.is_enabled)
    with preview._lock:
        preview._check()
        preview.overlay.clear()
        preview.overlay.ring(frame, ms=1000)
        preview.overlay.note(wording["pressing" if will_scroll else "suggested"], frame, ms=1000)
    if will_scroll:
        preview.wait(SCROLL_PREVIEW_SECONDS, preview._check)
        preview._check()
        observe(lambda: preview.host.actions.scroll_visual(screen, scroll, watcher.generation))
        preview._note(wording["done"], 0.6)
    else:
        preview.wait(1, preview._check)


def show_visual(preview: VoicePreview, screen: PreviewScreen, visual: tars.VisualDecision,
                wording: dict[str, str], watcher: NativeEscapeWatcher) -> None:
    """Mark a visual point before guarded native delivery, or show it in preview mode."""
    monitor = screen.geometry.monitor_physical
    scale = screen.geometry.scale_percent / 100
    x, y = visual.point
    frame = ((x - monitor.left) / scale - 16, (y - monitor.top) / scale - 16, 32.0, 32.0)
    will_click = observe(preview.host.actions.is_enabled)
    with preview._lock:
        preview._check()
        preview.overlay.clear()
        preview.overlay.ring(frame, ms=RESULT_SECONDS * 1000)
        preview.overlay.note(wording["pressing" if will_click else "suggested"], frame,
                             ms=RESULT_SECONDS * 1000)
    if will_click:
        preview.wait(ACTION_PREVIEW_SECONDS, preview._check)
        preview._check()
        observe(lambda: preview.host.actions.click_visual(screen, visual, watcher.generation))
        preview._note(wording["done"], 0.6)
        preview.wait(0.6, preview._check)
    else:
        preview.wait(RESULT_SECONDS, preview._check)
