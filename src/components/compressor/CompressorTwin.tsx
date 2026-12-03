"use client";

type Props = {
  className?: string;
  /** Fill a fixed parent instead of sizing to the viewport (Predictive Maintenance embed). */
  embedded?: boolean;
};

/** Same working compressor UI as /digital-twins/compressor. */
export default function CompressorTwin({ className = "", embedded = false }: Props) {
  return (
    <div
      className={`relative ${embedded ? "h-full min-h-0" : "min-h-[calc(100svh-3.5rem)]"} ${className}`}
    >
      <iframe
        title="Compressor failure detection model"
        src="/compressor-sim/index.html"
        className="absolute inset-0 h-full w-full border-0"
      />
    </div>
  );
}
