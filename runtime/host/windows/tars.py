from __future__ import annotations

import base64
from io import BytesIO
import os
import re
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from runtime import cloud

from .preview_screen import PreviewReader, PreviewScreen

ENDPOINT = "https://slarpusa--ui-tars-1-5-7b-serve.us-east.modal.run/v1/chat/completions"
MODEL = "ByteDance-Seed/UI-TARS-1.5-7B"
COLD_START_CODES = frozenset({502, 503, 504})
CLICK = re.compile(
    r"\A(?:Thought:[^\n]*\n)?Action: click\(start_box=['\"]"
    r"(?:<\|box_start\|>)?\((\d{1,4}),(\d{1,4})\)(?:<\|box_end\|>)?['\"]\)\s*\Z"
)
FINISHED = re.compile(r"\A(?:Thought:[^\n]*\n)?Action: finished\(content=['\"]([^'\"\r\n]{1,180})['\"]\)\s*\Z")


@dataclass(frozen=True)
class VisualDecision:
    point: tuple[int, int]
    button: int | None


@dataclass(frozen=True)
class VisualAnswer:
    text: str


def enabled() -> bool:
    """Require both cloud consent and the explicit visual provider switch."""
    return os.environ.get("AIRFLOW_UI_TARS_ENABLED") == "1" and cloud.allowed()


def _headers() -> dict[str, str]:
    if not enabled():
        raise PermissionError("visual cloud use is disabled")
    key, secret = os.environ.get("MODAL_KEY", ""), os.environ.get("MODAL_SECRET", "")
    if not key or not secret or any("\n" in credential or "\r" in credential for credential in (key, secret)):
        raise PermissionError("Modal credentials are unavailable")
    return {"Modal-Key": key, "Modal-Secret": secret}


def _request(post: Callable[..., httpx.Response], headers: dict[str, str], payload: dict,
             timeout: int, check: Callable[[], None]) -> httpx.Response:
    """Retry one transient Modal cold-start response, checking cancellation first."""
    for attempt in range(2):
        check()
        response = post(ENDPOINT, headers=headers, timeout=timeout, json=payload)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            if attempt or error.response.status_code not in COLD_START_CODES:
                raise
            continue
        check()
        return response
    raise AssertionError("unreachable provider response")


def _content(response: httpx.Response) -> str:
    """Validate a single text choice without returning malformed provider internals."""
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise ValueError("invalid visual provider reply") from error
    if not isinstance(content, str) or len(content) > 2048:
        raise ValueError("invalid visual provider reply")
    return content


def capture_window(screen: PreviewScreen, reader: PreviewReader,
                   grab: Callable[..., object] | None = None) -> bytes:
    """Capture one verified foreground window entirely in memory."""
    if screen.tree.redacted_subtrees or not screen.tree.nodes[0].bounds_physical:
        raise PermissionError("the window contains a redacted or unbounded branch")

    from .window import foreground_window

    if foreground_window() != screen.tree.target.hwnd:
        raise PermissionError("the target window is not foreground")
    bounds = screen.tree.nodes[0].bounds_physical
    monitor = screen.geometry.monitor_physical
    left, top, right, bottom = bounds
    if not (monitor.left <= left < right <= monitor.right and monitor.top <= top < bottom <= monitor.bottom
            and right - left <= 4096 and bottom - top <= 4096):
        raise PermissionError("the verified window exceeds the capture boundary")

    reader.confirm_window(screen)
    if grab is None:
        from PIL import ImageGrab
        grab = ImageGrab.grab
    picture = grab(bbox=bounds, all_screens=False)
    reader.confirm_window(screen)
    output = BytesIO()
    picture.save(output, format="PNG")
    return output.getvalue()


def selected_button(raw: str, screen: PreviewScreen) -> int | None:
    """Accept only a unique enabled UIA button under the model's normalized point."""
    if screen.tree.nodes[0].bounds_physical is None:
        return None
    match = CLICK.fullmatch(raw.strip())
    if match is None:
        return None
    x, y = map(int, match.groups())
    if not (0 <= x <= 1000 and 0 <= y <= 1000):
        return None
    left, top, right, bottom = screen.tree.nodes[0].bounds_physical
    point_x = left + round((right - left) * x / 1000)
    point_y = top + round((bottom - top) * y / 1000)
    matches = [index + 1 for index, node in enumerate(screen.tree.nodes)
               if node.control_type == 50000 and node.name and node.enabled and not node.offscreen
               and node.bounds_physical is not None
               and node.bounds_physical[0] <= point_x < node.bounds_physical[2]
               and node.bounds_physical[1] <= point_y < node.bounds_physical[3]
               and screen.snapshot.get(index + 1) is not None]
    return matches[0] if len(matches) == 1 else None


def decision(raw: str, screen: PreviewScreen) -> VisualDecision | VisualAnswer | None:
    """Accept one bounded click; keep UIA as an optional faster route."""
    if (answer := FINISHED.fullmatch(raw.strip())) is not None:
        return VisualAnswer(answer.group(1))
    match = CLICK.fullmatch(raw.strip())
    bounds = screen.tree.nodes[0].bounds_physical
    if match is None or bounds is None:
        return None
    x, y = map(int, match.groups())
    if not (0 <= x < 1000 and 0 <= y < 1000):
        return None
    left, top, right, bottom = bounds
    point = (left + (right - left) * x // 1000, top + (bottom - top) * y // 1000)
    return VisualDecision(point, selected_button(raw, screen))


def ask(screen: PreviewScreen, reader: PreviewReader, instruction: str, check: Callable[[], None],
        post: Callable[..., httpx.Response] = httpx.post,
        capture: Callable[[PreviewScreen, PreviewReader], bytes] = capture_window,
        *, question: bool = False) -> VisualDecision | VisualAnswer | None:
    """Request a bounded visual action under explicit cloud consent."""
    headers = _headers()

    check()
    image = capture(screen, reader)
    check()
    prompt = ("Answer the user's visual question. Output only Action: finished(content='brief answer'). Question: "
              if question else "For an action, locate the target and output only Action: click(start_box='(x,y)'). "
              "For a visual question, output only Action: finished(content='brief answer'). Request: ") + instruction
    content = [{"type": "text", "text": prompt},
               {"type": "image_url", "image_url": {
                   "url": "data:image/png;base64," + base64.b64encode(image).decode("ascii")}}]
    response = _request(post, headers, {"model": MODEL, "max_tokens": 256, "temperature": 0,
                                        "messages": [{"role": "user", "content": content}]}, 45, check)
    content = _content(response)
    reader.confirm_window(screen)
    answer = decision(content, screen)
    if question and answer is None:
        plain = content.strip()
        if 0 < len(plain) <= 180 and "\n" not in plain and not plain.startswith(("Action:", "Thought:")):
            return VisualAnswer(plain)
    return answer if not question or isinstance(answer, VisualAnswer) else None


def answer_text(instruction: str, check: Callable[[], None],
                post: Callable[..., httpx.Response] = httpx.post) -> str | None:
    """Ask the explicitly enabled visual provider a text-only conversational question."""
    headers = _headers()
    check()
    response = _request(post, headers, {"model": MODEL, "max_tokens": 128, "temperature": 0,
                                        "messages": [{"role": "user", "content": (
                                            "Reply to this user in one short sentence, in their language. "
                                            "No desktop actions or action syntax. User: " + instruction)}]}, 45, check)
    content = _content(response)
    answer = content.strip()
    if not answer or len(answer) > 180 or "\n" in answer or answer.startswith(("Action:", "Thought:")):
        return None
    return answer
