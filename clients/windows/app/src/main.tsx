import { createRoot } from "react-dom/client";
import { useCoreSession } from "./session";
import { PermissionsPanel } from "./panels";
import { PreferencePanel } from "./preferences";
import { ProvidersPanel } from "./providers";
import { core } from "./bridge";
import type { Phase } from "./protocol";
import "./style.css";

const PHASE_LABEL: Record<Phase, string> = {
  disconnected: "Disconnected",
  connecting: "Connecting",
  ready: "Connected",
  failed: "Connection failed",
};

function App() {
  const session = useCoreSession();
  const { status, busy, error } = session;
  const connected = status.phase === "ready";
  return (
    <main>
      <header>
        <div className="brand">
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>
          <div><h1>Airflow</h1><span className="subtitle">Windows client</span></div>
        </div>
        <span className={"status " + status.phase} role="status"><i />{PHASE_LABEL[status.phase]}</span>
      </header>
      <section className="connection panel">
        <div>
          <h2>Local core</h2>
          <p>{connected
            ? "Protocol v1 handshake verified. Core " + status.ready?.core_version
            : "Connect to the staged Airflow runtime."}</p>
          {status.phase === "connecting" && <p className="note">Waiting for the ready record…</p>}
          {status.pending && <p className="note" role="status">Waiting for core response…</p>}
          {(error || status.error) && <p className="alert" role="alert">{error || status.error}</p>}
        </div>
        {status.phase === "disconnected" ? (
          <button disabled={busy} onClick={session.connect}>{busy ? "Connecting…" : "Connect core"}</button>
        ) : (
          <button className="secondary" disabled={busy} onClick={session.disconnect}>Disconnect</button>
        )}
      </section>
      <aside className="safety" role="note">
        <strong>Desktop control disabled</strong>
        <span>Voice, keyboard and mouse remain disabled. Cloud preferences and model discovery require explicit consent.</span>
      </aside>
      <section className="panel overlay-preview">
        <h2>Overlay preview</h2><p>Show a local ring and note for eight seconds without desktop input.</p>
        <button disabled={busy} onClick={() => void session.perform(core.previewOverlay)}>Preview overlay</button>{" "}
        <button className="secondary" disabled={busy} onClick={() => void session.perform(core.clearOverlay)}>Clear</button>
      </section>
      <div className="panels">
        <PreferencePanel ready={status.ready} disabled={busy} onSave={(changes, consent) => void session.perform(() => core.settingsSet(changes, consent))} />
        <PermissionsPanel permissions={status.permissions} onCheck={session.checkPermissions} disabled={!connected || busy} />
        <ProvidersPanel status={status} disabled={busy}
          onKey={(vendor, value) => void session.perform(() => core.keySet(vendor, value))}
          onList={(vendor, consent) => void session.perform(() => core.modelsList(vendor, consent))}
          onSelect={(account, consent) => void session.perform(() => core.settingsSet({ account }, consent))} />
      </div>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
