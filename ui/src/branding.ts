// White-label branding: one file per client. Product name, wordmark, logo and accent come from here, so a rebrand is
// this file plus the assets in src/assets/brand/ (no code changes elsewhere). The default is an original placeholder
// mark ("Fleet Control Station"); it is not any real company's logo or colours.
import logoUrl from "./assets/brand/logo-mark.svg";

export interface AccentDef {
  /** Accent on dark surfaces (fills, glow, text). */
  dark: string;
  /** Accent on light surfaces: a darker shade so text in it stays >= 4.5:1. */
  light: string;
  /** Secondary accent (gradients, secondary highlights). */
  secondary: string;
  label: string;
}

export interface Branding {
  productName: string;
  /** Short name for the title bar and splash. */
  shortName: string;
  /** Splash wordmark lines (first line large, second the tagline). */
  wordmark: { title: string; tagline: string };
  /** Logo mark (square SVG, works on dark and light). */
  logoUrl: string;
  /** Default accent id (one of `accents`); users may pick another in Settings > Appearance unless locked. */
  defaultAccent: string;
  /** Lock the accent to the brand colour (hides the picker). */
  lockAccent: boolean;
  accents: Record<string, AccentDef>;
  /** Shown in the title bar next to the product name. */
  siteName: string;
  vendor: string;
}

export const BRANDING: Branding = {
  productName: "Fleet Control Station",
  shortName: "FCS",
  wordmark: { title: "Fleet Control Station", tagline: "Autonomous fleet operations" },
  logoUrl,
  defaultAccent: "cyan",
  lockAccent: false,
  accents: {
    cyan: { dark: "#22d3ee", light: "#0b7f98", secondary: "#7c8cff", label: "Electric cyan" },
    teal: { dark: "#2dd4bf", light: "#0f766e", secondary: "#7c8cff", label: "Teal" },
    indigo: { dark: "#8b9bff", light: "#4f46e5", secondary: "#22d3ee", label: "Violet blue" },
    magenta: { dark: "#e879f9", light: "#a21caf", secondary: "#7c8cff", label: "Magenta" },
  },
  siteName: "Main hall",
  vendor: "",
};
