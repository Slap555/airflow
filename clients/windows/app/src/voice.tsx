import { useContext } from "react";
import { Locale, useCopy } from "./copy";
import { Icon, type IconName } from "./icons";
import { voiceCountdown, voiceMessage, type VoiceFeedback, type VoiceStage } from "./voicecopy";

const ICONS: Record<VoiceStage, IconName> = {
  idle: "microphone", loading: "box", listening: "waveform", processing: "sparkles",
  success: "check", cancelled: "stop", error: "failure",
};

export function VoiceStatus({ feedback }: { feedback: VoiceFeedback }) {
  const spanish = useContext(Locale);
  return <div className={"voice-status " + feedback.stage} role="status" aria-live="polite">
    <span className="voice-symbol">
      {feedback.stage === "listening"
        ? <span className="voice-wave" aria-hidden="true"><i/><i/><i/><i/><i/></span>
        : <Icon name={ICONS[feedback.stage]} size={20}/>}
    </span>
    <strong>{voiceMessage(feedback, spanish)}</strong>
    {feedback.stage === "listening" && <span className="voice-count" aria-hidden="true">{voiceCountdown(feedback)}</span>}
  </div>;
}

export function VoicePanel({ feedback, active, disabled, onStart, onStop }: {
  feedback: VoiceFeedback; active: boolean; disabled: boolean; onStart: () => void; onStop: () => void;
}) {
  const t = useCopy();
  return <section className="panel voice-panel">
    <h2>{t("voicePreview")}</h2><p>{t("voiceHint")}</p>
    <VoiceStatus feedback={feedback}/>
    <div className="button-row">
      <button disabled={disabled} onClick={onStart}>{t("startVoice")}</button>
      <button className="secondary" disabled={!active} onClick={onStop}>{t("stopVoice")}</button>
    </div>
  </section>;
}
