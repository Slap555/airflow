import { useContext } from "react";
import { Locale, useCopy } from "./copy";
import { Icon, type IconName } from "./icons";
import { voiceMessage, type VoiceFeedback, type VoiceStage } from "./voicecopy";

const ICONS: Record<VoiceStage, IconName> = {
  idle: "microphone", loading: "box", listening: "waveform", processing: "sparkles",
  success: "check", cancelled: "stop", error: "failure",
};

export function VoiceStatus({ feedback, mode }: { feedback: VoiceFeedback; mode: "actions" | "dictation" }) {
  const spanish = useContext(Locale);
  return <div className={"voice-status " + feedback.stage} role="status" aria-live="polite">
    <span className="voice-symbol">
      {feedback.stage === "listening"
        ? <span className="voice-wave" aria-hidden="true"><i/><i/><i/><i/><i/></span>
        : <Icon name={ICONS[feedback.stage]} size={20}/>}
    </span>
    <strong>{mode === "dictation" && feedback.stage === "processing"
      ? (spanish ? "Transcribiendo…" : "Transcribing…") : voiceMessage(feedback, spanish)}</strong>
  </div>;
}

export function VoicePanel({ feedback, active, disabled, mode, onMode, onStart, onStop, onAsk }: {
  feedback: VoiceFeedback; active: boolean; disabled: boolean; mode: "actions" | "dictation";
  onMode: (mode: "actions" | "dictation") => void; onStart: () => void; onStop: () => void;
  onAsk: () => void;
}) {
  const t = useCopy();
  return <section className="panel voice-panel">
    <h2>{t("voicePreview")}</h2><p>{t("voiceHint")}</p>
    <div className="button-row" role="group" aria-label={t("voicePreview")}>
      <button className={mode === "actions" ? "" : "secondary"} disabled={active || disabled}
        aria-pressed={mode === "actions"} onClick={() => onMode("actions")}>{t("actionsMode")}</button>
      <button className={mode === "dictation" ? "" : "secondary"} disabled={active || disabled}
        aria-pressed={mode === "dictation"} onClick={() => onMode("dictation")}>{t("dictationMode")}</button>
    </div>
    <VoiceStatus feedback={feedback} mode={mode}/>
    <div className="button-row">
      <button disabled={disabled} onClick={onStart}>{t("startVoice")}</button>
      <button className="secondary" disabled={!active} onClick={onStop}>{t("stopVoice")}</button>
      <button className="secondary" disabled={!active || mode !== "actions"} onClick={onAsk}>
        {useContext(Locale) ? "Escribir…" : "Type…"}
      </button>
    </div>
  </section>;
}
