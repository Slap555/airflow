import type { Accounts, Permissions, Ready } from "./protocol";

export function PreferencePanel({ ready }: { ready: Ready | null }) {
  const preferences = ready?.settings;
  return (
    <section className="panel">
      <div className="panel-heading"><h2>Preferences</h2><span>Read-only</span></div>
      {ready && preferences ? (
        <dl className="details">
          <div><dt>Language</dt><dd>{preferences.language}</dd></div>
          <div><dt>Supported languages</dt><dd>{ready.languages.join(", ") || "None reported"}</dd></div>
          <div><dt>Activation</dt><dd>{preferences.activation}</dd></div>
          <div><dt>Hold key</dt><dd>{preferences.hold_key}</dd></div>
          <div><dt>Agent mode</dt><dd>{preferences.mode ?? "Not reported"}</dd></div>
          <div><dt>Cloud preference</dt><dd>{preferences.cloud}</dd></div>
          <div><dt>Selected account</dt><dd>{preferences.account}</dd></div>
          <div><dt>Conversation</dt><dd>{preferences.conversation ?? "Not reported"}</dd></div>
        </dl>
      ) : <p className="empty">Connect to read the core's saved preferences.</p>}
    </section>
  );
}

export function ProvidersPanel({ accounts }: { accounts: Accounts | null }) {
  return (
    <section className="panel">
      <div className="panel-heading"><h2>Providers</h2><span>Reported by core</span></div>
      {accounts ? (
        accounts.vendors?.length ? (
          <ul className="vendors">
            {accounts.vendors.map((vendor, index) => (
              <li key={vendor.name + index}>
                <div><strong>{vendor.name}</strong><small>{vendor.local ? "Local" : "Cloud / account"}</small></div>
                <span className={vendor.usable ? "is-available" : "muted"}>
                  {vendor.usable ? "Available" : "Unavailable"}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <dl className="details">
            <div><dt>Claude</dt><dd>{accounts.claude ? "Available" : "Unavailable"}</dd></div>
            <div><dt>ChatGPT</dt><dd>{accounts.chatgpt ? "Available" : "Unavailable"}</dd></div>
            <div><dt>API key account</dt><dd>{accounts.key ? "Available" : "Unavailable"}</dd></div>
          </dl>
        )
      ) : <p className="empty">Provider availability appears after the protocol handshake.</p>}
    </section>
  );
}

export function PermissionsPanel({ permissions, onCheck, disabled }: {
  permissions: Permissions | null;
  onCheck: () => void;
  disabled: boolean;
}) {
  const items = [
    ["Accessibility", permissions?.accessibility],
    ["Microphone", permissions?.microphone],
    ["Screen recording", permissions?.screen_recording],
    ["Automation", permissions?.automation],
  ] as const;
  return (
    <section className="panel">
      <div className="panel-heading"><h2>Capabilities</h2>
        <button className="secondary" disabled={disabled} onClick={onCheck}>Check permissions</button>
      </div>
      <dl className="details">
        {items.map(([label, state]) => (
          <div key={label}><dt>{label}</dt><dd className={state === "granted" ? "is-available" : "muted"}>
            {state ?? "Not checked"}
          </dd></div>
        ))}
      </dl>
      <p className="note">A permission report is not authorization for desktop control.</p>
    </section>
  );
}
