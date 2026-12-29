import { useCallback, useEffect, useRef, useState } from "react";
import { core } from "./bridge";
import type { CoreStatus } from "./protocol";

const EMPTY: CoreStatus = {
  phase: "disconnected",
  voice_active: false,
  voice: { stage: "idle", reason: null, remaining_ms: 0 },
  ready: null,
  permissions: null,
  error: null,
  pending: null,
  models: null,
};
const POLL_INTERVAL_MS = 500;

export function useCoreSession() {
  const [status, setStatus] = useState<CoreStatus>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const operation = useRef(false);
  const revision = useRef(0);

  const refresh = useCallback(async () => {
    const version = revision.current;
    try {
      const next = await core.status();
      if (version === revision.current && !operation.current) setStatus(next);
    } catch {
      if (version === revision.current && !operation.current) {
        setStatus(EMPTY);
        setError("The native bridge is unavailable.");
      }
    }
  }, []);

  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      if (!operation.current) await refresh();
      if (!disposed) timer = setTimeout(poll, POLL_INTERVAL_MS);
    };
    void poll();
    return () => {
      disposed = true;
      revision.current++;
      clearTimeout(timer);
    };
  }, [refresh]);

  async function perform(action: () => Promise<CoreStatus | void>) {
    if (operation.current) return;
    operation.current = true;
    revision.current++;
    setBusy(true);
    setError(null);
    try {
      const next = await action();
      setStatus(next ?? await core.status());
    } catch (failure) {
      setError(typeof failure === "string" ? failure : "Could not complete the core request.");
    } finally {
      operation.current = false;
      setBusy(false);
    }
  }

  return {
    status, busy: busy || status.pending !== null || status.voice_active, error, perform,
    connect: () => perform(core.connect),
    disconnect: () => perform(core.disconnect),
    checkPermissions: () => perform(core.checkPermissions),
  };
}
