import { useRef, useState, type PointerEvent } from "react";

import { cn } from "../lib/utils";
import { stickToInput } from "./teleopMath";

interface JoystickProps {
  /** Called with the current input while held, and with null on release (release = dead-man off). */
  onChange: (v: { forward: number; left: number } | null) => void;
  axis?: "both" | "x";
  size?: number;
  label: string;
  className?: string;
}

/** Virtual joystick: holding it is the dead-man; letting go stops the AGV. */
export function Joystick({ onChange, axis = "both", size = 200, label, className }: JoystickProps) {
  const base = useRef<HTMLDivElement>(null);
  const [knob, setKnob] = useState<{ x: number; y: number } | null>(null);
  const radius = size / 2 - 24;

  const update = (e: PointerEvent<HTMLDivElement>) => {
    const rect = base.current?.getBoundingClientRect();
    if (!rect) return;
    let dx = e.clientX - (rect.left + rect.width / 2);
    let dy = axis === "x" ? 0 : e.clientY - (rect.top + rect.height / 2);
    const mag = Math.hypot(dx, dy);
    if (mag > radius) {
      dx = (dx / mag) * radius;
      dy = (dy / mag) * radius;
    }
    setKnob({ x: dx, y: dy });
    onChange(stickToInput(dx, dy, radius));
  };
  const release = () => {
    setKnob(null);
    onChange(null);
  };

  return (
    <div
      ref={base}
      role="slider"
      aria-label={label}
      aria-valuenow={knob ? Math.round((-knob.y / radius) * 100) : 0}
      tabIndex={0}
      className={cn(
        "relative touch-none select-none rounded-full border border-white/15 bg-black/35 shadow-[inset_0_0_30px_rgb(0_0_0/0.5)] backdrop-blur-md transition-[border-color,box-shadow] duration-150",
        knob && "border-[#22c55e]/80 shadow-[inset_0_0_30px_rgb(0_0_0/0.5),0_0_28px_-4px_rgb(34_197_94/0.7)]",
        className,
      )}
      style={{ width: size, height: axis === "x" ? size / 2.5 : size, borderRadius: axis === "x" ? size : undefined }}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        update(e);
      }}
      onPointerMove={(e) => knob && update(e)}
      onPointerUp={release}
      onPointerCancel={release}
      onLostPointerCapture={release}
    >
      <div
        className={cn(
          "absolute left-1/2 top-1/2 h-14 w-14 rounded-full border-2 shadow-[0_6px_18px_rgb(0_0_0/0.5)]",
          knob ? "border-[#22c55e] bg-[radial-gradient(circle_at_35%_35%,#4ade80,#15803d)]" : "border-white/30 bg-[radial-gradient(circle_at_35%_35%,#475569,#1e293b)]",
        )}
        style={{ transform: `translate(calc(-50% + ${knob?.x ?? 0}px), calc(-50% + ${knob?.y ?? 0}px))` }}
      />
      {/* crosshair guides */}
      <span className="pointer-events-none absolute left-1/2 top-3 bottom-3 w-px -translate-x-1/2 bg-white/10" aria-hidden style={axis === "x" ? { display: "none" } : undefined} />
      <span className="pointer-events-none absolute left-3 right-3 top-1/2 h-px -translate-y-1/2 bg-white/10" aria-hidden />
    </div>
  );
}
