import { invoke } from "@tauri-apps/api/core";
import "./font.css";
import "./overlay.css";
import "./voice.css";
import { voiceMessage, type VoiceFeedback } from "./voicecopy";

type Frame = [number, number, number, number];
type Mark = { shape: string; frame: Frame | null; label: string };
type VoiceIndicator = { feedback: VoiceFeedback; spanish: boolean | null; dictation: boolean };
type View = { voice: VoiceIndicator | null; marks: Mark[]; capture_excluded: boolean; error: string | null };

const canvas = document.querySelector<HTMLCanvasElement>("#marks")!;
const context = canvas.getContext("2d")!;
const voice = document.querySelector<HTMLDivElement>("#voice-state")!;
const voiceText = document.querySelector<HTMLSpanElement>("#voice-text")!;
const agentCursor = document.querySelector<SVGSVGElement>("#agent-cursor")!;

function renderVoice(indicator: VoiceIndicator | null) {
  voice.hidden = !indicator;
  if (!indicator) return;
  const { feedback, spanish } = indicator;
  voice.dataset.stage = feedback.stage;
  const isSpanish = spanish ?? navigator.language.startsWith("es");
  const message = indicator.dictation && feedback.stage === "processing"
    ? (isSpanish ? "Transcribiendo…" : "Transcribing…") : voiceMessage(feedback, isSpanish);
  voiceText.textContent = (indicator.dictation ? (isSpanish ? "Dictado · " : "Dictation · ")
    : (isSpanish ? "Acciones · " : "Actions · ")) + message;
}

// Design.swift, Geometry.swift and Marks/Annotation.swift.
const accent = "#E8742A";
const ink = "#1C1B1A";
const margin = 6;
const radius = 13;
const bleed = 3;

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(value, max));
}

function outline(shape: string, frame: Frame) {
  const [x, y, width, height] = frame;
  context.strokeStyle = accent;
  context.lineWidth = shape === "arrow" ? 2 : 1.5;
  context.lineCap = "round";
  context.lineJoin = "round";
  context.beginPath();
  switch (shape) {
    case "box": {
      const inset = margin - 0.75;
      const boxWidth = Math.min(innerWidth - 2 * bleed, width + 2 * inset);
      const boxHeight = Math.min(innerHeight - 2 * bleed, height + 2 * inset);
      const left = clamp(x - inset, bleed, innerWidth - boxWidth - bleed);
      const top = clamp(y - inset, bleed, innerHeight - boxHeight - bleed);
      context.roundRect(left, top, boxWidth, boxHeight, radius - 0.75);
      context.stroke();
      const spread = 5 / 2 + 1.5 / 2;
      context.beginPath();
      context.roundRect(left - spread, top - spread, boxWidth + 2 * spread,
        boxHeight + 2 * spread, radius - 0.75 + spread);
      context.lineWidth = 5;
      context.strokeStyle = "rgba(232,116,42,.14)";
      context.stroke();
      break;
    }
    case "circle": {
      const diameter = Math.min(Math.hypot(width, height) + 2 * margin, innerWidth - 2 * bleed, innerHeight - 2 * bleed);
      context.arc(clamp(x + width / 2, diameter / 2 + bleed, innerWidth - diameter / 2 - bleed),
        clamp(y + height / 2, diameter / 2 + bleed, innerHeight - diameter / 2 - bleed), diameter / 2, 0, Math.PI * 2);
      context.stroke();
      break;
    }
    case "underline":
      context.moveTo(x, Math.min(innerHeight - bleed, y + height + margin));
      context.lineTo(x + width, Math.min(innerHeight - bleed, y + height + margin));
      context.stroke();
      break;
    case "highlight":
      context.roundRect(x, y, width, height, 4);
      context.fillStyle = "rgba(232,116,42,.14)";
      context.fill();
      break;
    case "arrow": {
      const right = x + width / 2 < innerWidth / 2;
      const tip = right ? x + width : x;
      const direction = right ? 1 : -1;
      const middle = y + height / 2;
      context.moveTo(tip + 44 * direction, middle);
      context.lineTo(tip, middle);
      context.moveTo(tip + 10 * direction, middle - 6);
      context.lineTo(tip, middle);
      context.lineTo(tip + 10 * direction, middle + 6);
      context.stroke();
      break;
    }
  }
}

function label(text: string, frame: Frame | null, row: number, arrow: boolean) {
  if (!text) return;
  context.font = "600 13.5px Figtree, Segoe UI, sans-serif";
  const maxWidth = Math.min(600, innerWidth - bleed * 2);
  let title = text.replace(/[\r\n]/g, " ");
  if (context.measureText(title).width > maxWidth - 26) {
    while (title.length && context.measureText(title + "…").width > maxWidth - 26) title = title.slice(0, -1);
    title += "…";
  }
  const width = Math.min(maxWidth, Math.ceil(context.measureText(title).width) + 26);
  const height = 31;
  let x = (innerWidth - width) / 2;
  let y = innerHeight - 288 - row * 39;
  if (frame) {
    const [left, top, w, h] = frame;
    const gap = arrow ? 52 : 14;
    const right = innerWidth - left - w > left;
    x = right ? left + w + gap : left - width - gap;
    y = top + (h - height) / 2;
    if (x < bleed || x + width > innerWidth - bleed) {
      x = left + (w - width) / 2;
      y = top > innerHeight - top - h ? top - height - 8 : top + h + 8;
    }
  }
  x = clamp(x, bleed, innerWidth - width - bleed);
  y = clamp(y, bleed, innerHeight - height - bleed);
  context.beginPath();
  context.roundRect(x, y, width, height, 11);
  context.fillStyle = ink;
  context.fill();
  context.fillStyle = "#FFFFFF";
  context.textBaseline = "middle";
  context.textAlign = "center";
  context.fillText(title, x + width / 2, y + height / 2, width - 26);
}

function render(marks: Mark[]) {
  const scale = window.devicePixelRatio;
  const width = Math.round(innerWidth * scale);
  const height = Math.round(innerHeight * scale);
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  context.setTransform(scale, 0, 0, scale, 0, 0);
  context.clearRect(0, 0, innerWidth, innerHeight);
  let row = 0;
  for (const mark of marks) {
    const frame: Frame | null = mark.frame && [
      mark.frame[0] * innerWidth, mark.frame[1] * innerHeight,
      mark.frame[2] * innerWidth, mark.frame[3] * innerHeight,
    ];
    if (frame) outline(mark.shape, frame);
    label(mark.label, frame, frame ? 0 : row++, mark.shape === "arrow");
  }
  const ring = marks.slice().reverse().find((mark) => mark.shape === "box" && mark.frame);
  if (ring) agentCursor.removeAttribute("hidden");
  else agentCursor.setAttribute("hidden", "");
  if (ring?.frame) {
    const [x, y, width, height] = ring.frame;
    agentCursor.style.transform = `translate3d(${Math.round((x + width / 2) * innerWidth - 2)}px, ${Math.round((y + height / 2) * innerHeight - 2)}px, 0)`;
  }
}

async function poll() {
  try {
    const view = await invoke<View>("overlay_view");
    render(view.error ? [] : view.marks);
    renderVoice(view.error ? null : view.voice);
  } catch {
    render([]);
    renderVoice(null);
  } finally {
    setTimeout(poll, 100);
  }
}

void document.fonts.load("600 13.5px Figtree").then(poll, poll);
