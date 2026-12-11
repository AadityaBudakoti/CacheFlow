import { Button, SegmentedControl, Switch, Tooltip } from "@lib/react";
import { motion } from "motion/react";
import { useTidy } from "./store";
import type { TidyMode } from "./types";
import { IconFolder, IconSearch, IconShield } from "../components/icons";

export function FolderCard() {
  const t = useTidy();
  const presets = t.state?.presets ?? [];
  const preset = presets.find((p) => p.path === t.folder);
  const busy = t.job.status === "running";
  const segValue = preset?.id ?? "custom";

  return (
    <section className="cf-card lk-glass td-folder" aria-labelledby="td-folder-h">
      <div className="td-folder__intro">
        <p className="cf-eyebrow">Tidy</p>
        <h2 id="td-folder-h" className="td-folder__title">
          Clear duplicate copies and sort loose files
        </h2>
        <p className="td-folder__sub">
          <IconShield size={15} /> Copies go to the Recycle Bin, never deleted. Every run can be undone.
        </p>
      </div>

      <div className="td-folder__controls">
        <div className="td-folder__row">
          <SegmentedControl<string>
            aria-label="Folder to tidy"
            value={segValue}
            onValueChange={(v) => {
              const p = presets.find((x) => x.id === v);
              if (p) t.setFolder(p.path);
            }}
            options={[
              ...presets.map((p) => ({ value: p.id, label: p.label, disabled: !p.exists || busy })),
              ...(segValue === "custom" ? [{ value: "custom", label: "Other folder" }] : []),
            ]}
          />
          <Button variant="tinted" size="sm" magnetic={false} leadingIcon={<IconFolder size={15} />} onClick={() => void t.pickFolder()} disabled={busy}>
            Choose folder…
          </Button>
        </div>

        <motion.div className="td-folder__path" key={t.folder} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25 }}>
          <IconFolder size={16} />
          <span className="td-folder__pathtext" title={t.folder}>
            <bdi dir="ltr">{t.folder || "No folder chosen"}</bdi>
          </span>
        </motion.div>

        <div className="td-folder__row td-folder__mode">
          <span className="td-folder__label" aria-hidden="true">
            What to do
          </span>
          <SegmentedControl
            aria-label="What to do"
            value={t.mode}
            onValueChange={(v) => t.setMode(v as TidyMode)}
            options={[
              { value: "both", label: "Both", disabled: busy },
              { value: "duplicates", label: "Find duplicates", disabled: busy },
              { value: "sort", label: "Sort loose files", disabled: busy },
            ]}
          />
          <p className="td-folder__hint">
            {t.mode === "sort"
              ? "Puts files sitting loose in this folder into Documents, Images, Installers and so on. No duplicate search, so it's quick."
              : t.mode === "duplicates"
                ? "Finds exact copies and sends the extras to the Recycle Bin. Loose files stay where they are."
                : "Finds exact copies, then sorts the loose files into folders."}
          </p>
        </div>

        <div className="td-folder__row td-folder__row--split">
          <Switch checked={t.mode !== "sort" && t.searchElsewhere} onCheckedChange={t.setSearchElsewhere} disabled={busy || t.mode === "sort"}>
            <span className="td-switch-label">
              Also find copies in my other folders
              <Tooltip label="Looks across your drives (not Windows, Program Files or app data) for files that are exactly the same as ones in this folder. Only copies in this folder are recycled unless you tick others.">
                <span className="td-info" tabIndex={0} aria-label="What this does">
                  ?
                </span>
              </Tooltip>
            </span>
          </Switch>
          <Button
            variant="filled"
            leadingIcon={<IconSearch size={16} />}
            onClick={() => void t.scan()}
            disabled={!t.folder || busy}
            loading={busy && t.job.kind === "scan"}
            loadingLabel="Scanning"
          >
            {t.plan ? "Scan again" : "Scan folder"}
          </Button>
        </div>
      </div>
    </section>
  );
}
