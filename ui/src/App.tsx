import { useEffect, useState } from "react";
import { Button, Dialog, SegmentedControl, Tab, TabList, TabPanel, Tabs, Tooltip, useToast } from "@lib/react";
import { useStore, type TabId } from "./store";
import { formatBytes } from "./format";
import { OverviewTab } from "./tabs/Overview";
import { CleanTab } from "./tabs/Clean";
import { TidyTab } from "./tabs/Tidy";
import { ExplorerTab } from "./tabs/Explorer";
import { SpaceMapTab } from "./tabs/SpaceMap";
import { InventoryTab } from "./tabs/Inventory";
import { HistoryTab } from "./tabs/History";
import { IconAuto, IconDesktop, IconMoon, IconPower, IconRefresh, IconShield, IconSun, LogoMark } from "./components/icons";
import type { Api } from "./api";
import type { ShortcutStatus } from "./types";

type Theme = "auto" | "light" | "dark";
const THEME_KEY = "cacheflow.theme";

function readTheme(): Theme {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return v === "light" || v === "dark" ? v : "auto";
  } catch {
    return "auto";
  }
}

/** "Add to desktop" for anyone who unticked the desktop shortcut in setup. Shown only in the
 *  installed app, and only while there's no CacheFlow shortcut on the desktop. */
function DesktopShortcutButton({ api }: { api: Api }) {
  const { toast } = useToast();
  const [status, setStatus] = useState<ShortcutStatus | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    api.shortcutStatus().then(
      (st) => live && setStatus(st),
      () => live && setStatus(null),
    );
    return () => {
      live = false;
    };
  }, [api]);
  if (!status?.supported || status.exists) return null;
  const add = async () => {
    setBusy(true);
    try {
      setStatus(await api.addDesktopShortcut());
      toast({ kind: "success", title: "Shortcut added", description: "CacheFlow is on your desktop now." });
    } catch (e) {
      toast({ kind: "error", title: "Couldn't add the shortcut", description: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Tooltip label="Put a CacheFlow shortcut on your desktop">
      <Button variant="tinted" tone="gray" size="sm" loading={busy} loadingLabel="Adding" leadingIcon={<IconDesktop size={16} />} onClick={add}>
        Add to desktop
      </Button>
    </Tooltip>
  );
}

function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(readTheme);
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "auto") root.removeAttribute("data-lk-theme");
    else root.setAttribute("data-lk-theme", theme);
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      /* storage can be unavailable; the choice just won't persist */
    }
  }, [theme]);
  return [theme, setTheme];
}

const TABS: { id: TabId; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "clean", label: "Clean" },
  { id: "tidy", label: "Tidy" },
  { id: "explorer", label: "Explorer" },
  { id: "space", label: "Space map" },
  { id: "inventory", label: "Inventory" },
  { id: "history", label: "History" },
];

export function App({ api }: { api: Api }) {
  const s = useStore();
  const [theme, setTheme] = useTheme();
  const [confirmStop, setConfirmStop] = useState(false);
  const scan = s.scan.data;
  const busy = s.scan.loading || s.history.loading || s.inventory.loading || s.audit.loading;

  if (s.stopped) {
    return (
      <main className="cf-stopped">
        <div className="cf-card lk-glass">
          <LogoMark size={44} />
          <h1>CacheFlow has stopped</h1>
          <p>You can close this window. Open CacheFlow from the Start menu any time.</p>
        </div>
      </main>
    );
  }

  return (
    <div className="cf-app">
      <div className="cf-backdrop" aria-hidden="true" />
      <header className="cf-header lk-glass">
        <div className="cf-brand">
          <LogoMark />
          <div>
            <h1 className="cf-brand__name">CacheFlow</h1>
            <p className="cf-brand__tag">Offline storage cleaner</p>
          </div>
        </div>

        <div className="cf-header__status">
          {scan && (
            <Tooltip
              label={
                scan.is_admin
                  ? "Running as administrator: system caches are cleaned directly."
                  : "Running as a standard user. Windows asks for permission only when you clean system caches."
              }
            >
              <span className="cf-pill" data-tone={scan.is_admin ? "orange" : "gray"} tabIndex={0}>
                <IconShield size={14} />
                {scan.is_admin ? "Admin" : "Standard"}
              </span>
            </Tooltip>
          )}
          {s.history.data && s.history.data.lifetime_freed_bytes > 0 && (
            <span className="cf-pill" data-tone="green">
              {formatBytes(s.history.data.lifetime_freed_bytes)} freed so far
            </span>
          )}
        </div>

        <div className="cf-header__actions">
          <DesktopShortcutButton api={api} />
          <SegmentedControl<Theme>
            aria-label="Appearance"
            size="sm"
            iconOnly
            value={theme}
            onValueChange={setTheme}
            options={[
              { value: "auto", label: "Match system", icon: <IconAuto size={16} /> },
              { value: "light", label: "Light", icon: <IconSun size={16} /> },
              { value: "dark", label: "Dark", icon: <IconMoon size={16} /> },
            ]}
          />
          <Tooltip label="Rescan everything">
            <Button
              variant="tinted"
              tone="gray"
              iconOnly
              aria-label="Rescan everything"
              loading={busy}
              loadingLabel="Scanning"
              onClick={s.refreshAll}
            >
              <IconRefresh />
            </Button>
          </Tooltip>
          <Tooltip label="Stop CacheFlow">
            <Button variant="tinted" tone="red" iconOnly aria-label="Stop CacheFlow" onClick={() => setConfirmStop(true)}>
              <IconPower />
            </Button>
          </Tooltip>
        </div>
      </header>

      <Tabs value={s.tab} onValueChange={(v) => s.setTab(v as TabId)} className="cf-tabs">
        <nav className="cf-tabbar" aria-label="Sections">
          <TabList glass aria-label="CacheFlow sections">
            {TABS.map((t) => (
              <Tab key={t.id} value={t.id}>
                {t.label}
              </Tab>
            ))}
          </TabList>
        </nav>
        <main className="cf-main">
          <TabPanel value="overview"><OverviewTab /></TabPanel>
          <TabPanel value="clean"><CleanTab /></TabPanel>
          <TabPanel value="tidy"><TidyTab /></TabPanel>
          <TabPanel value="explorer"><ExplorerTab /></TabPanel>
          <TabPanel value="space"><SpaceMapTab /></TabPanel>
          <TabPanel value="inventory"><InventoryTab /></TabPanel>
          <TabPanel value="history"><HistoryTab /></TabPanel>
        </main>
      </Tabs>

      <footer className="cf-footer">
        Everything runs on this PC. No internet, no accounts, no telemetry.
      </footer>

      <Dialog
        open={confirmStop}
        onOpenChange={setConfirmStop}
        title="Stop CacheFlow?"
        description={s.sweep?.status === "running" ? "The inventory still being counted will be cancelled." : "CacheFlow will close. Open it from the Start menu to come back."}
        width={420}
        footer={
          <>
            <Button variant="plain" magnetic={false} data-autofocus onClick={() => setConfirmStop(false)}>
              Keep running
            </Button>
            <Button variant="destructive" magnetic={false} onClick={() => { setConfirmStop(false); void s.shutdown(); }}>
              Stop
            </Button>
          </>
        }
      />
    </div>
  );
}
