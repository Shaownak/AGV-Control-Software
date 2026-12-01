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
  /** Logo mark (square SVG). */
  logoUrl: string;
  /** Show logoUrl as supplied (client logo). False = the built-in monochrome placeholder mark, drawn in the text
   * colour so it suits both themes. */
  useLogoFile: boolean;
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
  useLogoFile: false,
  defaultAccent: "graphite",
  lockAccent: false,
  accents: {
    graphite: { dark: "#f2f2f2", light: "#111111", secondary: "#f2f2f2", label: "Graphite (monochrome)" },
    blue: { dark: "#6aa6ff", light: "#1d4ed8", secondary: "#6aa6ff", label: "Signal blue" },
    teal: { dark: "#3cc9b0", light: "#0f766e", secondary: "#3cc9b0", label: "Teal" },
    copper: { dark: "#d6a26b", light: "#9a5b1e", secondary: "#d6a26b", label: "Copper" },
  },
  siteName: "Main hall",
  vendor: "",
};
