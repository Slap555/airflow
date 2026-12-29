import type { FormEvent } from "react";
import type { Preferences, Ready } from "./protocol";
import { useCopy, type Copy } from "./copy";

type BooleanKey = {
  [K in keyof Preferences]-?: NonNullable<Preferences[K]> extends boolean ? K : never
}[keyof Preferences];

export const PAGE_FIELDS = {
  general: ["language", "activation", "hold_key"],
  behavior: ["mode", "background", "show_targets", "speak_replies", "most_usd", "shipped_skills"],
  screen: ["look", "look_always", "judge", "judge_model"],
  privacy: ["look_strict"],
  account: ["cloud", "account"],
  live: ["conversation"],
  usage: ["metrics", "idle_release"],
} as const satisfies Record<string, readonly (keyof Preferences)[]>;
export type PreferencePage = keyof typeof PAGE_FIELDS;

const TOGGLES: BooleanKey[] = [
  "background", "show_targets", "look", "look_always", "look_strict", "speak_replies",
  "judge", "idle_release", "metrics", "shipped_skills",
];

// Existing protocol names from data/activation.yaml. Hotkeys are not active.
const HOLD_KEYS = ["right_option", "right_command", "right_control", "fn", "f5", "f6", "f13"];
const LABELS: Record<string, Copy> = {
  auto: "auto", off: "off", hold: "hold", wake: "wake", always: "always",
  act: "act", guide: "guide",
};

function SelectField({ name, current, options, show }: {
  name: keyof Preferences; current?: string; options: string[]; show: boolean;
}) {
  const t = useCopy();
  if (!show || current === undefined) return null;
  return <label className="field">{t(name)}
    <select name={name} defaultValue={current}>
      {[...new Set([current, ...options])].map(value =>
        <option key={value} value={value}>
          {name === "cloud" && value === "off" ? t("offline") : LABELS[value] ? t(LABELS[value]) : value}
        </option>)}
    </select>
  </label>;
}

function PreferenceForm({ ready, page, disabled, onSave }: {
  ready: Ready; page: PreferencePage; disabled: boolean;
  onSave: (changes: Partial<Preferences>, consent: boolean) => void;
}) {
  const t = useCopy();
  const settings = ready.settings;
  const show = (name: keyof Preferences) => (PAGE_FIELDS[page] as readonly string[]).includes(name);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const changes: Record<string, string | number | boolean> = {};
    for (const key of PAGE_FIELDS[page]) {
      const previous = settings[key];
      if (previous === undefined || !event.currentTarget.elements.namedItem(key)) continue;
      const next = typeof previous === "boolean" ? form.has(key)
        : typeof previous === "number" ? Number(form.get(key)) : String(form.get(key));
      if (next !== previous) changes[key] = next;
    }
    const checkbox = event.currentTarget.elements.namedItem("consent") as HTMLInputElement | null;
    const consent = checkbox?.checked ?? false;
    if (checkbox) checkbox.checked = false;
    if (Object.keys(changes).length) onSave(changes as Partial<Preferences>, consent);
  }
  const privacySensitive = ["account", "screen", "privacy", "live"].includes(page);
  return (
    <form onSubmit={submit} autoComplete="off">
      <fieldset disabled={disabled}>
        <div className="panel settings-card">
          <SelectField name="language" current={settings.language} options={["auto", ...ready.languages]} show={show("language")} />
          <SelectField name="activation" current={settings.activation} options={["hold", "wake", "always"]} show={show("activation")} />
          <SelectField name="hold_key" current={settings.hold_key} options={HOLD_KEYS} show={show("hold_key")} />
          <SelectField name="mode" current={settings.mode} options={["act", "guide"]} show={show("mode")} />
          <SelectField name="cloud" current={settings.cloud} options={["off", "auto"]} show={show("cloud")} />
          {show("account") && <label className="field">{t("account")}
            <input name="account" list="accounts" defaultValue={settings.account} required />
            <datalist id="accounts">
              {["auto", "none", ...(ready.accounts.vendors ?? []).map(vendor => vendor.name)]
                .map(name => <option value={name} key={name} />)}
            </datalist>
          </label>}
          <SelectField name="conversation" current={settings.conversation} options={["off", "gemini", "openai"]} show={show("conversation")} />
          {TOGGLES.filter(key => show(key) && settings[key] !== undefined).map(key =>
            <label className="field toggle" key={key}>
              <span>{t(key)}</span><input type="checkbox" name={key} defaultChecked={settings[key]} />
            </label>)}
          {show("judge_model") && settings.judge_model !== undefined && <label className="field">{t("judge_model")}
            <input name="judge_model" defaultValue={settings.judge_model} />
          </label>}
          {show("most_usd") && settings.most_usd !== undefined && <label className="field">{t("most_usd")}
            <input type="number" min="0" step="any" name="most_usd" defaultValue={settings.most_usd} required />
          </label>}
        </div>
        {privacySensitive && <label className="check consent">
          <input type="checkbox" name="consent" />{t("consent")}
        </label>}
        <div className="form-footer"><span>{t("savedOnly")}</span><button type="submit">{t("save")}</button></div>
      </fieldset>
    </form>
  );
}

export function PreferencePanel({ ready, page, disabled, onSave }: {
  ready: Ready | null; page: PreferencePage; disabled: boolean;
  onSave: (changes: Partial<Preferences>, consent: boolean) => void;
}) {
  const t = useCopy();
  return ready
    ? <PreferenceForm key={page + JSON.stringify(ready.settings)} page={page} ready={ready} disabled={disabled} onSave={onSave} />
    : <section className="panel"><p className="empty">{t("noSettings")}</p></section>;
}
