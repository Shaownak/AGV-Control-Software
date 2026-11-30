import { cn } from "../lib/utils";

/** Shimmering placeholder for data that is still loading (never a bare spinner or an empty flash). */
export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("skeleton h-4 w-full", className)} aria-hidden />;
}

export function SkeletonCard({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div className={cn("glass-1 space-y-3 rounded-xl p-4", className)} aria-hidden>
      <Skeleton className="h-5 w-1/2" />
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={cn("h-3.5", i % 2 ? "w-3/4" : "w-full")} />
      ))}
    </div>
  );
}
