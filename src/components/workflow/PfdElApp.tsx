"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "motion/react";
import Logo from "@/components/Logo";
import PfdDiagram from "@/components/workflow/PfdDiagram";
import { easeInOut, easeOut } from "@/components/motion/easing";
import demo from "@/components/workflow/demo-equipment.json";

type EquipRow = {
  Tag: string;
  Type: string;
  Description: string;
  Capacity: string | number | null;
  Duty_kW: string | number | null;
  dP_bar: string | number | null;
  OpP_barg: string | number | null;
  OpT_C: string | number | null;
  DesP_barg: string | number | null;
  DesT_C: string | number | null;
  Motor_kW: string | number | null;
};

type ResultState = {
  job: string;
  page_count: number;
  node_count: number;
  rows: EquipRow[];
  sourceName: string;
  excelHref: string;
  excelName: string;
};

type GenerateApiResponse = {
  job?: string;
  job_id?: string;
  status?: string;
  source_name?: string;
  page_count?: number;
  node_count?: number;
  rows?: EquipRow[];
  excel_filename?: string;
  excel_base64?: string;
  excel_sheets?: string[];
  design_rows_filled?: number;
  has_system_purpose?: boolean;
  warning?: string | null;
  phase?: string;
  detail?: string | { msg?: string }[];
};

function formatApiDetail(detail: GenerateApiResponse["detail"]): string {
  if (!detail) return "Generate failed";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (typeof d === "string" ? d : d.msg || JSON.stringify(d)))
      .join("; ");
  }
  return String(detail);
}

const STEPS = [
  { n: "01", title: "Upload", text: "Drop your PFD PDF — multi-page drawings supported." },
  { n: "02", title: "Extract", text: "A Cursor agent reads tags and stream diamonds. The Excel is built from that JSON." },
  { n: "03", title: "Download", text: "Preview the table, then take the Excel sheet." },
] as const;

const TABLE_COLS: { key: keyof EquipRow; label: string; narrow?: boolean }[] = [
  { key: "Tag", label: "Tag", narrow: true },
  { key: "Type", label: "Type" },
  { key: "Description", label: "Description" },
  { key: "Capacity", label: "Capacity" },
  { key: "Duty_kW", label: "Duty (kW)", narrow: true },
  { key: "OpP_barg", label: "Op P" },
  { key: "OpT_C", label: "Op T" },
  { key: "DesP_barg", label: "Des P", narrow: true },
  { key: "DesT_C", label: "Des T", narrow: true },
];

function fmt(v: string | number | null | undefined) {
  if (v == null || v === "") return "—";
  return String(v);
}

/** Multipage OCR can run well past an hour; keep polling while the server job lives. */
const JOB_POLL_MS = 5_000;
const JOB_POLL_LIMIT_MS = 3 * 60 * 60 * 1000; // 3 hours

async function pollJob(
  jobId: string,
  onPhase: (message: string) => void,
): Promise<GenerateApiResponse> {
  const started = Date.now();
  while (Date.now() - started < JOB_POLL_LIMIT_MS) {
    await new Promise((resolve) => setTimeout(resolve, JOB_POLL_MS));
    const mins = Math.max(1, Math.round((Date.now() - started) / 60000));
    const res = await fetch(`/api/pfd-el/jobs/${jobId}`, { cache: "no-store" });
    const data = (await res.json().catch(() => ({}))) as GenerateApiResponse;
    onPhase(
      data.phase
        ? `${data.phase} (${mins} min — keep this tab open.)`
        : `Reading the PFD (${mins} min). Keep this tab open.`,
    );
    if (!res.ok) {
      throw new Error(formatApiDetail(data.detail) || `Generate failed (${res.status})`);
    }
    if (data.status === "error") {
      throw new Error(formatApiDetail(data.detail) || "PFD extract failed");
    }
    if (data.status === "done") return data;
  }
  throw new Error(
    "PFD extract is still running after 3 hours. The server job may still finish — refresh later or retry with fewer pages.",
  );
}

function excelHrefFromBase64(b64: string) {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  const blob = new Blob([bytes], {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  });
  return URL.createObjectURL(blob);
}

