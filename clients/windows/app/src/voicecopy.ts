export type VoiceStage = "idle" | "loading" | "listening" | "processing" | "success" | "cancelled" | "error";

const reasons = {
  escape: ["Cancelled by double Escape", "Cancelado por doble Escape"],
  manual: ["Preview cancelled", "Vista previa cancelada"],
  cancelled: ["Preview cancelled", "Vista previa cancelada"],
  uia_rejected: ["Could not read this window's accessibility (code 1).", "No se pudo leer la accesibilidad de esta ventana (código 1)."],
  uia_failed: ["Accessibility is unavailable or the native read failed.", "La accesibilidad no está disponible o falló la lectura nativa."],
  focus_changed: ["The target window changed or cannot be verified.", "La ventana objetivo cambió o no se pudo verificar."],
  no_microphone: ["No default microphone.", "No hay micrófono predeterminado."],
  microphone_denied: ["Microphone access is denied.", "El acceso al micrófono está denegado."],
  microphone_unavailable: ["Could not open or read the microphone.", "No se pudo abrir o leer el micrófono."],
  models_missing: ["Local model weights are missing.", "Faltan los pesos de los modelos locales."],
  model_load: ["Could not load the local CPU models.", "No se pudieron cargar los modelos locales en CPU."],
  voice_provider: ["Check the cloud voice choice and credential.", "Revisá la elección de voz en línea y su clave."],
  transcription: ["Speech recognition failed.", "Falló el reconocimiento de voz."],
  selector: ["Local screen selection failed.", "Falló la selección local de pantalla."],
  stop_guard: ["The physical stop observer is unavailable.", "El observador de parada física no está disponible."],
  input_disabled: ["Dictation needs a desktop-input build and AIRFLOW_ENABLE_SENDINPUT=1.",
    "Dictado requiere desktop-input y AIRFLOW_ENABLE_SENDINPUT=1."],
  no_speech: ["No speech heard. Nothing happened.", "No escuché palabras. No hice nada."],
  no_target: ["No verified control found. Nothing happened.", "No encontré un control verificado. No hice nada."],
  language: ["Choose English, Spanish or automatic language.", "Elegí inglés, español o idioma automático."],
  busy: ["The previous preview is still stopping.", "La vista previa anterior todavía se está deteniendo."],
  overlay_unavailable: ["The overlay could not be verified on this display.", "No se pudo verificar la anotación en esta pantalla."],
  unknown: ["The local preview could not finish.", "No se pudo completar la vista previa local."],
} as const;

const stages: Record<VoiceStage, readonly [string, string]> = {
  idle: ["Ready to listen", "Listo para escuchar"],
  loading: ["Preparing local CPU models…", "Preparando los modelos locales en CPU…"],
  listening: ["Listening…", "Escuchando…"],
  processing: ["Transcribing and analyzing the screen…", "Transcribiendo y analizando pantalla…"],
  success: ["Suggested control. No action sent.", "Control sugerido. No se ejecutó ninguna acción."],
  cancelled: ["Cancelled", "Cancelado"],
  error: ["Preview failed", "Error de vista previa"],
};

export interface VoiceFeedback {
  stage: VoiceStage;
  reason: keyof typeof reasons | null;
}

export function voiceMessage(feedback: VoiceFeedback, spanish: boolean): string {
  const index = spanish ? 1 : 0;
  if (feedback.reason && Object.hasOwn(reasons, feedback.reason)) return reasons[feedback.reason][index];
  return stages[feedback.stage]?.[index] ?? reasons.unknown[index];
}
