// Shared loading / empty / error states (P4.4, restyled in UI.1): the same look and the same screen-reader behaviour
// everywhere. Loading is a polite live region with shimmering skeletons, errors are alerts with a clear next step,
// empty states show an original illustration and say what to do next.
import { RotateCcw, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { ApiError } from "../api/client";
import { cn } from "../lib/utils";
import { Button } from "./Button";
import { Illustration, type IllustrationKind } from "./Illustration";
import { Skeleton } from "./Skeleton";

export function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.status === 0 ? "The backend is not reachable." : err.detail;
  return err instanceof Error ? err.message : String(err);
}

export function LoadingState({ label = "Loading…", className, lines = 3 }: { label?: string; className?: string; lines?: number }) {
  return (
    <div role="status" aria-live="polite" className={cn("flex flex-col gap-2.5 p-4", className)}>
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={cn("h-3.5", i === 0 ? "w-2/3" : i % 2 ? "w-full" : "w-5/6")} />
      ))}
      <span className="text-xs text-muted">{label}</span>
    </div>
  );
}

export function EmptyState({
  title,
  hint,
  icon: Icon,
  illustration,
  action,
  className,
}: {
  title: string;
  hint?: ReactNode;
  icon?: LucideIcon;
  illustration?: IllustrationKind;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center gap-1.5 p-4 text-center text-sm text-muted", className)}>
      {illustration ? (
        <Illustration kind={illustration} />
      ) : Icon ? (
        <span className="mb-1 flex h-11 w-11 items-center justify-center rounded-xl border border-border bg-panel-2 text-accent-strong">
          <Icon className="h-5 w-5" aria-hidden />
        </span>
      ) : (
        <Illustration kind="inbox" className="h-16 w-24" />
      )}
      <p className="font-medium text-fg">{title}</p>
      {hint && <p className="max-w-sm leading-relaxed">{hint}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ErrorState({
  error,
  what,
  onRetry,
  className,
}: {
  error: unknown;
  /** What failed, e.g. "the alarms": shown as "Could not load the alarms". */
  what: string;
  onRetry?: () => void;
  className?: string;
}) {
  return (
    <div role="alert" className={cn("flex flex-col items-center gap-1 p-4 text-center text-sm", className)}>
      <Illustration kind="error" className="h-16 w-24" />
      <p className="font-medium text-st-fault">Could not load {what}</p>
      <p className="text-muted">{errorText(error)}</p>
      {onRetry && (
        <Button size="sm" className="mt-2" onClick={onRetry}>
          <RotateCcw className="h-4 w-4" aria-hidden /> Retry
        </Button>
      )}
    </div>
  );
}

interface QueryLike<T> {
  data: T | undefined;
  isLoading: boolean;
  error: unknown;
  refetch: () => unknown;
}

/** Loading, error or empty state for a query, or null when there is data to show. */
export function queryState<T>(
  q: QueryLike<T>,
  opts: { what: string; isEmpty?: (d: T) => boolean; empty?: ReactNode; loadingLabel?: string },
): ReactNode | null {
  if (q.isLoading) return <LoadingState label={opts.loadingLabel ?? `Loading ${opts.what}…`} />;
  if (q.error && q.data === undefined) return <ErrorState error={q.error} what={opts.what} onRetry={() => void q.refetch()} />;
  if (q.data !== undefined && opts.isEmpty?.(q.data)) return opts.empty ?? <EmptyState title={`No ${opts.what}.`} />;
  return null;
}
