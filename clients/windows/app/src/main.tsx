import { createRoot } from "react-dom/client";
import { useCoreSession } from "./session";
import { PermissionsPanel, PreferencePanel, ProvidersPanel } from "./panels";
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
          <div><h1>Airflow</h1><span className="subtitle">Windows diagnostics</span></div>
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
        <span>Voice, keyboard, mouse, credentials and cloud commands are not exposed in this preview.</span>
      </aside>
      <div className="panels">
        <PreferencePanel ready={status.ready} />
        <PermissionsPanel permissions={status.permissions} onCheck={session.checkPermissions} disabled={!connected || busy} />
        <ProvidersPanel accounts={status.ready?.accounts ?? null} />
      </div>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
