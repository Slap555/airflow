import { useState, type FormEvent } from "react";
import type { CoreStatus, Vendor } from "./protocol";

function ProviderForm({ vendor, status, disabled, onKey, onList, onSelect }: {
  vendor: Vendor; status: CoreStatus; disabled: boolean;
  onKey: (vendor: string, value: string) => void;
  onList: (vendor: string, consent: boolean) => void;
  onSelect: (account: string, consent: boolean) => void;
}) {
  const [consent, setConsent] = useState(false);
  const [model, setModel] = useState("");
  const available = status.models?.vendor === vendor.name ? status.models.ids : [];
  const offline = status.ready?.settings.cloud !== "auto";
  const canList = consent && (!offline || vendor.local);

  function saveKey(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = event.currentTarget.elements.namedItem("apiKey") as HTMLInputElement;
    const value = input.value;
    input.value = "";
    if (value) onKey(vendor.name, value);
  }

  return <div className="provider-form">
    <p><strong>{vendor.name}</strong> · {vendor.local ? "Local" : "Cloud / account"} · {vendor.usable ? "Available" : "Unavailable"}</p>
    {vendor.key_env && <form onSubmit={saveKey} autoComplete="off">
      <fieldset disabled={disabled}>
        <label className="field">New API key (never displayed after saving)
          <input name="apiKey" type="password" autoComplete="new-password" spellCheck={false} required />
        </label>
        <button type="submit">Store key</button>
      </fieldset>
      <p className="note">Stored in Windows Credential Manager. Saving a key does not enable cloud mode.</p>
    </form>}
    <fieldset disabled={disabled}>
      <label className="check consent"><input type="checkbox" checked={consent}
        onChange={event => setConsent(event.target.checked)} />
        Allow contacting this provider for model discovery and selecting it.
      </label>
      <button type="button" className="secondary" disabled={!canList} onClick={() => {
        setConsent(false); setModel(""); onList(vendor.name, true);
      }}>List models</button>
      {offline && !vendor.local && <p className="note">Cloud model discovery is blocked in offline mode.</p>}
      {status.models?.vendor === vendor.name && <label className="field">Available models
        <select value={available.includes(model) ? model : ""} onChange={event => setModel(event.target.value)}>
          <option value="">{available.length ? "Provider default" : "No models reported"}</option>
          {available.map(id => <option key={id} value={id}>{id}</option>)}
        </select>
      </label>}
      <button type="button" disabled={!consent && !offline} onClick={() => {
        const chosen = available.includes(model) ? vendor.name + ":" + model : vendor.name;
        onSelect(chosen, consent); setConsent(false);
      }}>Use account{offline ? " (keep offline)" : ""}</button>
    </fieldset>
  </div>;
}

export function ProvidersPanel({ status, disabled, onKey, onList, onSelect }: {
  status: CoreStatus; disabled: boolean;
  onKey: (vendor: string, value: string) => void;
  onList: (vendor: string, consent: boolean) => void;
  onSelect: (account: string, consent: boolean) => void;
}) {
  const vendors = status.ready?.accounts.vendors ?? [];
  const [selected, setSelected] = useState("");
  const current = vendors.find(vendor => vendor.name === selected) ?? vendors[0];
  return <section className="panel">
    <div className="panel-heading"><h2>Providers</h2><span>Reported by core</span></div>
    {current ? <>
      <label className="field">Provider
        <select disabled={disabled} value={current.name} onChange={event => setSelected(event.target.value)}>
          {vendors.map(vendor => <option key={vendor.name} value={vendor.name}>{vendor.name}</option>)}
        </select>
      </label>
      <ProviderForm key={current.name} vendor={current} status={status} disabled={disabled}
        onKey={onKey} onList={onList} onSelect={onSelect} />
    </> : <p className="empty">Connect to a core that reports the provider registry.</p>}
  </section>;
}
