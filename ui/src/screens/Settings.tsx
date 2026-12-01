// Settings: site roster (the AGVs' zone-lock quorum base), the detection rules the AGVs enforce (P3.5), and users
// and roles (P3.6). Viewing needs any role; roster and rules need engineer, users need admin (the backend checks
// again).
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, Plus, Send, Trash2, UserPlus, XCircle } from "lucide-react";
import { Bot, Cog, DatabaseBackup, Gauge, Palette, Users, Volume2, Wifi } from "lucide-react";
import { motion } from "motion/react";
import { MOTION } from "../design-system/tokens";
import { cn } from "../lib/utils";
import { AppearanceSection, GeneralSection, NetworkSection, QualitySection, SoundSection } from "./SettingsSections";
import { useState } from "react";

import { useAuth } from "../api/auth";
import { useCan } from "../api/permissions";
import { ApiError, api } from "../api/client";
import type { components } from "../generated/api";
import { Button } from "../components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { queryState } from "../components/ui/state";
import { apiBase } from "../lib/config";
import { toast } from "../store";
import { filenameFromDisposition } from "./diagnosticsLogic";
import {
  ACTIONS,
  allErrors,
  describeRule,
  newRule,
  normalizeRule,
  parseIds,
  publishLines,
  ruleErrors,
  ZONES,
  type Action,
  type PublishLine,
  type RuleDraft,
  type Zone,
} from "./settingsLogic";

type RosterOut = components["schemas"]["RosterOut"];
type RulesOut = components["schemas"]["RulesOut"];
type UserOut = components["schemas"]["UserOut"];
type Role = UserOut["role"];
const ROLES: Role[] = ["operator", "engineer", "admin"];
const MIN_PASSWORD = 8;

const INPUT = "h-9 rounded-md border border-border bg-panel-2 px-2 text-sm text-fg";

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  return err instanceof Error ? err.message : String(err);
}

function Results({ lines }: { lines: PublishLine[] }) {
  if (!lines.length) return null;
  return (
    <ul className="mt-2 space-y-1 text-sm" aria-label="publish results">
      {lines.map((l) => (
        <li key={l.agv} className="flex items-center gap-2">
          {l.ok ? <CheckCircle2 className="h-4 w-4 text-st-running" aria-hidden /> : <XCircle className="h-4 w-4 text-st-fault" aria-hidden />}
          <span className="font-medium">{l.agv}</span>
          <span className="text-muted">{l.message}</span>
        </li>
      ))}
    </ul>
  );
}

