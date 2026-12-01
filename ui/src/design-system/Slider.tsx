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
      <SliderPrimitive.Track className="relative h-1 grow overflow-hidden rounded-full bg-fg/[0.12]">
        <SliderPrimitive.Range className="absolute h-full rounded-full bg-accent" />
      </SliderPrimitive.Track>
      <SliderPrimitive.Thumb
        aria-label={label}
        className="block h-5 w-5 rounded-full border-2 border-accent bg-[var(--fcs-surface-3)] shadow-[0_1px_3px_rgb(0_0_0/0.35)] transition-transform hover:scale-105 data-[disabled]:opacity-50"
      />
    </SliderPrimitive.Root>
  );
}
