import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { LibProvider, ToastProvider, TooltipProvider } from "@lib/react";
import "@lib/core/styles.css";
import "./app.css";
import { httpApi, type Api } from "./api";
import { StoreProvider } from "./store";
import { TidyProvider } from "./tidy/store";
import { SpaceProvider } from "./space/store";
import { App } from "./App";

async function pickApi(): Promise<Api> {
  // Statically false in production builds, so the mock module is dropped entirely.
  if (import.meta.env.MODE === "preview") {
    const { mockApi } = await import("./preview/mockApi");
    return mockApi;
  }
  return httpApi;
}

void pickApi().then((api) => {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <LibProvider reducedMotion="user">
        <TooltipProvider>
          <ToastProvider>
            <StoreProvider api={api}>
              <TidyProvider api={api}>
                <SpaceProvider api={api}>
                  <App api={api} />
                </SpaceProvider>
              </TidyProvider>
            </StoreProvider>
          </ToastProvider>
        </TooltipProvider>
      </LibProvider>
    </StrictMode>,
  );
});
