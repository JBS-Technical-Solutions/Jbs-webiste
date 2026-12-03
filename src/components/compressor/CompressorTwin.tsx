"use client";

type Props = { className?: string };

/** Embeds the compressor twin UI (same Pulse shell as the standalone model). */
export default function CompressorTwin({ className = "" }: Props) {
  return (
    <div className={`relative min-h-[calc(100svh-3.5rem)] ${className}`}>
      <iframe
        title="Compressor failure detection model"
        src="/compressor-sim/index.html"
        className="absolute inset-0 h-full w-full border-0"
      />
    </div>
  );
}
