// WHEP client (WebRTC-HTTP Egress Protocol): plays a camera stream straight from the AGV's MediaMTX.
// One HTTP POST carries the SDP offer (with all ICE candidates gathered, no trickle) and returns the answer.

export interface WhepSession {
  /** Stops playback and tells the server (DELETE on the session resource when it gave one). */
  close: () => void;
}

export interface WhepOptions {
  onTrack: (stream: MediaStream) => void;
  onState?: (state: RTCPeerConnectionState) => void;
  /** Max wait for ICE gathering before the offer is sent anyway (ms). */
  iceGatherTimeoutMs?: number;
  fetchImpl?: typeof fetch;
  createPeer?: () => RTCPeerConnection;
}

export const ICE_GATHER_TIMEOUT_MS = 2000;

function waitForIce(pc: RTCPeerConnection, timeoutMs: number): Promise<void> {
  if (pc.iceGatheringState === "complete") return Promise.resolve();
  return new Promise((resolve) => {
    const timer = setTimeout(done, timeoutMs);
    function done() {
      clearTimeout(timer);
      pc.removeEventListener("icegatheringstatechange", check);
      resolve();
    }
    function check() {
      if (pc.iceGatheringState === "complete") done();
    }
    pc.addEventListener("icegatheringstatechange", check);
  });
}

/** Opens a receive-only video session. Throws with a readable message when the server refuses. */
export async function startWhep(url: string, opts: WhepOptions): Promise<WhepSession> {
  const doFetch = opts.fetchImpl ?? fetch;
  const pc = opts.createPeer ? opts.createPeer() : new RTCPeerConnection();
  pc.addTransceiver("video", { direction: "recvonly" });
  pc.ontrack = (ev) => {
    const stream = ev.streams[0] ?? new MediaStream([ev.track]);
    opts.onTrack(stream);
  };
  pc.onconnectionstatechange = () => opts.onState?.(pc.connectionState);
  let resource: string | null = null;
  try {
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    await waitForIce(pc, opts.iceGatherTimeoutMs ?? ICE_GATHER_TIMEOUT_MS);
    const res = await doFetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/sdp" },
      body: pc.localDescription?.sdp ?? offer.sdp ?? "",
    });
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      throw new Error(`video server refused (${res.status})${text ? `: ${text.slice(0, 120)}` : ""}`);
    }
    const location = res.headers.get("Location");
    resource = location ? new URL(location, url).toString() : null;
    await pc.setRemoteDescription({ type: "answer", sdp: await res.text() });
  } catch (err) {
    pc.close();
    throw err instanceof Error ? err : new Error(String(err));
  }
  return {
    close: () => {
      pc.close();
      if (resource) void doFetch(resource, { method: "DELETE" }).catch(() => undefined);
    },
  };
}

export class WhepNotReady extends Error {}

/** Retries startWhep while the server answers 404: right after a start request the AGV's encoder needs a moment
 *  before it publishes. Gives up after `attempts` tries `delayMs` apart (or when `cancelled()` says so). */
export async function startWhepWhenReady(
  url: string,
  opts: WhepOptions,
  attempts = 12,
  delayMs = 700,
  cancelled: () => boolean = () => false,
): Promise<WhepSession> {
  for (let i = 1; ; i++) {
    try {
      return await startWhep(url, opts);
    } catch (err) {
      const notPublishing = err instanceof Error && err.message.includes("(404)");
      if (!notPublishing || i >= attempts || cancelled()) {
        throw notPublishing ? new WhepNotReady("the camera stream did not start (no frames from the AGV?)") : err;
      }
      await new Promise((r) => setTimeout(r, delayMs));
    }
  }
}
