import type { Permissions } from "./protocol";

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
