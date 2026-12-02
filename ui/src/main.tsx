// Fonts are bundled (OFL): Geist for the UI, Geist Mono for numbers, telemetry and ids. The app works offline.
import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "./index.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import { appReady } from "./native";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 2000, retry: 1, refetchOnWindowFocus: false } },
});

const root = document.getElementById("root");
if (!root) throw new Error("#root missing");

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);

// The desktop window starts hidden; show it once the first frame (splash or login) has painted.
requestAnimationFrame(() => requestAnimationFrame(() => void appReady()));
