/** Preview-only WSL / Docker disks: Ubuntu and Docker Desktop's data disk, with Docker running at first. */
import type { Api } from "../api";
import type { VDisk, VDiskJob, VDiskState, VDiskStep } from "../types";

const GB = 1024 ** 3;
const U = "C:\\Users\\you";
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

const disks: VDisk[] = [
  { id: "wsl:{ubuntu}", kind: "wsl", name: "Ubuntu", path: `${U}\\AppData\\Local\\Packages\\CanonicalGroupLimited.Ubuntu_79rhkp1fndgsc\\LocalState\\ext4.vhdx`, size: 38.6 * GB, sparse: false, distro: "Ubuntu" },
  { id: "wsl:{debian}", kind: "wsl", name: "Debian", path: `${U}\\AppData\\Local\\wsl\\{4d1297e9-5c1b}\\ext4.vhdx`, size: 2.1 * GB, sparse: true, distro: "Debian" },
  { id: "docker", kind: "docker", name: "Docker Desktop data", path: `${U}\\AppData\\Local\\Docker\\wsl\\disk\\docker_data.vhdx`, size: 61.2 * GB, sparse: false, distro: null },
];
let dockerUp = true;
let running = ["Ubuntu", "docker-desktop"];
let job: VDiskJob | null = null;
let seq = 0;
let rechecks = 0;
let usageShown = false;
let inside: Record<string, number> = { "wsl:{ubuntu}": 21.4 * GB, docker: 19.8 * GB };

const state = (): VDiskState => ({ disks: disks.map((d) => ({ ...d })), wsl_available: true, docker_cli: true, docker_desktop_running: dockerUp, running_distros: running, job });

function refuse(disk: VDisk, step: VDiskStep): string | null {
  if ((step === "prune" || step === "docker_usage") && !dockerUp) return "Docker Desktop isn't running. Start it, then try again.";
  if (step === "shutdown" && dockerUp) return "Quit Docker Desktop first (right-click its icon by the clock, then Quit), so it isn't cut off mid-write.";
  if (step === "compact" && dockerUp) return "Quit Docker Desktop first.";
  if (step === "compact" && running.length) return `WSL is still running (${running.join(", ")}). Stop WSL first.`;
  if (step === "compact" && disk.sparse) return "This disk is sparse: it gives space back by itself and can't be compacted.";
  return null;
}

async function work(disk: VDisk, step: VDiskStep) {
  const j = job!;
  const say = (line: string) => (j.log = [...j.log, line]);
  if (step === "docker_usage") {
    await sleep(500);
    usageShown = true;
    j.result = { table: "TYPE            TOTAL   ACTIVE   SIZE      RECLAIMABLE\nImages          23      4        17.9GB    14.2GB (79%)\nContainers      6       2        412MB     388MB (94%)\nLocal Volumes   5       3        6.4GB     1.1GB (17%)\nBuild Cache     118     0        9.3GB     9.3GB" };
  } else if (step === "prune") {
    say("$ image prune --all --force");
    for (const id of ["node:20", "python:3.12-slim", "postgres:15", "mcr.microsoft.com/dotnet/sdk:8.0"]) {
      await sleep(350);
      say(`untagged: ${id}`);
    }
    say("Total reclaimed space: 14.2GB");
    say("$ builder prune --all --force");
    await sleep(600);
    say("Total:\t9.3GB");
    inside.docker = 19.8 * GB - 23.5 * GB * 0.4;
    j.result = { note: "Removed. The disk file only gets smaller after you compact it." };
  } else if (step === "export") {
    say(`$ wsl --export ${disk.distro} "${U}\\Documents\\CacheFlow backups\\${disk.distro} 2026-12-11 1120.tar"`);
    await sleep(2200);
    say("Export in progress, this may take a few minutes.");
    await sleep(800);
    say("The operation completed successfully.");
    j.result = { backup: `${U}\\Documents\\CacheFlow backups\\${disk.distro} 2026-12-11 1120.tar`, size: 21.4 * GB };
  } else if (step === "shutdown") {
    say("$ wsl --shutdown");
    await sleep(1200);
    running = [];
    j.result = { running: [] };
  } else if (step === "compact") {
    say(`diskpart: select vdisk file="${disk.path}" › attach vdisk readonly › compact vdisk › detach vdisk`);
    await sleep(700);
    say("DiskPart successfully selected the virtual disk file.");
    say("DiskPart successfully attached the virtual disk file.");
    for (const pct of [10, 30, 55, 80, 100]) {
      await sleep(450);
      say(`  ${pct} percent completed`);
    }
    say("DiskPart successfully compacted the virtual disk file.");
    say("DiskPart successfully detached the virtual disk file.");
    const before = disk.size;
    const after = Math.round((inside[disk.id] ?? disk.size) * 1.04);
    disk.size = after;
    j.result = { before, after, saved: Math.max(0, before - after) };
  }
  j.status = "done";
}

export const mockVDisk: Pick<Api, "vdiskState" | "vdiskStep" | "vdiskStatus"> = {
  async vdiskState() {
    // Preview stand-in for quitting Docker Desktop: once Docker's usage has been shown, the
    // third look at the state after it finds Docker quit: the refresh after the usage table,
    // then prune + one re-check, or two re-checks.
    if (usageShown && job?.status !== "running") rechecks++;
    if (rechecks >= 3 && dockerUp && job?.status !== "running") {
      dockerUp = false;
      running = running.filter((r) => r !== "docker-desktop");
    }
    return state();
  },
  async vdiskStep(diskId, step) {
    const disk = disks.find((d) => d.id === diskId);
    if (!disk) throw new Error("That disk isn't there any more. Refresh the list.");
    if (job?.status === "running") throw new Error("Another step is still running. Wait for it to finish.");
    const no = refuse(disk, step);
    if (no) throw new Error(no);
    job = { id: ++seq, disk_id: diskId, step, status: "running", log: [], result: {}, error: null, elapsed: 0 };
    void work(disk, step);
    return { job: { ...job } };
  },
  async vdiskStatus() {
    return { job: job ? { ...job, log: [...job.log] } : null };
  },
};
