import type { ReactNode } from "react";
import type { Tone } from "@lib/core";
import { AnimatedNumber, Button, cx, Sparkline } from "@lib/react";
import { formatBytes, splitPath } from "../format";
import { IconReveal, IconWarning } from "./icons";

export function Section({
  title,
  subtitle,
  actions,
  children,
  className,
  id,
  flush,
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  id?: string;
  /** No inner padding (for tables that run edge to edge). */
  flush?: boolean;
}) {
  const headingId = id ? `${id}-h` : undefined;
  return (
    <section className={cx("cf-card lk-glass", flush && "cf-card--flush", className)} aria-labelledby={title ? headingId : undefined} id={id}>
      {(title || actions) && (
        <header className="cf-card__head">
          <div className="cf-card__titles">
            {title && <h2 id={headingId} className="cf-card__title">{title}</h2>}
            {subtitle && <p className="cf-card__subtitle">{subtitle}</p>}
          </div>
          {actions && <div className="cf-card__actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Badge({ tone = "gray", children, icon }: { tone?: Tone; children: ReactNode; icon?: ReactNode }) {
  return (
    <span className="cf-badge" data-tone={tone}>
      {icon}
      {children}
    </span>
  );
}

export function Empty({ title, children, icon }: { title: string; children?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="cf-empty">
      {icon && <div className="cf-empty__icon">{icon}</div>}
      <p className="cf-empty__title">{title}</p>
      {children && <div className="cf-empty__body">{children}</div>}
    </div>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="cf-error" role="alert">
      <IconWarning />
      <span>{message}</span>
      {onRetry && (
        <Button size="sm" variant="plain" magnetic={false} onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

/** Two-line path: file or folder name in bold, its parent folder underneath (truncated from the left). */
export function PathCell({ path, name, detail }: { path: string; name?: string; detail?: ReactNode }) {
  const { dir, leaf } = splitPath(path);
  return (
    <div className="cf-path" title={path}>
      <span className="cf-path__leaf">{name ?? leaf}</span>
      <span className="cf-path__dir">
        <bdi>{dir || path}</bdi>
      </span>
      {detail && <span className="cf-path__detail">{detail}</span>}
    </div>
  );
}

export function RevealButton({ path, onReveal, label }: { path: string; onReveal: (p: string) => void; label: string }) {
  return (
    <Button size="sm" variant="tinted" magnetic={false} leadingIcon={<IconReveal size={15} />} onClick={() => onReveal(path)} aria-label={`Show ${label} in File Explorer`}>
      Show
    </Button>
  );
}

export function Bytes({ value, prefix }: { value: number; prefix?: string }) {
  return (
    <span className="cf-num">
      {prefix}
      {formatBytes(value)}
    </span>
  );
}

/** Thin progress track. No value = indeterminate shimmer. */
export function Meter({ value, label, tone = "blue" }: { value?: number; label: string; tone?: Tone }) {
  const det = typeof value === "number" && Number.isFinite(value);
  const pct = det ? Math.max(0, Math.min(1, value!)) * 100 : undefined;
  return (
    <div
      className="cf-meter"
      data-tone={tone}
      role="progressbar"
      aria-label={label}
      aria-valuemin={det ? 0 : undefined}
      aria-valuemax={det ? 100 : undefined}
      aria-valuenow={det ? Math.round(pct!) : undefined}
      data-indeterminate={!det || undefined}
    >
      <span className="cf-meter__fill" style={det ? { width: `${pct}%` } : undefined} />
    </div>
  );
}

export function Skeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="cf-skeleton" aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} style={{ width: `${92 - i * 14}%` }} />
      ))}
    </div>
  );
}

/**
 * Stat card for byte counts. Uses the library's stat styling, but interpolates raw bytes
 * and formats every frame, so a count that crosses MB → GB reads correctly the whole way
 * (StatCard counts in one fixed unit).
 */
export function BytesStat({
  label,
  bytes,
  trend,
  trendLabels,
}: {
  label: ReactNode;
  bytes: number | null;
  trend?: number[];
  trendLabels?: string[];
}) {
  return (
    <div className="lk-stat lk-glass">
      <p className="lk-stat__label">{label}</p>
      <p className="lk-stat__value">{bytes === null ? "—" : <AnimatedNumber value={bytes} format={formatBytes} animateOnMount />}</p>
      {trend && trend.length > 1 && (
        <Sparkline className="lk-stat__spark" data={trend} labels={trendLabels} height={56} interactive tone="blue" formatValue={(v) => formatBytes(v)} />
      )}
    </div>
  );
}
