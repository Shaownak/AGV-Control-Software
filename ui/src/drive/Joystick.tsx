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
      className={cn("relative touch-none select-none rounded-full border-2 border-border bg-panel-2", knob && "border-st-running", className)}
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
        className={cn("absolute left-1/2 top-1/2 h-12 w-12 rounded-full border-2 shadow-md", knob ? "border-st-running bg-st-running/40" : "border-border bg-panel")}
        style={{ transform: `translate(calc(-50% + ${knob?.x ?? 0}px), calc(-50% + ${knob?.y ?? 0}px))` }}
      />
    </div>
  );
}
