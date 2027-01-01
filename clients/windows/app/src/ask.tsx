import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { core } from "./bridge";
import "./font.css";
import "./ask.css";

function Ask() {
  const [text, setText] = useState("");
  const [spanish, setSpanish] = useState(navigator.language.startsWith("es"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const status = await core.status();
        if (active) setSpanish(status.ready?.settings.language === "es" ||
          (status.ready?.settings.language !== "en" && navigator.language.startsWith("es")));
      } catch { /* The core error stays in the main settings window. */ }
    };
    void poll();
    const timer = setInterval(() => void poll(), 1000);
    return () => { active = false; clearInterval(timer); };
  }, []);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy || !text.trim()) return;
    setBusy(true);
    setError("");
    try {
      await core.submitText(text);
      setText("");
    } catch {
      setError(spanish ? "No se pudo enviar. Comprueba que Acciones siga escuchando." :
        "Could not send. Check that Actions is still listening.");
    } finally { setBusy(false); }
  };
  const stop = async () => {
    setBusy(true);
    try { await core.stopVoicePreview(); setText(""); }
    catch { setError(spanish ? "No se pudo detener la sesión." : "Could not stop the session."); }
    finally { setBusy(false); }
  };
  return <div className="ask-shell">
    <form onSubmit={(event) => void submit(event)}>
      <span className="ask-dot" aria-hidden="true" />
      <input autoFocus value={text} onChange={(event) => setText(event.target.value)}
        maxLength={512} aria-label={spanish ? "Escribe a Airflow" : "Type to Airflow"}
        placeholder={spanish ? "Pregunta o pide una acción…" : "Ask or request an action…"}/>
      <button type="submit" disabled={busy || !text.trim()}>{spanish ? "Enviar" : "Send"}</button>
      <button type="button" className="stop" disabled={busy} onClick={() => void stop()}>
        {spanish ? "Detener" : "Stop"}
      </button>
    </form>
    {error && <p role="alert">{error}</p>}
  </div>;
}

createRoot(document.getElementById("root")!).render(<Ask />);
