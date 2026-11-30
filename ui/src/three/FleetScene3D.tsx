import { EmptyState } from "../design-system/State";

/** Replaced in UI.6 by the digital twin. */
export function FleetScene3D({ className }: { className?: string }) {
  return (
    <div className={className}>
      <EmptyState illustration="map" title="3D view" />
    </div>
  );
}
