import { invoke } from "@tauri-apps/api/core";
import type { CoreStatus } from "./protocol";

export const core = {
  connect: (): Promise<CoreStatus> => invoke("connect_core"),
  status: (): Promise<CoreStatus> => invoke("core_status"),
  checkPermissions: (): Promise<void> => invoke("check_permissions"),
  disconnect: (): Promise<void> => invoke("disconnect_core"),
};
