"use client";

import dynamic from "next/dynamic";

function LoadingApp() {
  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-4 bg-soft text-muted">
      <span className="h-10 w-10 animate-spin rounded-full border-2 border-line border-t-accent" />
      <p className="text-xs font-semibold uppercase tracking-[0.25em]">Loading workflow</p>
    </div>
  );
}

const PfdElApp = dynamic(() => import("@/components/workflow/PfdElApp"), {
  ssr: false,
  loading: LoadingApp,
});

/** Live Streamlit PFD→EL app. Set at build time, e.g. https://host:8501 or /apps/pfd-el/ */
const LIVE_APP_URL = process.env.NEXT_PUBLIC_PFD_EL_URL?.trim() || "";

export default function PfdElView() {
  if (LIVE_APP_URL) {
    return (
      <div className="relative min-h-svh bg-soft">
        <iframe
          title="PFD to Equipment List"
          src={LIVE_APP_URL}
          className="block h-[100dvh] w-full border-0 bg-soft"
          allow="clipboard-read; clipboard-write"
          referrerPolicy="no-referrer-when-downgrade"
        />
      </div>
    );
  }

  // Fallback demo UI when live Streamlit URL is not configured
  return <PfdElApp />;
}
