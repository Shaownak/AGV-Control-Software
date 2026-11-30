import { useEffect } from "react";

import { applyAccent } from "../design-system/tokens";
import { usePrefs } from "../prefs";
import { useUi } from "../store";

/** Applies theme, accent and the in-app reduce-motion setting to <html> (one place for the whole app). */
export function useAppearance(): void {
  const theme = useUi((s) => s.theme);
  const accent = usePrefs((s) => s.accent);
  const reduce = usePrefs((s) => s.reduceMotion);
  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", theme === "dark");
    applyAccent(accent, theme, root);
  }, [theme, accent]);
  useEffect(() => {
    document.documentElement.classList.toggle("reduce-motion", reduce);
  }, [reduce]);
}
