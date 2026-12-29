import { useState, type FormEvent } from "react";
import { appIcon } from "./assets";
import { useCopy, type Copy } from "./copy";
import { Icon, type IconName } from "./icons";
import type { PreferencePage } from "./preferences";

export type Page = PreferencePage | "providers";
const GROUPS: { title: Copy; pages: { page: Page; icon: IconName }[] }[] = [
  { title: "you", pages: [{ page: "general", icon: "sliders" }] },
  { title: "work", pages: [
    { page: "behavior", icon: "cursor" }, { page: "screen", icon: "display" }, { page: "privacy", icon: "shield" },
  ] },
  { title: "intelligence", pages: [
    { page: "account", icon: "sparkles" }, { page: "providers", icon: "plug" }, { page: "live", icon: "waveform" },
  ] },
  { title: "device", pages: [{ page: "usage", icon: "chart" }] },
];

export function Sidebar({ page, onPage }: { page: Page; onPage: (page: Page) => void }) {
  const t = useCopy();
  const [query, setQuery] = useState("");
  const groups = GROUPS.map(group => ({ ...group, pages: group.pages.filter(
    item => t(item.page).toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  ) })).filter(group => group.pages.length);
  function search(event: FormEvent) {
    event.preventDefault();
    const first = groups[0]?.pages[0]?.page;
    if (first) onPage(first);
  }
  return <aside className="sidebar">
    <div className="brand"><img src={appIcon} alt="" /><strong>Airflow</strong></div>
    <form onSubmit={search} className="search">
      <Icon name="search" size={15} />
      <input aria-label={t("search")} placeholder={t("search")} value={query} onChange={event => setQuery(event.target.value)} />
    </form>
    <nav aria-label={t("settings")}>
      {groups.map(group => <section key={group.title} className="nav-group">
        <h2>{t(group.title)}</h2>
        {group.pages.map(item => <button key={item.page} type="button"
          aria-current={item.page === page ? "page" : undefined} onClick={() => onPage(item.page)}>
          <Icon name={item.icon} />{t(item.page)}
        </button>)}
      </section>)}
    </nav>
  </aside>;
}
