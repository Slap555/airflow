import { createRoot } from "react-dom/client";
import { useState } from "react";
import { useCoreSession } from "./session";
import { PermissionsPanel } from "./panels";
import { PreferencePanel } from "./preferences";
import { ProvidersPanel } from "./providers";
import { Sidebar, type Page } from "./sidebar";
import { Locale, useCopy, type Copy } from "./copy";
import { Icon } from "./icons";
import { core } from "./bridge";
import { VoicePanel } from "./voice";
import "./font.css";
import "./style.css";
import "./voice.css";

type Session = ReturnType<typeof useCoreSession>;
const HINTS: Record<Page, Copy> = {
  general: "generalHint", behavior: "behaviorHint", screen: "screenHint", privacy: "privacyHint",
  account: "accountHint", providers: "providersHint", live: "liveHint", usage: "usageHint",
};

function CorePanel({ session }: { session: Session }) {
  const t = useCopy();
  const { status, busy, error } = session;
  return <section className="panel connection">
    <div>
      <div className="panel-heading"><h2>{t("localCore")}</h2>
        <span className={"status " + status.phase} role="status"><i />{t(status.phase)}</span>
      </div>
      <p>{status.ready ? "Airflow · " + status.ready.core_version : t("connectHint")}</p>
      {status.pending && <p className="note" role="status">{t("waiting")}</p>}
      {(error || status.error) && <p className="alert" role="alert"><Icon name="failure" />{error || status.error}</p>}
    </div>
    {status.phase === "disconnected" ? (
      <button disabled={busy} onClick={session.connect}>{t("connect")}</button>
    ) : (
      <button className="secondary" disabled={busy && status.phase !== "ready"} onClick={session.disconnect}>{t("disconnect")}</button>
    )}
  </section>;
}

function Settings({ session }: { session: Session }) {
  const t = useCopy();
  const [page, setPage] = useState<Page>("general");
  const [voiceMode, setVoiceMode] = useState<"actions" | "dictation">("actions");
  const { status, busy } = session;
  return <div className="settings-window">
    <Sidebar page={page} onPage={setPage} />
    <main>
      <header className="page-heading"><h1>{t(page)}</h1><p>{t(HINTS[page])}</p></header>
      <CorePanel session={session} />
      <aside className="safety" role="note"><Icon name="shield" size={18} />
        <div><strong>{t("desktopDisabled")}</strong><p>{t("disabledHint")}</p></div>
      </aside>
      {page === "providers"
        ? <ProvidersPanel status={status} disabled={busy}
            onKey={(vendor, value) => void session.perform(() => core.keySet(vendor, value))}
            onList={(vendor, consent) => void session.perform(() => core.modelsList(vendor, consent))}
            onSelect={(account, consent) => void session.perform(() => core.settingsSet({ account }, consent))} />
        : <PreferencePanel page={page} ready={status.ready} disabled={busy}
            onSave={(changes, consent) => void session.perform(() => core.settingsSet(changes, consent))} />}
      {(page === "general" || page === "privacy") && <PermissionsPanel permissions={status.permissions}
        onCheck={session.checkPermissions} disabled={status.phase !== "ready" || busy} />}
      {page === "screen" && <VoicePanel feedback={status.voice} active={status.voice_active}
        mode={voiceMode} onMode={(mode) => void session.perform(async () => {
          await core.setVoiceMode(mode);
          setVoiceMode(mode);
        })}
        disabled={busy || status.phase !== "ready"}
        onStart={() => void session.perform(core.startVoicePreview)}
        onStop={() => void session.perform(core.stopVoicePreview)}
        onAsk={() => void session.perform(core.showAsk)} />}
      {page === "screen" && <section className="panel overlay-preview">
        <h2>{t("overlay")}</h2><p>{t("overlayHint")}</p>
        <div className="button-row">
          <button disabled={busy} onClick={() => void session.perform(core.previewOverlay)}>{t("preview")}</button>
          <button className="secondary" disabled={busy} onClick={() => void session.perform(core.clearOverlay)}>{t("clear")}</button>
        </div>
      </section>}
    </main>
  </div>;
}

function App() {
  const session = useCoreSession();
  const language = session.status.ready?.settings.language;
  const spanish = language === "es" || ((!language || language === "auto") && navigator.language.startsWith("es"));
  return <Locale.Provider value={spanish}><Settings session={session} /></Locale.Provider>;
}

createRoot(document.getElementById("root")!).render(<App />);
