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

export default function PfdElView() {
  return <PfdElApp />;
}