export default function PfdElApp({ className = "" }: { className?: string }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const excelUrlRef = useRef<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [jobName, setJobName] = useState("my-pfd");
  /** agent = Cursor agent; ocr = programmatic OCR pipeline */
  const [interpretation, setInterpretation] = useState<"agent" | "ocr">("agent");
  const [dragOver, setDragOver] = useState(false);
  const [running, setRunning] = useState(false);
  const [phase, setPhase] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ResultState | null>(null);

  const filled = useMemo(() => {
    if (!result) return 0;
    return result.rows.filter((r) => r.OpP_barg != null || r.OpT_C != null).length;
  }, [result]);

  const clearExcelUrl = useCallback(() => {
    if (excelUrlRef.current) {
      URL.revokeObjectURL(excelUrlRef.current);
      excelUrlRef.current = null;
    }
  }, []);

  const onPick = useCallback((f: File | null) => {
    setError(null);
    if (!f) {
      setFile(null);
      return;
    }
    if (f.type !== "application/pdf" && !f.name.toLowerCase().endsWith(".pdf")) {
      setError("Please upload a PFD PDF.");
      setFile(null);
      return;
    }
    setFile(f);
    const stem = f.name.replace(/\.pdf$/i, "");
    setJobName((prev) => (prev === "my-pfd" || !prev ? stem.slice(0, 48) : prev));
  }, []);

  const generate = async () => {
    if (!file) {
      setError("Upload a PFD PDF first — or load the sample below.");
      return;
    }

    setRunning(true);
    setError(null);
    setResult(null);
    clearExcelUrl();
    setPhase("Uploading PDF and running extract…");

    try {
      const body = new FormData();
      body.append("file", file);
      body.append("job_name", jobName.trim() || file.name.replace(/\.pdf$/i, "") || "my-pfd");
      body.append("extractor", interpretation);

      const res = await fetch("/api/pfd-el/generate", {
        method: "POST",
        body,
      });
      let data = (await res.json().catch(() => ({}))) as GenerateApiResponse;
      if (!res.ok) {
        throw new Error(formatApiDetail(data.detail) || `Generate failed (${res.status})`);
      }
      if (data.job_id && data.status === "running" && !data.excel_base64) {
        data = await pollJob(data.job_id, setPhase);
      }
      if (!data.excel_base64) {
        throw new Error(
          formatApiDetail(data.detail) || "No Excel sheet returned from the pipeline."
        );
      }

      setPhase("Building download…");
      const excelHref = excelHrefFromBase64(data.excel_base64);
      excelUrlRef.current = excelHref;
      setResult({
        job: data.job || jobName.trim() || "my-pfd",
        page_count: data.page_count || 1,
        node_count: data.node_count || 0,
        rows: data.rows || [],
        sourceName: data.source_name || file.name,
        excelHref,
        excelName: data.excel_filename || `${data.job || "equipment"}_Equipment_List.xlsx`,
      });
      const notes: string[] = [];
      if (data.warning) notes.push(data.warning);
      if (data.has_system_purpose === false) {
        notes.push("System Purpose sheet missing from Excel.");
      }
      if (typeof data.design_rows_filled === "number" && data.design_rows_filled === 0) {
        notes.push("Design parameters (Cap/Duty/Op) are blank for this drawing.");
      }
      if (notes.length) setError(notes.join(" "));
      setPhase(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setPhase(null);
    } finally {
      setRunning(false);
    }
  };

  const loadSample = async () => {
    setFile(null);
    setJobName(demo.job);
    setRunning(true);
    setError(null);
    setResult(null);
    clearExcelUrl();
    setPhase("Loading sample result…");
    try {
      setResult({
        job: demo.job,
        page_count: demo.page_count,
        node_count: demo.node_count,
        rows: demo.rows as EquipRow[],
        sourceName: "Sample PFD (Area 300 condensation)",
        // cache-bust so browsers don't keep a broken/empty prior download
        excelHref: `/pfd-el/PFD-2_Equipment_List.xlsx?v=${Date.now()}`,
        excelName: "Sample_PFD_Equipment_List.xlsx",
      });
      setPhase(null);
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className={`relative min-h-svh overflow-hidden bg-soft text-ink ${className}`}>
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            "radial-gradient(ellipse 70% 45% at 8% -5%, rgba(244,122,0,0.16), transparent 55%), radial-gradient(ellipse 50% 40% at 95% 10%, rgba(253,210,168,0.35), transparent 50%), linear-gradient(180deg, #f8f2eb 0%, #fcf9f6 45%, #ffffff 100%)",
        }}
      />
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 opacity-[0.35]"
        style={{
          backgroundImage:
            "linear-gradient(rgba(29,22,18,0.035) 1px, transparent 1px), linear-gradient(90deg, rgba(29,22,18,0.035) 1px, transparent 1px)",
          backgroundSize: "56px 56px",
          maskImage: "radial-gradient(ellipse at center, black 15%, transparent 72%)",
        }}
      />

      <div className="relative z-10 mx-auto flex w-full max-w-6xl flex-col px-5 pb-16 pt-6 sm:px-8 lg:px-10">
        <header className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 border-b border-line/80 pb-5">
          <Link
            href="/engineering-workflow"
            className="justify-self-start text-[11px] font-semibold uppercase tracking-[0.2em] text-muted transition-colors hover:text-accent"
          >
            ← Workflow
          </Link>
          <div className="justify-self-center">
            <Logo />
          </div>
          <Link
            href="/contact"
            className="justify-self-end rounded-full bg-accent px-5 py-2.5 text-[11px] font-semibold uppercase tracking-[0.18em] text-white transition-colors hover:bg-accent-deep"
          >
            Contact us
          </Link>
        </header>

        <section className="mt-12 grid items-center gap-10 lg:mt-16 lg:grid-cols-[1.05fr_0.95fr] lg:gap-14">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.3em] text-accent-deep">
              Engineering workflow
            </p>
            <h1 className="mt-4 font-semibold uppercase leading-[0.92] tracking-[-0.035em] text-[clamp(2.4rem,6vw,4.5rem)]">
              From PFD to a{" "}
              <span className="text-accent">finished</span> sheet
            </h1>
            <p className="mt-6 max-w-xl text-base leading-relaxed text-muted sm:text-lg">
              Upload a process flow diagram. Equipment, stream diamonds, and HMB values are mirrored
              into a knowledge graph — then filled into an equipment list ready for engineer review.
            </p>
          </div>
          <motion.div
            className="rounded-3xl border border-line bg-paper/70 p-6 shadow-sm backdrop-blur sm:p-8"
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, ease: easeOut }}
          >
            <PfdDiagram label="PFD schematic" />
          </motion.div>
        </section>

        <section className="mt-12 grid gap-4 sm:grid-cols-3">
          {STEPS.map((step, i) => (
            <motion.div
              key={step.n}
              className="rounded-2xl border border-line bg-paper/80 p-5"
              initial={{ opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.5, delay: 0.15 + i * 0.08, ease: easeOut }}
            >
              <p className="font-mono text-[11px] text-accent">{step.n}</p>
              <h2 className="mt-2 text-lg font-semibold uppercase tracking-tight">{step.title}</h2>
              <p className="mt-2 text-sm leading-relaxed text-muted">{step.text}</p>
            </motion.div>
          ))}
        </section>

        <section className="mt-12 rounded-3xl border border-line bg-paper p-6 shadow-sm sm:p-8 lg:p-10">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <h2 className="text-[clamp(1.6rem,3vw,2.25rem)] font-semibold uppercase leading-none tracking-[-0.03em]">
                Generate your sheet
              </h2>
              <p className="mt-2 text-sm text-muted">One PDF in → equipment list Excel out.</p>
            </div>
          </div>

          <div className="mt-8 grid gap-6 lg:grid-cols-[1.2fr_0.8fr]">
            <div>
              <label className="text-[11px] font-semibold uppercase tracking-[0.2em] text-muted">
                PFD PDF
              </label>
              <div
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") inputRef.current?.click();
                }}
                onClick={() => inputRef.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOver(true);
                }}
                onDragLeave={() => setDragOver(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragOver(false);
                  onPick(e.dataTransfer.files?.[0] ?? null);
                }}
                className={`mt-3 flex min-h-[180px] cursor-pointer flex-col items-center justify-center rounded-2xl border border-dashed px-6 py-10 text-center transition-colors ${
                  dragOver
                    ? "border-accent bg-accent-soft/60"
                    : file
                      ? "border-accent/50 bg-accent-soft/30"
                      : "border-line bg-soft/60 hover:border-accent/40 hover:bg-accent-soft/20"
                }`}
              >
                <input
                  ref={inputRef}
                  type="file"
                  accept="application/pdf,.pdf"
                  className="hidden"
                  onChange={(e) => onPick(e.target.files?.[0] ?? null)}
                />
                <span className="flex h-12 w-12 items-center justify-center rounded-full bg-accent/10 text-accent">
                  <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
                    <path d="M12 16V7M8.5 10.5 12 7l3.5 3.5" strokeLinecap="round" strokeLinejoin="round" />
                    <path d="M5 17.5V19a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-1.5" strokeLinecap="round" />
                  </svg>
                </span>
                {file ? (
                  <>
                    <p className="mt-4 text-sm font-medium">{file.name}</p>
                    <p className="mt-1 text-xs text-muted">
                      {(file.size / (1024 * 1024)).toFixed(2)} MB · click to replace
                    </p>
                  </>
                ) : (
                  <>
                    <p className="mt-4 text-sm font-medium">Drop your PFD here</p>
                    <p className="mt-1 text-xs text-muted">or click to browse · PDF up to 200 MB</p>
                  </>
                )}
              </div>
            </div>

            <div className="flex flex-col">
              <label htmlFor="job-name" className="text-[11px] font-semibold uppercase tracking-[0.2em] text-muted">
                Job name
              </label>
              <input
                id="job-name"
                value={jobName}
                onChange={(e) => setJobName(e.target.value)}
                placeholder="e.g. fuel-gas-unit"
                className="mt-3 rounded-2xl border border-line bg-soft px-4 py-3.5 text-sm outline-none transition focus:border-accent"
              />
              <p className="mt-2 text-xs leading-relaxed text-muted">
                Used for the work folder and Excel file name.
              </p>

              <fieldset className="mt-5" disabled={running}>
                <legend className="text-[11px] font-semibold uppercase tracking-[0.2em] text-muted">
                  Interpretation method
                </legend>
                <div className="mt-3 grid gap-2">
                  <label
                    className={`flex cursor-pointer items-start gap-3 rounded-2xl border px-4 py-3 transition ${
                      interpretation === "agent"
                        ? "border-accent/60 bg-accent-soft/40"
                        : "border-line bg-soft/60 hover:border-accent/30"
                    }`}
                  >
                    <input
                      type="radio"
                      name="interpretation"
                      value="agent"
                      checked={interpretation === "agent"}
                      onChange={() => setInterpretation("agent")}
                      className="mt-1 accent-[var(--accent,#f47a00)]"
                    />
                    <span>
                      <span className="block text-sm font-medium text-ink">
                        Interpretation using Agent
                      </span>
                      <span className="mt-0.5 block text-xs leading-relaxed text-muted">
                        Cursor agent reads tags and stream diamonds on the drawing.
                      </span>
                    </span>
                  </label>
                  <label
                    className={`flex cursor-pointer items-start gap-3 rounded-2xl border px-4 py-3 transition ${
                      interpretation === "ocr"
                        ? "border-accent/60 bg-accent-soft/40"
                        : "border-line bg-soft/60 hover:border-accent/30"
                    }`}
                  >
                    <input
                      type="radio"
                      name="interpretation"
                      value="ocr"
                      checked={interpretation === "ocr"}
                      onChange={() => setInterpretation("ocr")}
                      className="mt-1 accent-[var(--accent,#f47a00)]"
                    />
                    <span>
                      <span className="block text-sm font-medium text-ink">
                        Interpretation using Program
                      </span>
                      <span className="mt-0.5 block text-xs leading-relaxed text-muted">
                        Legend and stream-diamond OCR only — no Cursor agent.
                      </span>
                    </span>
                  </label>
                </div>
              </fieldset>

              <div className="mt-auto flex flex-col gap-3 pt-6">
                <button
                  type="button"
                  disabled={running}
                  onClick={generate}
                  className="inline-flex items-center justify-center gap-2 rounded-full bg-accent px-6 py-3.5 text-xs font-semibold uppercase tracking-[0.18em] text-white transition hover:bg-accent-deep disabled:cursor-wait disabled:opacity-70"
                >
                  {running ? "Generating…" : "Generate equipment list"}
                  {!running && (
                    <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="none" aria-hidden>
                      <path
                        d="M5 12h12M13 6l6 6-6 6"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                    </svg>
                  )}
                </button>
                <button
                  type="button"
                  disabled={running}
                  onClick={loadSample}
                  className="inline-flex items-center justify-center rounded-full border border-line bg-soft px-6 py-3 text-xs font-semibold uppercase tracking-[0.18em] text-ink transition hover:border-accent hover:text-accent disabled:opacity-70"
                >
                  Load sample PFD-2 result
                </button>
              </div>
            </div>
          </div>

          <AnimatePresence>
            {(running || error) && (
              <motion.div
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.35, ease: easeInOut }}
                className="mt-6"
              >
                {running && phase && (
                  <div className="flex items-center gap-3 rounded-2xl border border-line bg-soft px-4 py-3 text-sm text-muted">
                    <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-accent" />
                    {phase}
                  </div>
                )}
                {error && (
                  <div className="rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
                    {error}
                  </div>
                )}
              </motion.div>
            )}
          </AnimatePresence>
        </section>

        <AnimatePresence mode="wait">
          {!result ? (
            <motion.section
              key="empty"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="mt-8 rounded-3xl border border-dashed border-line bg-paper/50 px-6 py-14 text-center"
            >
              <p className="text-xs font-semibold uppercase tracking-[0.25em] text-muted">Waiting for a PFD</p>
              <p className="mx-auto mt-3 max-w-md text-sm leading-relaxed text-muted">
                Upload a drawing above and generate. Your preview table and Excel download will show
                up here.
              </p>
            </motion.section>
          ) : (
            <motion.section
              key="results"
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.55, ease: easeOut }}
              className="mt-8 space-y-6"
            >
              <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
                <div>
                  <h2 className="text-[clamp(1.6rem,3vw,2.25rem)] font-semibold uppercase leading-none tracking-[-0.03em]">
                    Your equipment list
                  </h2>
                  <p className="mt-2 text-sm text-muted">
                    From <span className="text-ink">{result.sourceName}</span> · job{" "}
                    <span className="font-mono text-ink">{result.job}</span>
                  </p>
                </div>
                <a
                  href={result.excelHref}
                  download={result.excelName}
                  className="inline-flex items-center justify-center gap-2 rounded-full bg-ink px-6 py-3 text-xs font-semibold uppercase tracking-[0.18em] text-white transition hover:bg-accent"
                >
                  <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M12 4v10M8 10l4 4 4-4M5 18h14" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                  Download Excel
                </a>
              </div>

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {[
                  { label: "Equipment", value: String(result.rows.length) },
                  { label: "With Op P/T", value: String(filled) },
                  { label: "Graph nodes", value: String(result.node_count) },
                  { label: "PFD pages", value: String(result.page_count) },
                ].map((m) => (
                  <div key={m.label} className="rounded-2xl border border-line bg-paper px-4 py-4">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">
                      {m.label}
                    </p>
                    <p className="mt-2 font-serif text-3xl tracking-tight text-ink">{m.value}</p>
                  </div>
                ))}
              </div>

              <div className="overflow-hidden rounded-3xl border border-line bg-paper shadow-sm">
                <div className="overflow-x-auto">
                  <table className="min-w-full border-collapse text-left text-sm">
                    <thead>
                      <tr className="border-b border-line bg-accent-soft/50">
                        {TABLE_COLS.map((col) => (
                          <th
                            key={col.key}
                            className={`whitespace-nowrap px-4 py-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-muted ${
                              col.narrow ? "w-[1%]" : ""
                            }`}
                          >
                            {col.label}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {result.rows.map((row) => (
                        <tr key={row.Tag} className="border-b border-line/80 last:border-0 hover:bg-soft/80">
                          {TABLE_COLS.map((col) => (
                            <td
                              key={col.key}
                              className={`max-w-[220px] truncate px-4 py-3 ${
                                col.key === "Tag" ? "font-mono text-[13px] text-accent-deep" : "text-ink"
                              }`}
                              title={fmt(row[col.key])}
                            >
                              {fmt(row[col.key])}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="border-t border-line px-4 py-3 text-xs text-muted">
                  {result.rows.length} rows from the knowledge graph · engineer review required before
                  design or procurement use.
                </p>
              </div>
            </motion.section>
          )}
        </AnimatePresence>

        <p className="mt-12 text-center text-xs leading-relaxed text-muted">
          Design params use only closely connected stream diamonds → HMB. Equipment with no stream
          numbers stays blank on Cap / Duty / dP / Op–Des.
        </p>
      </div>
    </div>
  );
}