function RosterCard({ canEdit }: { canEdit: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["roster"], queryFn: () => api<RosterOut>("/fleet/roster") });
  const roster = q.data?.roster as { agv_ids?: number[]; out_of_service?: number[]; roster_version?: number } | null | undefined;
  const [ids, setIds] = useState<string | null>(null);
  const [oos, setOos] = useState<string | null>(null);
  const [lines, setLines] = useState<PublishLine[]>([]);
  const [busy, setBusy] = useState(false);
  const idsText = ids ?? (roster?.agv_ids ?? []).join(", ");
  const oosText = oos ?? (roster?.out_of_service ?? []).join(", ");

  async function publish() {
    const a = parseIds(idsText);
    const b = oosText.trim() ? parseIds(oosText) : [];
    if (typeof a === "string") {
      toast.error(`AGVs: ${a}`);
      return;
    }
    if (typeof b === "string") {
      toast.error(`out of service: ${b}`);
      return;
    }
    if (b.some((i) => !a.includes(i))) {
      toast.error("out-of-service AGVs must be in the roster");
      return;
    }
    setBusy(true);
    try {
      const out = await api<RosterOut>("/fleet/roster", { method: "PUT", body: { agv_ids: a, out_of_service: b } });
      setLines(publishLines(out.results));
      setIds(null);
      setOos(null);
      void qc.invalidateQueries({ queryKey: ["roster"] });
      toast.ok("site roster published");
    } catch (err) {
      toast.error(`roster: ${errorText(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Site roster</CardTitle>
        {roster?.roster_version ? <span className="text-xs text-muted">version {roster.roster_version}</span> : null}
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <p className="text-muted">
          The active AGVs of the site. Lock zones need a majority of them to agree, so keep this list current; mark a broken AGV
          out of service so it no longer blocks zones.
        </p>
        {queryState(q, { what: "the roster" })}
        <label className="flex flex-col gap-1">
          AGV ids
          <input className={INPUT} value={idsText} onChange={(e) => setIds(e.target.value)} disabled={!canEdit} aria-label="roster AGV ids" />
        </label>
        <label className="flex flex-col gap-1">
          Out of service
          <input className={INPUT} value={oosText} onChange={(e) => setOos(e.target.value)} disabled={!canEdit} aria-label="out of service AGV ids" />
        </label>
        <Button variant="primary" onClick={() => void publish()} disabled={!canEdit || busy}>
          <Send className="h-4 w-4" aria-hidden /> Publish roster
        </Button>
        <Results lines={lines} />
      </CardContent>
    </Card>
  );
}

function RuleRow({ rule, all, canEdit, onChange, onDelete }: {
  rule: RuleDraft;
  all: RuleDraft[];
  canEdit: boolean;
  onChange: (r: RuleDraft) => void;
  onDelete: () => void;
}) {
  const errs = ruleErrors(rule, all);
  const num = (v: string) => (v === "" ? NaN : Number(v));
  return (
    <tr className="border-t border-border align-top" data-testid="rule-row">
      <td className="p-1"><input className={`${INPUT} w-28`} value={rule.name} disabled={!canEdit} aria-label="rule name" onChange={(e) => onChange({ ...rule, name: e.target.value })} /></td>
      <td className="p-1"><input className={`${INPUT} w-24`} value={rule.class_name} disabled={!canEdit} aria-label="class" onChange={(e) => onChange({ ...rule, class_name: e.target.value })} /></td>
      <td className="p-1">
        <select className={INPUT} value={rule.zone} disabled={!canEdit} aria-label="zone" onChange={(e) => onChange({ ...rule, zone: e.target.value as Zone })}>
          {ZONES.map((z) => <option key={z} value={z}>{z}</option>)}
        </select>
      </td>
      <td className="p-1"><input className={`${INPUT} w-20`} type="number" step="0.5" value={Number.isNaN(rule.within_m) ? "" : rule.within_m} disabled={!canEdit} aria-label="within m" onChange={(e) => onChange({ ...rule, within_m: num(e.target.value) })} /></td>
      <td className="p-1">
        <select className={INPUT} value={rule.action} disabled={!canEdit} aria-label="action" onChange={(e) => onChange(normalizeRule({ ...rule, action: e.target.value as Action }))}>
          {ACTIONS.map((a) => <option key={a} value={a}>{a}</option>)}
        </select>
      </td>
      <td className="p-1">
        {rule.action === "slow" ? (
          <input className={`${INPUT} w-20`} type="number" step="0.05" value={rule.speed_m_s ?? ""} disabled={!canEdit} aria-label="speed m/s" onChange={(e) => onChange({ ...rule, speed_m_s: num(e.target.value) })} />
        ) : <span className="text-muted">—</span>}
      </td>
      <td className="p-1"><input className={`${INPUT} w-16`} type="number" step="0.05" value={rule.min_score} disabled={!canEdit} aria-label="min score" onChange={(e) => onChange({ ...rule, min_score: num(e.target.value) })} /></td>
      <td className="p-1"><input className={`${INPUT} w-16`} type="number" step="0.5" value={rule.hold_s} disabled={!canEdit} aria-label="hold s" onChange={(e) => onChange({ ...rule, hold_s: num(e.target.value) })} /></td>
      <td className="p-1">
        <Button size="icon" variant="ghost" onClick={onDelete} disabled={!canEdit} aria-label={`delete rule ${rule.name}`}><Trash2 className="h-4 w-4" aria-hidden /></Button>
      </td>
      <td className="p-1 text-xs">
        {errs.length ? <span className="text-st-fault">{errs.join("; ")}</span> : <span className="text-muted">{describeRule(rule)}</span>}
      </td>
    </tr>
  );
}

function RulesCard({ canEdit }: { canEdit: boolean }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["detection-rules"], queryFn: () => api<RulesOut>("/fleet/detection-rules") });
  const stored = q.data?.detection_rules as { version?: number; rules?: RuleDraft[] } | null | undefined;
  const [draft, setDraft] = useState<RuleDraft[] | null>(null);
  const [lines, setLines] = useState<PublishLine[]>([]);
  const [busy, setBusy] = useState(false);
  const rules = draft ?? (stored?.rules ?? []).map((r) => ({ ...r, speed_m_s: r.speed_m_s ?? null }));
  const errors = allErrors(rules);

  function set(next: RuleDraft[]) {
    setDraft(next);
  }

  async function publish() {
    if (errors.length) {
      toast.error("fix the rules first");
      return;
    }
    setBusy(true);
    try {
      const out = await api<RulesOut>("/fleet/detection-rules", { method: "PUT", body: { rules: rules.map(normalizeRule) } });
      setLines(publishLines(out.results));
      setDraft(null);
      void qc.invalidateQueries({ queryKey: ["detection-rules"] });
      toast.ok(`${rules.length} detection rule(s) published`);
    } catch (err) {
      toast.error(`detection rules: ${errorText(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card data-testid="detection-rules">
      <CardHeader>
        <CardTitle>Detection rules</CardTitle>
        {stored?.version ? <span className="text-xs text-muted">version {stored.version}{draft ? " · unsaved changes" : ""}</span> : null}
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <p className="text-muted">
          Run on every AGV, with or without the PC. When a camera sees an object of the class in the zone closer than the
          distance, the AGV slows down, stops (and continues once the object is gone) or raises an alarm. Rules only add
          restrictions; the other safety layers always apply.
        </p>
        {queryState(q, { what: "the detection rules" })}
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead className="text-xs text-muted">
              <tr>
                <th className="p-1">Name</th><th className="p-1">Class</th><th className="p-1">Zone</th><th className="p-1">Within m</th>
                <th className="p-1">Action</th><th className="p-1">Speed m/s</th><th className="p-1">Min score</th><th className="p-1">Hold s</th>
                <th className="p-1"><span className="sr-only">Move</span></th><th className="p-1"><span className="sr-only">Remove</span></th>
              </tr>
            </thead>
            <tbody>
              {rules.map((r, i) => (
                <RuleRow
                  key={i}
                  rule={r}
                  all={rules}
                  canEdit={canEdit}
                  onChange={(n) => set(rules.map((o, j) => (j === i ? n : o)))}
                  onDelete={() => set(rules.filter((_, j) => j !== i))}
                />
              ))}
            </tbody>
          </table>
          {!rules.length && <p className="py-2 text-muted">No rules: only the built-in safety layers apply.</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => set([...rules, newRule(rules)])} disabled={!canEdit}>
            <Plus className="h-4 w-4" aria-hidden /> Add rule
          </Button>
          <Button variant="primary" onClick={() => void publish()} disabled={!canEdit || busy || errors.length > 0}>
            <Send className="h-4 w-4" aria-hidden /> Publish to all AGVs
          </Button>
          {draft && <Button variant="ghost" onClick={() => setDraft(null)}>Discard changes</Button>}
        </div>
        <Results lines={lines} />
      </CardContent>
    </Card>
  );
}

function UsersCard() {
  const isAdmin = useCan("users");
  const me = useAuth((s) => s.user);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["users"], queryFn: () => api<UserOut[]>("/users"), enabled: isAdmin });
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>("operator");
  const refresh = () => void qc.invalidateQueries({ queryKey: ["users"] });

  async function run(what: string, fn: () => Promise<unknown>) {
    try {
      await fn();
      toast.ok(what);
      refresh();
    } catch (err) {
      toast.error(`${what}: ${errorText(err)}`);
    }
  }

  const nameOk = /^[A-Za-z0-9_.-]{2,64}$/.test(name);
  return (
    <Card data-testid="users-card">
      <CardHeader>
        <CardTitle>Users and roles</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <p className="text-muted">
          Operators run the fleet (missions, stops, manual drive). Engineers also release E-stops, clear faults, map, edit
          routes and missions, publish, tune and calibrate. Admins also manage users and AGV registration.
        </p>
        {!isAdmin ? (
          <p className="text-muted">Only admins manage users.</p>
        ) : (
          <>
            {queryState(q, { what: "the users" })}
            <table className="w-full text-left">
              <thead className="text-xs text-muted"><tr><th className="p-1">User</th><th className="p-1">Role</th><th className="p-1">Active</th><th className="p-1"><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {(q.data ?? []).map((u) => {
                  const self = u.id === me?.id;
                  return (
                    <tr key={u.id} className="border-t border-border" data-testid="user-row">
                      <td className="p-1 font-medium">{u.username}{self ? " (you)" : ""}</td>
                      <td className="p-1">
                        <select className={INPUT} value={u.role} disabled={self} aria-label={`role of ${u.username}`}
                          onChange={(e) => void run(`${u.username} is now ${e.target.value}`, () => api(`/users/${u.id}`, { method: "PATCH", body: { role: e.target.value } }))}>
                          {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                        </select>
                      </td>
                      <td className="p-1">
                        <input type="checkbox" checked={u.active} disabled={self} aria-label={`${u.username} active`}
                          onChange={(e) => void run(`${u.username} ${e.target.checked ? "enabled" : "disabled"}`, () => api(`/users/${u.id}`, { method: "PATCH", body: { active: e.target.checked } }))} />
                      </td>
                      <td className="p-1">
                        <Button size="icon" variant="ghost" disabled={self} aria-label={`delete user ${u.username}`}
                          onClick={() => void run(`${u.username} deleted`, () => api(`/users/${u.id}`, { method: "DELETE" }))}>
                          <Trash2 className="h-4 w-4" aria-hidden />
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <div className="flex flex-wrap items-end gap-2 border-t border-border pt-2">
              <label className="flex flex-col gap-1">User name<input className={INPUT} value={name} onChange={(e) => setName(e.target.value)} aria-label="new user name" /></label>
              <label className="flex flex-col gap-1">Initial password<input className={INPUT} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} aria-label="new user password" /></label>
              <label className="flex flex-col gap-1">Role
                <select className={INPUT} value={role} onChange={(e) => setRole(e.target.value as Role)} aria-label="new user role">
                  {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                </select>
              </label>
              <Button variant="primary" disabled={!nameOk || password.length < MIN_PASSWORD}
                onClick={() => void run(`user ${name} added`, async () => {
                  await api("/users", { method: "POST", body: { username: name, password, role } });
                  setName("");
                  setPassword("");
                })}>
                <UserPlus className="h-4 w-4" aria-hidden /> Add user
              </Button>
            </div>
            {password && password.length < MIN_PASSWORD && <p className="text-xs text-st-fault">password: at least {MIN_PASSWORD} characters</p>}
          </>
        )}
      </CardContent>
    </Card>
  );
}

async function downloadBackup(): Promise<void> {
  const token = useAuth.getState().token ?? "";
  const res = await fetch(`${apiBase()}/api/v1/admin/backup`, { headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  const name = filenameFromDisposition(res.headers.get("Content-Disposition"), "fcs_backup.zip");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function BackupCard() {
  const canBackup = useCan("backups");
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      await downloadBackup();
      toast.ok("Backup downloaded");
    } catch (err) {
      toast.error(`Backup failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card data-testid="backup-card">
      <CardHeader>
        <CardTitle>Backup</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <p className="text-muted">
          One zip with the database (users, audit log, maps, routes, missions, parameters, uploaded AGV logs), the sign-in secret and the
          config file. Restore on the PC with the backend stopped: <code className="font-mono">fcs-backend restore FILE</code>.
        </p>
        <Button disabled={!canBackup || busy} onClick={() => void run()} title={canBackup ? "" : "Backups need an admin"}>
          <Download className="h-4 w-4" aria-hidden /> {busy ? "Preparing…" : "Download backup"}
        </Button>
      </CardContent>
    </Card>
  );
}

type Section = "general" | "appearance" | "sound" | "quality" | "users" | "agvs" | "network" | "backup";

const SECTIONS: { id: Section; label: string; icon: typeof Cog }[] = [
  { id: "general", label: "General", icon: Cog },
  { id: "appearance", label: "Appearance & Branding", icon: Palette },
  { id: "sound", label: "Sound", icon: Volume2 },
  { id: "quality", label: "Quality / Performance", icon: Gauge },
  { id: "users", label: "Users & Roles", icon: Users },
  { id: "agvs", label: "AGVs & detection rules", icon: Bot },
  { id: "network", label: "Network", icon: Wifi },
  { id: "backup", label: "Backup", icon: DatabaseBackup },
];

export function Settings() {
  const canEdit = useCan("edit_maps");
  const [section, setSection] = useState<Section>("general");
  return (
    <div className="grid h-full min-h-0 grid-cols-[13.5rem_minmax(0,1fr)] gap-3 p-3 2xl:grid-cols-[15rem_minmax(0,1fr)]">
      <nav className="glass-1 flex flex-col gap-0.5 rounded-xl p-2" aria-label="Settings sections">
        {SECTIONS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setSection(id)}
            aria-current={section === id ? "page" : undefined}
            data-sfx="tick"
            className={cn(
              "relative flex h-10 items-center gap-2.5 rounded-lg px-3 text-left text-sm transition-colors",
              section === id ? "bg-panel-3 font-medium text-fg" : "text-muted hover:bg-panel-2 hover:text-fg",
            )}
          >
            {section === id && <motion.span layoutId="settings-active" className="absolute left-0 top-2 bottom-2 w-1 rounded-r-full bg-accent" transition={MOTION.spring} />}
            <Icon className={cn("h-4 w-4", section === id && "text-fg")} aria-hidden />
            {label}
          </button>
        ))}
      </nav>
      <motion.div key={section} className="min-h-0 overflow-y-auto pr-1" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: MOTION.base, ease: MOTION.ease }}>
        <div className="mx-auto max-w-4xl space-y-4 pb-6">
          <h2 className="text-title font-semibold">{SECTIONS.find((x) => x.id === section)?.label}</h2>
          {section === "general" && <GeneralSection />}
          {section === "appearance" && <AppearanceSection />}
          {section === "sound" && <SoundSection />}
          {section === "quality" && <QualitySection />}
          {section === "users" && <UsersCard />}
          {section === "agvs" && (
            <>
              <RosterCard canEdit={canEdit} />
              <RulesCard canEdit={canEdit} />
            </>
          )}
          {section === "network" && <NetworkSection />}
          {section === "backup" && <BackupCard />}
        </div>
      </motion.div>
    </div>
  );
}
