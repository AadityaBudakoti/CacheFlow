// The subset of @lib/react that CacheFlow uses, imported per component so the
// bundle doesn't pull in menus, command palette, sheets, etc. via the barrel file.
// The vite/tsconfig alias points "@lib/react" here; vendor/lib/react is untouched.
export { LibProvider, useReducedMotion } from "../vendor/lib/react/provider";
// Same as the library barrel: core tokens and glass must load before component CSS.
import "@lib/core/styles.css";
export { cx } from "../vendor/lib/react/utils";
export { Button } from "../vendor/lib/react/button/Button";
export { Checkbox } from "../vendor/lib/react/checkbox/Checkbox";
export { Switch } from "../vendor/lib/react/switch/Switch";
export { Dialog } from "../vendor/lib/react/dialog/Dialog";
export { NumberField } from "../vendor/lib/react/primitives/NumberField";
export { SegmentedControl } from "../vendor/lib/react/primitives/SegmentedControl";
export { Tooltip, TooltipProvider } from "../vendor/lib/react/primitives/Tooltip";
export { ToastProvider, useToast } from "../vendor/lib/react/toast/Toast";
export { StatCard } from "../vendor/lib/react/stat/StatCard";
export { Sparkline } from "../vendor/lib/react/stat/Sparkline";
export { BarChart } from "../vendor/lib/react/charts/BarChart";
export { DonutChart } from "../vendor/lib/react/charts/DonutChart";
export { AnimatedNumber } from "../vendor/lib/react/motion/AnimatedNumber";
export { Reveal, Stagger } from "../vendor/lib/react/motion/Reveal";
export { Tabs, TabList, Tab, TabPanel } from "../vendor/lib/react/tabs/Tabs";
export { Treemap } from "../vendor/lib/react/charts/Treemap";
