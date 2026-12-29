import type { Permissions } from "./protocol";
import { useCopy } from "./copy";
import { Icon, type IconName } from "./icons";

const permissionRows: { key: keyof Permissions; icon: IconName }[] = [
  { key: "accessibility", icon: "pointer" },
  { key: "microphone", icon: "microphone" },
  { key: "screen_recording", icon: "display" },
  { key: "automation", icon: "keyboard" },
];

export function PermissionsPanel({ permissions, onCheck, disabled }: {
  permissions: Permissions | null;
  onCheck: () => void;
  disabled: boolean;
}) {
  const t = useCopy();
  return <section className="panel settings-card">
    <div className="panel-heading"><h2>{t("permissions")}</h2>
      <button className="secondary" disabled={disabled} onClick={onCheck}>{t("checkPermissions")}</button>
    </div>
    <dl className="details">
      {permissionRows.map(({ key, icon }) => <div key={key}>
        <dt><Icon name={icon} />{t(key)}</dt>
        <dd className={permissions?.[key] === "granted" ? "is-available" : "muted"}>
          {t(permissions?.[key] ?? "notChecked")}
        </dd>
      </div>)}
    </dl>
  </section>;
}
