import { useState, type FormEvent } from "react";
import type { CoreStatus, Vendor } from "./protocol";
import { providerLogo, providerName } from "./assets";
import { Icon } from "./icons";
import { useCopy } from "./copy";

function Logo({ vendor }: { vendor: Vendor }) {
  const logo = providerLogo(vendor.name);
  return logo ? <img src={logo} alt="" className="provider-logo" />
    : <Icon name="plug" size={18} />;
}

function ProviderForm({ vendor, status, disabled, onKey, onList, onSelect }: {
  vendor: Vendor; status: CoreStatus; disabled: boolean;
  onKey: (vendor: string, value: string) => void;
  onList: (vendor: string, consent: boolean) => void;
  onSelect: (account: string, consent: boolean) => void;
}) {
  const t = useCopy();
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

  return <section className="panel provider-form">
    <div className="provider-heading"><Logo vendor={vendor} /><h2>{providerName(vendor.name)}</h2>
      <span className={vendor.usable ? "pill is-available" : "pill muted"}>{t(vendor.usable ? "available" : "unavailable")}</span>
    </div>
    {vendor.key_env && <form onSubmit={saveKey} autoComplete="off">
      <fieldset disabled={disabled}>
        <label className="field">{t("key")}
          <input name="apiKey" type="password" autoComplete="new-password" spellCheck={false} required />
        </label>
        <p className="note">{t("storedHint")}</p>
        <button type="submit" className="secondary">{t("storeKey")}</button>
      </fieldset>
    </form>}
    <fieldset disabled={disabled}>
      <label className="check consent"><input type="checkbox" checked={consent}
        onChange={event => setConsent(event.target.checked)} />{t("providerConsent")}</label>
      <button type="button" className="secondary" disabled={!canList} onClick={() => {
        setConsent(false); setModel(""); onList(vendor.name, true);
      }}>{t("listModels")}</button>
      {offline && !vendor.local && <p className="note">{t("cloudBlocked")}</p>}
      {status.models?.vendor === vendor.name && <label className="field">{t("model")}
        <select value={available.includes(model) ? model : ""} onChange={event => setModel(event.target.value)}>
          <option value="">{t(available.length ? "providerDefault" : "noModels")}</option>
          {available.map(id => <option key={id} value={id}>{id}</option>)}
        </select>
      </label>}
      <button type="button" disabled={!consent && !offline} onClick={() => {
        const chosen = available.includes(model) ? vendor.name + ":" + model : vendor.name;
        onSelect(chosen, consent); setConsent(false);
      }}>{t(offline ? "useAccountOffline" : "useAccount")}</button>
    </fieldset>
  </section>;
}

export function ProvidersPanel({ status, disabled, onKey, onList, onSelect }: {
  status: CoreStatus; disabled: boolean;
  onKey: (vendor: string, value: string) => void;
  onList: (vendor: string, consent: boolean) => void;
  onSelect: (account: string, consent: boolean) => void;
}) {
  const t = useCopy();
  const vendors = status.ready?.accounts.vendors ?? [];
  const [selected, setSelected] = useState("");
  const current = vendors.find(vendor => vendor.name === selected) ?? vendors[0];
  if (!current) return <section className="panel"><p className="empty">{t("noProviders")}</p></section>;
  return <>
    <div className="provider-grid">
      {vendors.map(vendor => <button type="button" className="provider-tile" key={vendor.name}
        aria-pressed={vendor.name === current.name} disabled={disabled} onClick={() => setSelected(vendor.name)}>
        <Logo vendor={vendor} /><span>{providerName(vendor.name)}</span>
        <span className={vendor.usable ? "pill is-available" : "pill muted"}>
          {t(vendor.usable ? vendor.key_env ? "keyStored" : "available" : "unavailable")}
        </span>
      </button>)}
    </div>
    <ProviderForm key={current.name} vendor={current} status={status} disabled={disabled}
      onKey={onKey} onList={onList} onSelect={onSelect} />
  </>;
}
