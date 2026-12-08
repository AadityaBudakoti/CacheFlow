import { AnimatePresence, motion } from "motion/react";
import { useTidy } from "../tidy/store";
import { FolderCard } from "../tidy/FolderCard";
import { ScanProgress } from "../tidy/ScanProgress";
import { PlanReview } from "../tidy/PlanReview";
import { InterruptedBanner, LastRunCard, RunsSection, WorkProgress } from "../tidy/Runs";
import { ErrorNote } from "../components/ui";
import "../tidy/tidy.css";

const swap = {
  initial: { opacity: 0, y: 12 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, y: -8 },
  transition: { duration: 0.28, ease: [0.22, 1, 0.36, 1] as const },
};

export function TidyTab() {
  const t = useTidy();
  const running = t.job.status === "running";
  const stage = running ? (t.job.kind === "scan" ? "scan" : "work") : t.plan ? "plan" : "idle";

  if (t.error && !t.state) return <ErrorNote message={t.error} onRetry={() => void t.refresh()} />;

  return (
    <div className="cf-stack td">
      <InterruptedBanner />
      <FolderCard />
      <LastRunCard />
      <AnimatePresence mode="wait" initial={false}>
        {stage === "scan" && (
          <motion.div key="scan" {...swap}>
            <ScanProgress />
          </motion.div>
        )}
        {stage === "work" && (
          <motion.div key="work" {...swap}>
            <WorkProgress />
          </motion.div>
        )}
        {stage === "plan" && t.plan && (
          <motion.div key={`plan-${t.plan.id}`} {...swap}>
            <PlanReview plan={t.plan} />
          </motion.div>
        )}
      </AnimatePresence>
      <RunsSection />
    </div>
  );
}
