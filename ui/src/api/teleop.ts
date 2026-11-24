import { wsBase } from "../lib/config";

export interface TeleopCommand {
  vx: number;
  vy: number;
  wz: number;
  deadman: boolean;
}

export type TeleopState = "connecting" | "open" | "closed" | "rejected";

/**
 * Manual-drive channel (/ws/teleop/{id}). The caller sends at 20 Hz while driving; if this stalls the AGV's
 * 300 ms dead-man stops it. Closing sends nothing more, which also stops the AGV.
 */
export class TeleopSocket {
  private ws: WebSocket | null = null;
  private seq = 0;

  constructor(
    private readonly agvId: number,
    private readonly session: string,
    private readonly token: string,
    private readonly onState: (s: TeleopState, reason?: string) => void,
    private readonly onLostControl: (state: string) => void,
  ) {}

  open(): void {
    const url = `${wsBase()}/ws/teleop/${this.agvId}?token=${encodeURIComponent(this.token)}&session=${encodeURIComponent(this.session)}`;
    const ws = new WebSocket(url);
    this.ws = ws;
    this.onState("connecting");
    ws.onopen = () => this.onState("open");
    ws.onmessage = (ev: MessageEvent<string>) => {
      try {
        const msg = JSON.parse(ev.data) as { type?: string; state?: string };
        if (msg.type === "lost_control") this.onLostControl(msg.state ?? "");
      } catch {
        /* ignore malformed */
      }
    };
    ws.onclose = (ev) => {
      if (this.ws === ws) this.ws = null;
      this.onState(ev.code >= 4000 ? "rejected" : "closed", ev.reason);
    };
  }

  send(cmd: TeleopCommand): boolean {
    if (this.ws?.readyState !== WebSocket.OPEN) return false;
    this.seq += 1;
    this.ws.send(JSON.stringify({ ...cmd, seq: this.seq }));
    return true;
  }

  close(): void {
    const ws = this.ws;
    this.ws = null;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ vx: 0, vy: 0, wz: 0, deadman: false }));
    ws?.close();
  }
}
