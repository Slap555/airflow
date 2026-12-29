import type { FormEvent } from "react";
import type { Preferences, Ready } from "./protocol";

type BooleanKey = {
  [K in keyof Preferences]-?: NonNullable<Preferences[K]> extends boolean ? K : never
}[keyof Preferences];

const TOGGLES: { key: BooleanKey; label: string }[] = [
  { key: "background", label: "Background work" },
  { key: "show_targets", label: "Show targets" },
  { key: "look", label: "Allow window pictures" },
  { key: "look_always", label: "Include pictures with every planner turn" },
  { key: "look_strict", label: "Block sensitive pictures" },
  { key: "speak_replies", label: "Speak replies" },
  { key: "judge", label: "Completion judge" },
  { key: "idle_release", label: "Release idle models" },
  { key: "metrics", label: "Record local usage" },
  { key: "shipped_skills", label: "Shipped skills" },
];

// Existing protocol names from data/activation.yaml. Hotkeys are not active in this client.
const HOLD_KEYS = ["right_option", "right_command", "right_control", "fn", "f5", "f6", "f13"];

function SelectField({ name, label, current, options }: {
  name: string; label: string; current?: string; options: string[];
}) {
  if (current === undefined) return null;
  return <label className="field">{label}
    <select name={name} defaultValue={current}>
      {[...new Set([current, ...options])].map(value => <option key={value}>{value}</option>)}
    </select>
  </label>;
}

function PreferenceForm({ ready, disabled, onSave }: {
  ready: Ready; disabled: boolean;
  onSave: (changes: Partial<Preferences>, consent: boolean) => void;
}) {
  const settings = ready.settings;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const changes: Record<string, string | number | boolean> = {};
    for (const [key, previous] of Object.entries(settings)) {
      if (key === "conversation_failed" || !event.currentTarget.elements.namedItem(key)) continue;
      const next = typeof previous === "boolean" ? form.has(key)
        : typeof previous === "number" ? Number(form.get(key)) : String(form.get(key));
      if (next !== previous) changes[key] = next;
    }
    const consent = form.has("consent");
    const checkbox = event.currentTarget.elements.namedItem("consent") as HTMLInputElement;
    checkbox.checked = false;
    if (Object.keys(changes).length) onSave(changes as Partial<Preferences>, consent);
  }
  return (
    <form onSubmit={submit} autoComplete="off">
      <fieldset disabled={disabled}>
        <SelectField name="language" label="Language" current={settings.language} options={["auto", ...ready.languages]} />
        <SelectField name="activation" label="Activation (saved only)" current={settings.activation} options={["hold", "wake", "always"]} />
        <SelectField name="hold_key" label="Hold key (saved only)" current={settings.hold_key} options={HOLD_KEYS} />
        <SelectField name="mode" label="Agent mode (saved only)" current={settings.mode} options={["act", "guide"]} />
        <SelectField name="cloud" label="Cloud policy" current={settings.cloud} options={["off", "auto"]} />
        <label className="field">Account or vendor:model
          <input name="account" list="accounts" defaultValue={settings.account} required />
          <datalist id="accounts">
            {["auto", "none", ...(ready.accounts.vendors ?? []).map(vendor => vendor.name)]
              .map(name => <option value={name} key={name} />)}
          </datalist>
        </label>
        <SelectField name="conversation" label="Conversation (saved only)" current={settings.conversation} options={["off", "gemini", "openai"]} />
        {TOGGLES.filter(({ key }) => settings[key] !== undefined).map(({ key, label }) =>
          <label className="check" key={key}>
            <input type="checkbox" name={key} defaultChecked={settings[key]} />{label}
          </label>)}
        {settings.judge_model !== undefined && <label className="field">Judge model
          <input name="judge_model" defaultValue={settings.judge_model} />
        </label>}
        {settings.most_usd !== undefined && <label className="field">Maximum USD per request (0 = unlimited)
          <input type="number" min="0" step="any" name="most_usd" defaultValue={settings.most_usd} required />
        </label>}
        <label className="check consent">
          <input type="checkbox" name="consent" />
          I authorize the selected cloud or privacy-sensitive changes. Enabled cloud features may send
          voice, text or window pictures to the selected provider when the engine is available.
        </label>
        <button type="submit">Save changes</button>
      </fieldset>
    </form>
  );
}

export function PreferencePanel({ ready, disabled, onSave }: {
  ready: Ready | null; disabled: boolean;
  onSave: (changes: Partial<Preferences>, consent: boolean) => void;
}) {
  return <section className="panel">
    <div className="panel-heading"><h2>Preferences</h2><span>Saved by core</span></div>
    {ready ? <PreferenceForm key={JSON.stringify(ready.settings)} ready={ready} disabled={disabled} onSave={onSave} />
      : <p className="empty">Connect to edit the core's preferences.</p>}
    <p className="note">Only a verified settings response updates the saved values. Offline mode turns conversation off.</p>
  </section>;
}
