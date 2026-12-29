// The native bridge serializes these views from airflow-wire's decoded v1 records.
// They are not an independent JSON Lines parser.
export type Phase = "disconnected" | "connecting" | "ready" | "failed";
export type PermissionState = "granted" | "denied" | "unknown";

export interface Preferences {
  language: string;
  activation: "hold" | "wake" | "always";
  hold_key: string;
  cloud: "auto" | "off";
  account: string;
  mode?: "act" | "guide";
  conversation?: "off" | "gemini" | "openai";
  look?: boolean;
  look_strict?: boolean;
  speak_replies?: boolean;
  background?: boolean;
  show_targets?: boolean;
  look_always?: boolean;
  judge?: boolean;
  judge_model?: string;
  idle_release?: boolean;
  metrics?: boolean;
  most_usd?: number;
  shipped_skills?: boolean;
}

export interface Vendor {
  name: string;
  key_env: string | null;
  local: boolean;
  usable: boolean;
}

export interface Accounts {
  claude: boolean;
  chatgpt: boolean;
  key: boolean;
  vendors?: Vendor[];
}

export interface Ready {
  core_version: string;
  settings: Preferences;
  languages: string[];
  accounts: Accounts;
}

export interface Permissions {
  accessibility: PermissionState;
  microphone: PermissionState;
  screen_recording: PermissionState;
  automation: PermissionState;
}

export interface CoreStatus {
  phase: Phase;
  voice_active: boolean;
  voice_state: "loading" | "listening" | "thinking" | "acting" | "idle" | "stopped" | null;
  ready: Ready | null;
  permissions: Permissions | null;
  error: string | null;
  pending: { kind: "settings" | "key" | "models" | "permissions"; vendor?: string } | null;
  models: { vendor: string; ids: string[] } | null;
}
