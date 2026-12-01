// Design-system showcase (UI.14, development builds only): every component of src/design-system, side by side in
// the dark and the light theme (each column carries its own theme class, so both render at once).
import { BatteryCharging, CircleAlert, Play, Search, Wifi } from "lucide-react";
import { lazy, Suspense, useState, type ReactNode } from "react";

import { AgvGlyph } from "../components/AgvGlyph";
import {
  ArcGauge,
  BatteryRing,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Field,
  Illustration,
  Input,
  Kbd,
  KpiTile,
  LoadingState,
  NumberTicker,
  ProgressRing,
  Select,
  SignalBars,
  Skeleton,
  Slider,
  Sparkline,
  StatusChip,
  STATUS_HEX,
  Switch,
  Tabs,
} from "../design-system";
import { allStates, statusLook } from "../status";

const AgvViewer = lazy(() => import("../three/AgvViewer").then((m) => ({ default: m.AgvViewer })));

function Section({ title, children, wide = false }: { title: string; children: ReactNode; wide?: boolean }) {
  return (
    <Card className={wide ? "xl:col-span-2" : undefined}>
      <CardHeader className="border-b border-border pb-3">
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-wrap items-center gap-3">{children}</CardContent>
    </Card>
  );
}

function Column({ theme }: { theme: "dark" | "light" }) {
  const [tab, setTab] = useState<"a" | "b" | "c">("a");
  const [on, setOn] = useState(true);
  const [val, setVal] = useState(40);
  const [dialog, setDialog] = useState(false);
  const [n, setN] = useState(42);
  return (
    <section className={`${theme} min-w-0 rounded-xl border border-border bg-bg p-6 text-fg`} data-testid={`showcase-${theme}`} aria-label={theme === "dark" ? "Dark theme" : "Light theme"}>
      <div className="mb-5 flex items-baseline justify-between">
        <h2 className="text-title font-semibold">{theme === "dark" ? "Dark theme" : "Light theme"}</h2>
        <span className="font-mono text-xs text-muted">{theme === "dark" ? "matte black · #0a0a0a" : "paper white · #f3f3f4"}</span>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
      <Section title="Type scale" wide>
        <div className="grid w-full gap-x-10 gap-y-1 md:grid-cols-2">
          <div className="text-display font-semibold">Display</div>
          <div className="text-title font-semibold">Title</div>
          <div className="text-heading font-semibold">Heading</div>
          <div className="text-body">Body text, generous line height for reading.</div>
          <div className="text-caption text-muted">Caption · muted</div>
          <div className="font-mono text-data">0.42 m/s</div>
        </div>
      </Section>
      <Section title="Buttons">
        <Button variant="primary">Primary</Button>
        <Button>Default</Button>
        <Button variant="outline">Outline</Button>
        <Button variant="ghost">Ghost</Button>
        <Button variant="success">
          <Play className="h-4 w-4" aria-hidden /> Resume
        </Button>
        <Button variant="warning">Pause</Button>
        <Button variant="danger">Soft E-stop</Button>
        <Button variant="dangerSolid">E-STOP</Button>
        <Button disabled>Disabled</Button>
        <Button size="sm">Small</Button>
        <Button size="lg" variant="primary">
          Large
        </Button>
      </Section>
      <Section title="Status chips (colour + icon + label)">
        {allStates().map((s) => (
          <StatusChip key={s} look={statusLook(s, true, false)} />
        ))}
        <StatusChip look={statusLook("RUNNING_MISSION", true, true)} />
      </Section>
      <Section title="Fields">
        <Field label="Text" className="w-56">
          <Input placeholder="Type here" />
        </Field>
        <Field label="Select" className="w-56">
          <Select defaultValue="b">
            <option value="a">Option A</option>
            <option value="b">Option B</option>
          </Select>
        </Field>
        <span className="flex gap-1">
          <Kbd>Ctrl</Kbd>
          <Kbd>K</Kbd>
        </span>
        <label className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden />
          <input className="h-10 rounded-lg border pl-9 pr-3 text-sm" placeholder="Search" aria-label="Search" />
        </label>
      </Section>
      <Section title="Tabs, switch, slider">
        <Tabs label={`Demo tabs ${theme}`} value={tab} onChange={setTab} items={[{ id: "a", label: "Overview" }, { id: "b", label: "Telemetry" }, { id: "c", label: "Logs" }]} />
        <Switch checked={on} onChange={setOn} label={`Demo switch ${theme}`} showLabel />
        <div className="w-56">
          <Slider label={`Demo slider ${theme}`} value={val} min={0} max={100} step={5} onChange={setVal} />
        </div>
      </Section>
      <Section title="Data">
        <BatteryRing pct={82} />
        <BatteryRing pct={18} />
        <BatteryRing pct={55} charging />
        <ProgressRing value={0.66} size={48} />
        <SignalBars rssi={-52} />
        <SignalBars rssi={-72} />
        <SignalBars rssi={null} online={false} />
        <Sparkline values={[3, 4, 3, 6, 5, 7, 9, 8, 10]} />
        <button type="button" className="rounded-md border border-border px-3 py-1" onClick={() => setN((x) => x + Math.round(Math.random() * 20 - 8))}>
          <NumberTicker value={n} className="text-heading" />
        </button>
        <ArcGauge value={0.32} max={0.5} limit={0.4} unit="m/s" label={`Speed ${theme}`} size={150} />
      </Section>
      <Section title="KPI tiles" wide>
        <div className="grid w-full grid-cols-2 gap-3 lg:grid-cols-4">
          <KpiTile label="AGVs online" value={9} icon={<Wifi className="h-5 w-5" />} spark={[6, 7, 8, 8, 9, 9]} />
          <KpiTile label="Charging" value={2} icon={<BatteryCharging className="h-5 w-5" />} tone={STATUS_HEX.warning} spark={[1, 2, 2, 3, 2]} />
          <KpiTile label="Fault" value={1} icon={<CircleAlert className="h-5 w-5" />} tone={STATUS_HEX.fault} />
          <KpiTile label="Uptime" value={99.2} decimals={1} suffix=" %" />
        </div>
      </Section>
      <Section title="Surface elevations">
        {[1, 2, 3].map((e) => (
          <Card key={e} elevation={e as 1 | 2 | 3} className="flex h-20 w-32 items-center justify-center text-sm">
            Level {e}
          </Card>
        ))}
      </Section>
      <Section title="AGV glyph and illustrations" wide>
        {(["running", "idle", "warning", "fault", "offline"] as const).map((t) => (
          <AgvGlyph key={t} tone={t} size={48} theta={0.4} steering={[0.3, 0.3]} />
        ))}
        {(["fleet", "clear", "map", "camera", "search", "inbox", "error"] as const).map((k) => (
          <Illustration key={k} kind={k} className="h-16 w-24" />
        ))}
      </Section>
      <Section title="States" wide>
        <div className="grid w-full grid-cols-1 gap-3 md:grid-cols-3">
          <LoadingState label="Loading AGVs…" />
          <EmptyState illustration="fleet" title="No AGVs yet" hint="They appear when they connect." />
          <ErrorState error={new Error("timeout")} what="the alarms" onRetry={() => undefined} />
        </div>
        <Skeleton className="h-6 w-full" />
      </Section>
      <Section title="Dialog">
        <Button onClick={() => setDialog(true)}>Open confirmation</Button>
        <ConfirmDialog open={dialog} onOpenChange={setDialog} title="Release E-stop on AGV-03?" description="Make sure the area is clear." confirmLabel="Release E-stop" onConfirm={() => undefined} />
      </Section>
      </div>
    </section>
  );
}

export function Showcase() {
  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mb-6 flex items-center gap-6">
        <div>
          <h2 className="text-title font-semibold">Design system</h2>
          <p className="text-sm text-muted">Every component of src/design-system in both themes. Development builds only.</p>
        </div>
        <div className="glass-1 ml-auto h-44 w-80 overflow-hidden rounded-xl">
          <Suspense fallback={<Skeleton className="h-full rounded-none" />}>
            <AgvViewer demo className="h-full" label="Procedural AGV model" />
          </Suspense>
        </div>
      </div>
      <div className="space-y-6">
        <Column theme="dark" />
        <Column theme="light" />
      </div>
    </div>
  );
}
