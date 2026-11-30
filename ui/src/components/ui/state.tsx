// Shared loading / empty / error states (P4.4): the same look and the same screen-reader behaviour everywhere.
// Loading is a polite live region, errors are alerts with an optional retry, empty states say what to do next.
import { CircleAlert, Inbox, Loader2, RotateCcw } from "lucide-react";
import type { ReactNode } from "react";

import { ApiError } from "../../api/client";
import { cn } from "../../lib/utils";
import { Button } from "./button";

export function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.status === 0 ? "The backend is not reachable." : err.detail;
  return err instanceof Error ? err.message : String(err);
}

export function LoadingState({ label = "Loading…", className }: { label?: string; className?: string }) {
  return (
    <div role="status" aria-live="polite" className={cn("flex items-center justify-center gap-2 p-4 text-sm text-muted", className)}>
      <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden />
      <span>{label}</span>
    </div>
  );
}

export function EmptyState({
  title,
  hint,
  icon: Icon = Inbox,
  action,
  className,
}: {
  title: string;
  hint?: ReactNode;
  icon?: typeof Inbox;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col items-center gap-1 p-4 text-center text-sm text-muted", className)}>
      <Icon className="h-6 w-6 opacity-70" aria-hidden />
      <p className="font-medium text-fg">{title}</p>
      {hint && <p>{hint}</p>}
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
      <CircleAlert className="h-6 w-6 text-st-fault" aria-hidden />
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
