import { Construction } from "lucide-react";

const PLANNED: Record<string, string> = {
  map: "Map Studio: SLAM, map editing, route graph editor and publishing (P1.7 UI / P3.1). The backend endpoints exist already.",
  missions: "Missions: build mission programs, assign them to AGVs and follow progress (P3).",
  tuning: "Tuning and calibration wizards with live plots, save and roll back (P3.6).",
  diagnostics: "Diagnostics: health checklist, fault codes with suggested fixes, self-test, log export (P2.4).",
  settings: "Settings: users and roles, AGV registration, network, LAN access, backups.",
};

export function Placeholder({ screen }: { screen: string }) {
  return (
    <div className="flex h-full items-center justify-center p-8">
      <div className="max-w-md text-center text-muted">
        <Construction className="mx-auto h-10 w-10" aria-hidden />
        <p className="mt-3">{PLANNED[screen] ?? "Coming in a later phase."}</p>
      </div>
    </div>
  );
}
