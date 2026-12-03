"use client";

/** Realistic process schematic used on Predictive Maintenance (same language as the live sim). */
export default function CompressorSimPreview() {
  return (
    <div className="flex h-full min-h-[320px] flex-col justify-center bg-[#0b1118] px-4 py-8 sm:px-6 lg:min-h-[420px] lg:px-8">
      <div className="mb-4 flex items-center justify-between gap-3">
        <p className="text-[11px] font-semibold uppercase tracking-[0.25em] text-white/45">
          Failure detection model
        </p>
        <span className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/5 px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.18em] text-[#ff8a3d]">
          <span className="relative flex h-1.5 w-1.5">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#ff8a3d] opacity-60" />
            <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-[#ff8a3d]" />
          </span>
          Live schematic
        </span>
      </div>

      <div className="grid gap-4 sm:grid-cols-[minmax(0,0.9fr)_minmax(0,1.6fr)_minmax(0,0.9fr)] sm:items-center">
        <div className="space-y-2 rounded-2xl border border-white/10 bg-white/[0.03] p-3">
          <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-[#3ecfcf]">Suction</p>
          <Metric label="Speed" value="5,500" unit="rpm" />
          <Metric label="Temp" value="80.0" unit="°F" accent="#3ecfcf" />
          <Metric label="Pressure" value="214.7" unit="psia" />
          <Metric label="STD flow" value="48.20" unit="MMSCFD" />
        </div>

        <figure className="overflow-hidden rounded-2xl border border-white/10 bg-[#101821] p-2">
          <svg viewBox="0 0 720 260" role="img" aria-label="Centrifugal compressor process schematic" className="h-auto w-full">
            <defs>
              <linearGradient id="pdm-cx-shell" x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" stopColor="#2a3a4d" />
                <stop offset="0.5" stopColor="#16212e" />
                <stop offset="1" stopColor="#2a3a4d" />
              </linearGradient>
              <linearGradient id="pdm-cx-flow" gradientUnits="userSpaceOnUse" x1="40" y1="0" x2="620" y2="0">
                <stop offset="0" stopColor="#3ecfcf" />
                <stop offset="1" stopColor="#ff8a3d" />
              </linearGradient>
              <radialGradient id="pdm-cx-eye" cx="50%" cy="50%" r="50%">
                <stop offset="0" stopColor="#0b1118" />
                <stop offset="1" stopColor="#1b2837" />
              </radialGradient>
            </defs>

            <rect x="170" y="208" width="360" height="14" rx="3" fill="rgba(154,172,192,0.28)" stroke="rgba(232,238,246,0.22)" />
            <rect x="210" y="198" width="28" height="18" rx="2" fill="rgba(154,172,192,0.28)" stroke="rgba(232,238,246,0.22)" />
            <rect x="460" y="198" width="28" height="18" rx="2" fill="rgba(154,172,192,0.28)" stroke="rgba(232,238,246,0.22)" />

            <path d="M28 130 H150" fill="none" stroke="#3ecfcf" strokeWidth="3" strokeLinecap="round" />
            <path d="M28 118 H70 V142 H28" fill="rgba(27,40,55,0.95)" stroke="rgba(232,238,246,0.4)" strokeWidth="1.5" />
            <text x="48" y="108" textAnchor="middle" fill="#3ecfcf" fontSize="12" fontWeight="600">
              Suction
            </text>
            <text x="48" y="162" textAnchor="middle" fill="rgba(154,172,192,0.85)" fontSize="11">
              gas in
            </text>

            <ellipse cx="310" cy="130" rx="118" ry="78" fill="url(#pdm-cx-shell)" stroke="rgba(232,238,246,0.28)" strokeWidth="1.5" />
            <ellipse cx="310" cy="130" rx="96" ry="58" fill="rgba(11,17,24,0.55)" stroke="rgba(232,238,246,0.22)" strokeWidth="1.25" />

            <circle cx="310" cy="130" r="46" fill="url(#pdm-cx-eye)" stroke="rgba(255,138,61,0.55)" strokeWidth="1.5" />
            <g fill="rgba(255,138,61,0.28)" stroke="#ff8a3d" strokeWidth="1.2" strokeLinejoin="round">
              <path d="M310 130 L310 88 L332 96 Z" />
              <path d="M310 130 L346 112 L348 136 Z" />
              <path d="M310 130 L338 158 L316 168 Z" />
              <path d="M310 130 L292 168 L274 150 Z" />
              <path d="M310 130 L268 136 L274 110 Z" />
              <path d="M310 130 L286 96 L308 88 Z" />
            </g>
            <circle cx="310" cy="130" r="14" fill="#0b1118" stroke="rgba(232,238,246,0.45)" strokeWidth="1.5" />
            <text x="310" y="186" textAnchor="middle" fill="rgba(154,172,192,0.85)" fontSize="11">
              impeller
            </text>

            <circle cx="310" cy="130" r="62" fill="none" stroke="rgba(62,207,207,0.35)" strokeWidth="1.25" strokeDasharray="3 4" />
            <text x="392" y="118" fill="rgba(154,172,192,0.85)" fontSize="11">
              diffuser
            </text>

            <line x1="404" y1="130" x2="560" y2="130" stroke="rgba(232,238,246,0.55)" strokeWidth="4" strokeLinecap="round" />
            <rect x="404" y="118" width="36" height="24" rx="4" fill="rgba(240,199,94,0.16)" stroke="#f0c75e" strokeWidth="1.4" />
            <text x="422" y="108" textAnchor="middle" fill="rgba(154,172,192,0.85)" fontSize="11">
              seal
            </text>
            <rect x="500" y="112" width="70" height="36" rx="8" fill="rgba(27,40,55,0.95)" stroke="rgba(232,238,246,0.35)" strokeWidth="1.5" />
            <text x="535" y="134" textAnchor="middle" fill="rgba(154,172,192,0.85)" fontSize="11">
              drive
            </text>

            <path d="M310 52 V28" fill="none" stroke="#ff8a3d" strokeWidth="3" strokeLinecap="round" />
            <path d="M292 28 H328 V12 H292 Z" fill="rgba(27,40,55,0.95)" stroke="#ff8a3d" strokeWidth="1.5" />
            <text x="360" y="24" fill="#ff8a3d" fontSize="12" fontWeight="600">
              Discharge
            </text>
            <text x="360" y="40" fill="rgba(154,172,192,0.85)" fontSize="11">
              gas out
            </text>

            <path d="M70 130 H214" fill="none" stroke="url(#pdm-cx-flow)" strokeWidth="2.5" strokeLinecap="round" />
            <path d="M214 130 A96 58 0 0 0 310 72" fill="none" stroke="url(#pdm-cx-flow)" strokeWidth="2.5" strokeLinecap="round" />
            <path d="M310 72 V36" fill="none" stroke="#ff8a3d" strokeWidth="2.5" strokeLinecap="round" />
            <path
              d="M70 130 H214 M214 130 A96 58 0 0 0 310 72 V36"
              fill="none"
              stroke="rgba(255,255,255,0.35)"
              strokeWidth="1.5"
              strokeDasharray="4 10"
            />

            <line x1="180" y1="130" x2="180" y2="78" stroke="rgba(232,238,246,0.35)" strokeWidth="1.2" strokeDasharray="2 3" />
            <circle cx="180" cy="78" r="3.2" fill="#3ecfcf" />
            <text x="180" y="68" textAnchor="middle" fill="#3ecfcf" fontSize="12" fontWeight="600">
              80°F
            </text>
            <circle cx="310" cy="48" r="3.2" fill="#ff8a3d" />
            <text x="310" y="42" textAnchor="middle" fill="#ff8a3d" fontSize="12" fontWeight="600">
              168°F
            </text>
          </svg>
        </figure>

        <div className="space-y-2 rounded-2xl border border-white/10 bg-white/[0.03] p-3">
          <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-[#ff8a3d]">Discharge</p>
          <Metric label="Power" value="1,842" unit="hp" />
          <Metric label="Temp" value="168.0" unit="°F" accent="#ff8a3d" />
          <Metric label="Pressure" value="812.4" unit="psia" />
          <Metric label="Efficiency" value="78.40" unit="%" />
        </div>
      </div>
    </div>
  );
}

function Metric({ label, value, unit, accent }: { label: string; value: string; unit: string; accent?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-2 border-b border-white/5 pb-1.5 last:border-0 last:pb-0">
      <span className="text-[11px] text-white/45">{label}</span>
      <strong className="font-mono text-[13px] font-semibold tracking-tight" style={accent ? { color: accent } : { color: "#e8eef6" }}>
        {value}
        <em className="ml-1 text-[10px] font-medium not-italic text-white/40">{unit}</em>
      </strong>
    </div>
  );
}
