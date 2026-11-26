import { describe, expect, it, vi } from "vitest";

import { boxColor, containRect, mapBox } from "./overlay";
import { startWhep, startWhepWhenReady, WhepNotReady } from "./whep";

describe("overlay geometry", () => {
  it("letterboxes a 16:9 picture in a square element", () => {
    expect(containRect(400, 400, 1280, 720)).toEqual({
      x: 0,
      y: 87.5,
      w: 400,
      h: 225,
    });
    expect(containRect(0, 400, 1280, 720)).toEqual({ x: 0, y: 0, w: 0, h: 0 });
  });

  it("maps image pixels into the element", () => {
    const pic = containRect(640, 480, 1280, 720); // 640 x 360 at y = 60
    expect(mapBox({ x: 640, y: 360, w: 128, h: 72 }, 1280, 720, pic)).toEqual({
      x: 320,
      y: 240,
      w: 64,
      h: 36,
    });
  });

  it("highlights people", () => {
    expect(boxColor("person")).not.toEqual(boxColor("chair"));
  });
});

class FakePeer {
  iceGatheringState: RTCIceGatheringState = "complete";
  connectionState: RTCPeerConnectionState = "new";
  localDescription: { sdp: string } | null = null;
  remote: RTCSessionDescriptionInit | null = null;
  closed = false;
  ontrack: ((ev: { streams: MediaStream[]; track: MediaStreamTrack }) => void) | null = null;
  onconnectionstatechange: (() => void) | null = null;
  transceivers: string[] = [];
  addTransceiver(kind: string) {
    this.transceivers.push(kind);
  }
  createOffer() {
    return Promise.resolve({ type: "offer", sdp: "v=0 offer" });
  }
  setLocalDescription(d: { sdp: string }) {
    this.localDescription = d;
    return Promise.resolve();
  }
  setRemoteDescription(d: RTCSessionDescriptionInit) {
    this.remote = d;
    return Promise.resolve();
  }
  addEventListener() {}
  removeEventListener() {}
  close() {
    this.closed = true;
  }
}

describe("WHEP client", () => {
  it("posts the offer, applies the answer and deletes the session on close", async () => {
    const peer = new FakePeer();
    const fetchImpl = vi.fn((_url: string, init?: RequestInit) => {
      if (init?.method === "DELETE") return Promise.resolve(new Response(null, { status: 200 }));
      return Promise.resolve(
        new Response("v=0 answer", {
          status: 201,
          headers: { Location: "/agv_01_front/whep/abc" },
        }),
      );
    });
    const session = await startWhep("http://10.0.0.7:8889/agv_01_front/whep", {
      onTrack: () => undefined,
      fetchImpl: fetchImpl as unknown as typeof fetch,
      createPeer: () => peer as unknown as RTCPeerConnection,
    });
    expect(peer.transceivers).toEqual(["video"]);
    const first = fetchImpl.mock.calls[0];
    expect(first?.[0]).toBe("http://10.0.0.7:8889/agv_01_front/whep");
    expect(first?.[1]?.headers).toEqual({ "Content-Type": "application/sdp" });
    expect(first?.[1]?.body).toBe("v=0 offer");
    expect(peer.remote).toEqual({ type: "answer", sdp: "v=0 answer" });
    session.close();
    expect(peer.closed).toBe(true);
    expect(fetchImpl.mock.calls[1]?.[0]).toBe("http://10.0.0.7:8889/agv_01_front/whep/abc");
  });

  it("reports a refusal and closes the peer", async () => {
    const peer = new FakePeer();
    const fetchImpl = vi.fn(() => Promise.resolve(new Response("stream not found", { status: 404 })));
    await expect(
      startWhep("http://x:8889/p/whep", {
        onTrack: () => undefined,
        fetchImpl,
        createPeer: () => peer as unknown as RTCPeerConnection,
      }),
    ).rejects.toThrow("video server refused (404): stream not found");
    expect(peer.closed).toBe(true);
  });
});

describe("WHEP retry while the stream starts", () => {
  it("retries on 404 until the stream is published", async () => {
    let calls = 0;
    const fetchImpl = vi.fn(() => {
      calls++;
      return Promise.resolve(
        calls < 3 ? new Response("no one is publishing", { status: 404 }) : new Response("v=0 answer", { status: 201 }),
      );
    });
    const session = await startWhepWhenReady(
      "http://x:8889/p/whep",
      {
        onTrack: () => undefined,
        fetchImpl,
        createPeer: () => new FakePeer() as unknown as RTCPeerConnection,
      },
      5,
      1,
    );
    expect(calls).toBe(3);
    session.close();
  });

  it("gives up with a clear message, and does not retry other errors", async () => {
    const notFound = vi.fn(() => Promise.resolve(new Response("", { status: 404 })));
    const opts = {
      onTrack: () => undefined,
      createPeer: () => new FakePeer() as unknown as RTCPeerConnection,
    };
    await expect(startWhepWhenReady("http://x/p", { ...opts, fetchImpl: notFound }, 3, 1)).rejects.toBeInstanceOf(
      WhepNotReady,
    );
    expect(notFound).toHaveBeenCalledTimes(3);
    const forbidden = vi.fn(() => Promise.resolve(new Response("", { status: 400 })));
    await expect(startWhepWhenReady("http://x/p", { ...opts, fetchImpl: forbidden }, 3, 1)).rejects.toThrow("(400)");
    expect(forbidden).toHaveBeenCalledTimes(1);
  });
});
