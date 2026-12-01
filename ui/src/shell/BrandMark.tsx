// The product mark. The default placeholder is drawn inline in the current text colour, so it is crisp and correct on
// matte black and on white; a client logo (BRANDING.useLogoFile) is shown from its file as supplied.
import { BRANDING } from "../branding";
import { cn } from "../lib/utils";

export function BrandMark({ className }: { className?: string }) {
  if (BRANDING.useLogoFile) return <img src={BRANDING.logoUrl} alt="" className={className} draggable={false} />;
  return (
    <svg viewBox="0 0 64 64" fill="none" className={cn("text-fg", className)} aria-hidden>
      <path d="M32 5 55 18.5v27L32 59 9 45.5v-27Z" stroke="currentColor" strokeWidth="3.5" strokeLinejoin="round" />
      <path d="m26 25 11 7-11 7" stroke="currentColor" strokeWidth="4.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
