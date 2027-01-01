import { invoke } from "@tauri-apps/api/core";
import type { CoreStatus, Preferences } from "./protocol";

export const core = {
  connect: (): Promise<CoreStatus> => invoke("connect_core"),
  status: (): Promise<CoreStatus> => invoke("core_status"),
  checkPermissions: (): Promise<void> => invoke("check_permissions"),
  settingsSet: (changes: Partial<Preferences>, consent: boolean): Promise<void> =>
    invoke("settings_set", { changes, consent }),
  keySet: (vendor: string, value: string): Promise<void> =>
    invoke("key_set", { vendor, value }),
  modelsList: (vendor: string, consent: boolean): Promise<void> =>
    invoke("models_list", { vendor, consent }),
  startVoicePreview: (): Promise<void> => invoke("start_voice_preview"),
  setVoiceMode: (mode: "actions" | "dictation"): Promise<void> => invoke("set_voice_mode", { mode }),
  stopVoicePreview: (): Promise<void> => invoke("stop_voice_preview"),
  showAsk: (): Promise<void> => invoke("show_ask"),
  submitText: (text: string): Promise<void> => invoke("submit_text", { text }),
  previewOverlay: (): Promise<void> => invoke("preview_overlay"),
  clearOverlay: (): Promise<void> => invoke("clear_overlay"),
  disconnect: (): Promise<void> => invoke("disconnect_core"),
};
