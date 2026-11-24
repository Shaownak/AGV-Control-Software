import * as SliderPrimitive from "@radix-ui/react-slider";

import { cn } from "../../lib/utils";

interface SliderProps {
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (v: number) => void;
  onCommit?: (v: number) => void;
  label: string;
  className?: string;
  disabled?: boolean;
}

export function Slider({ value, min, max, step, onChange, onCommit, label, className, disabled }: SliderProps) {
  return (
    <SliderPrimitive.Root
      className={cn("relative flex h-8 w-full touch-none select-none items-center", className)}
      value={[value]}
      min={min}
      max={max}
      step={step}
      disabled={disabled}
      onValueChange={([v]) => v !== undefined && onChange(v)}
      onValueCommit={([v]) => v !== undefined && onCommit?.(v)}
      aria-label={label}
    >
      <SliderPrimitive.Track className="relative h-2 grow rounded-full bg-panel-2">
        <SliderPrimitive.Range className="absolute h-full rounded-full bg-st-idle" />
      </SliderPrimitive.Track>
      <SliderPrimitive.Thumb
        aria-label={label}
        className="block h-6 w-6 rounded-full border-2 border-st-idle bg-panel focus:outline-none focus-visible:ring-2 focus-visible:ring-st-idle"
      />
    </SliderPrimitive.Root>
  );
}
