import * as SliderPrimitive from "@radix-ui/react-slider";

import { cn } from "../lib/utils";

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
      className={cn("relative flex h-10 w-full touch-none select-none items-center", className)}
      value={[value]}
      min={min}
      max={max}
      step={step}
      disabled={disabled}
      onValueChange={([v]) => v !== undefined && onChange(v)}
      onValueCommit={([v]) => v !== undefined && onCommit?.(v)}
      aria-label={label}
    >
      <SliderPrimitive.Track className="relative h-1.5 grow overflow-hidden rounded-full bg-panel-2 shadow-[inset_0_0_0_1px_var(--fcs-border)]">
        <SliderPrimitive.Range className="absolute h-full rounded-full bg-gradient-to-r from-accent-2 to-accent" />
      </SliderPrimitive.Track>
      <SliderPrimitive.Thumb
        aria-label={label}
        className="block h-6 w-6 rounded-full border-2 border-accent bg-white shadow-[0_0_0_4px_var(--fcs-accent-glow)] transition-transform hover:scale-110 focus:outline-none data-[disabled]:opacity-50"
      />
    </SliderPrimitive.Root>
  );
}
