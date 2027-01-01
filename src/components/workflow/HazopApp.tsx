"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "motion/react";
import Logo from "@/components/Logo";
import PfdDiagram from "@/components/workflow/PfdDiagram";
import { easeInOut, easeOut } from "@/components/motion/easing";

type HazopRow = {
  node: string;
  deviation: string;
  causes: string;
  consequences: string;
  cause_span?: number;
  cons_span?: number;
  safeguards: string;
  tag: string;
  safety_indication: string;
  c: number | null;
  l: number | null;
  risk_display: string;
  recommendation: string;
};

type DesignCondition = {
  tag: string;
  name?: string;
  operating_pressure?: string;
  operating_temperature?: string;
  design_pressure?: string;
  design_temperature?: string;
};

type NodeRow = {
  node_id: string;
  tag: string;
  name: string;
  kind: string;
  design_intent: string;
  node_description?: string;
  design_conditions?: DesignCondition[];
  design_conditions_text?: string;
};

type Summary = Record<string, number | string | boolean | string[] | null | undefined>;

type ResultState = {
  job: string;
  rows: HazopRow[];
  nodes: NodeRow[];
  summary: Summary;
  excelHref: string;
  excelName: string;
  sources: string;
};

type ApiResponse = {
  job?: string;
  job_id?: string;
  status?: string;
  phase?: string;
  detail?: string | { msg?: string }[];
  rows?: HazopRow[];
  nodes?: NodeRow[];
  summary?: Summary;
  excel_filename?: string;
  excel_base64?: string;
  warning?: string | null;
  source_names?: Record<string, string>;
};

function formatApiDetail(detail: ApiResponse["detail"]): string {
  if (!detail) return "Generate failed";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (typeof d === "string" ? d : d.msg || JSON.stringify(d))).join("; ");
  }
  return String(detail);
}

const STEPS = [
  { n: "01", title: "Upload", text: "Drop the PFD, P&ID, piping specification, and risk matrix." },
  { n: "02", title: "Study", text: "Drawings become graphs. Nodes, deviations, causes, and safeguards are drafted." },
  { n: "03", title: "Worksheet", text: "Review C / L / Risk, then download the HAZOP Excel." },
] as const;

const TABLE_COLS: { key: keyof HazopRow; label: string; narrow?: boolean }[] = [
  { key: "deviation", label: "Deviation" },
  { key: "causes", label: "Causes" },
  { key: "consequences", label: "Consequences" },
  { key: "safeguards", label: "Safeguards" },
  { key: "tag", label: "Tag", narrow: true },
  { key: "safety_indication", label: "Safety Indication", narrow: true },
  { key: "c", label: "C", narrow: true },
  { key: "l", label: "L", narrow: true },
  { key: "risk_display", label: "Risk", narrow: true },
  { key: "recommendation", label: "Recommendation" },
];

const JOB_POLL_MS = 2_000;
const JOB_POLL_LIMIT_MS = 45 * 60 * 1000;

async function pollJob(jobId: string, onPhase: (message: string) => void): Promise<ApiResponse> {
  const started = Date.now();
  while (Date.now() - started < JOB_POLL_LIMIT_MS) {
    await new Promise((resolve) => setTimeout(resolve, JOB_POLL_MS));
    const res = await fetch(`/api/pfd-hazop/jobs/${jobId}`, { cache: "no-store" });
    const data = (await res.json().catch(() => ({}))) as ApiResponse;
    onPhase(data.phase || "Building the HAZOP worksheet…");
    if (!res.ok) throw new Error(formatApiDetail(data.detail) || `Generate failed (${res.status})`);
    if (data.status === "error") throw new Error(formatApiDetail(data.detail) || "HAZOP generate failed");
    if (data.status === "done") return data;
  }
  throw new Error("HAZOP is still running. Keep this tab open, or retry with smaller drawings.");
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

function textList(v: Summary[string]): string[] {
  return Array.isArray(v) ? v : [];
}

function NodeSourceNote({ summary }: { summary: Summary }) {
  if (!summary.node_source) return null;
  const fromColor = summary.node_source === "color";
  const colors = textList(summary.node_colors);
  const review = textList(summary.node_review);
  const outside = textList(summary.outside_nodes);
  return (
    <div className="space-y-3 rounded-2xl border border-line bg-paper px-4 py-4 text-sm leading-6 text-ink">
      <p>
        {fromColor
          ? `Nodes were taken from the colour-coded markings on the P&ID${colors.length ? ` (${colors.join(", ")})` : ""}. The valves, equipment, instruments and lines in each node are in the Excel sheet "Node Contents".`
          : summary.color_unread
            ? "Colour markings were found on the P&ID, but no tags could be read inside them. The program built these nodes instead, so check them against the drawing."
            : "No colour-coded nodes were found on the P&ID, so the program built the nodes."}
      </p>
      {fromColor && outside.length ? (
        <p>Equipment on the PFD that is outside the marked nodes and not studied: {outside.join(", ")}.</p>
      ) : null}
      {review.length ? (
        <details>
          <summary className="cursor-pointer font-medium">Points to check on the drawing ({review.length})</summary>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-muted">
            {review.map((item, i) => (
              <li key={i}>{item}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

function fmt(v: string | number | null | undefined) {
  if (v == null || v === "") return "—";
  return String(v);
}

type SlotKey = "pfd" | "pid" | "spec" | "matrix";

const SLOTS: { key: SlotKey; label: string; hint: string; accept: string }[] = [
  { key: "pfd", label: "PFD", hint: "PDF drawing", accept: "application/pdf,.pdf" },
  { key: "pid", label: "P&ID", hint: "PDF drawing set", accept: "application/pdf,.pdf" },
  { key: "spec", label: "Piping spec", hint: "Excel or PDF", accept: ".xlsx,.xlsm,.pdf,application/pdf" },
  {
    key: "matrix",
    label: "Risk matrix",
    hint: "Excel, PDF, or image",
    accept: ".xlsx,.xlsm,.pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/*",
  },
];

function UploadSlot({
  slot,
  file,
  onPick,
}: {
  slot: (typeof SLOTS)[number];
  file: File | null;
  onPick: (file: File | null) => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);
  return (
    <div>
      <label className="text-[11px] font-semibold uppercase tracking-[0.2em] text-muted">{slot.label}</label>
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
        className={`mt-3 flex min-h-[132px] cursor-pointer flex-col items-center justify-center rounded-2xl border border-dashed px-4 py-6 text-center transition-colors ${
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
          accept={slot.accept}
          className="hidden"
          onChange={(e) => onPick(e.target.files?.[0] ?? null)}
        />
        {file ? (
          <>
            <p className="text-sm font-medium">{file.name}</p>
            <p className="mt-1 text-xs text-muted">{(file.size / (1024 * 1024)).toFixed(2)} MB · click to replace</p>
          </>
        ) : (
          <>
            <p className="text-sm font-medium">Drop {slot.label}</p>
            <p className="mt-1 text-xs text-muted">{slot.hint}</p>
          </>
        )}
      </div>
    </div>
  );
}

export default function HazopApp({ className = "" }: { className?: string }) {
  const excelUrlRef = useRef<string | null>(null);
  const [files, setFiles] = useState<Record<SlotKey, File | null>>({
    pfd: null,
    pid: null,
    spec: null,
    matrix: null,
  });
  const [jobName, setJobName] = useState("my-hazop");
  const [interpretation, setInterpretation] = useState<"agent" | "ocr">("agent");
  const [running, setRunning] = useState(false);
  const [phase, setPhase] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ResultState | null>(null);
  const [nodeFilter, setNodeFilter] = useState("all");

  const ready = Boolean(files.pfd && files.pid && files.spec && files.matrix);

  const visibleRows = useMemo(() => {
    if (!result) return [];
    if (nodeFilter === "all") return result.rows;
    return result.rows.filter((r) => r.node.startsWith(nodeFilter));
  }, [result, nodeFilter]);

  const clearExcelUrl = useCallback(() => {
    if (excelUrlRef.current) {
      URL.revokeObjectURL(excelUrlRef.current);
      excelUrlRef.current = null;
    }
  }, []);

  const applyResult = (data: ApiResponse, fallbackJob: string) => {
    if (!data.excel_base64) {
      throw new Error(formatApiDetail(data.detail) || "No Excel sheet returned from the pipeline.");
    }
    const excelHref = excelHrefFromBase64(data.excel_base64);
    excelUrlRef.current = excelHref;
    const names = data.source_names || {};
    setResult({
      job: data.job || fallbackJob,
      rows: data.rows || [],
      nodes: data.nodes || [],
      summary: data.summary || {},
      excelHref,
      excelName: data.excel_filename || `${data.job || "hazop"}_HAZOP_Worksheet.xlsx`,
      sources: [names.pfd, names.pid, names.spec, names.matrix].filter(Boolean).join(" · "),
    });
    if (data.warning) setError(data.warning);
  };

  const generate = async () => {
    if (!ready) {
      setError("Upload all four files: PFD, P&ID, piping spec, and risk matrix.");
      return;
    }
    setRunning(true);
    setError(null);
    setResult(null);
    clearExcelUrl();
    setPhase("Uploading the four study files…");
    try {
      const body = new FormData();
      body.append("pfd", files.pfd!);
      body.append("pid", files.pid!);
      body.append("piping_spec", files.spec!);
      body.append("risk_matrix", files.matrix!);
      body.append("job_name", jobName.trim() || "my-hazop");
      body.append("extractor", interpretation);
      const res = await fetch("/api/pfd-hazop/generate", { method: "POST", body });
      let data = (await res.json().catch(() => ({}))) as ApiResponse;
      if (!res.ok) throw new Error(formatApiDetail(data.detail) || `Generate failed (${res.status})`);
      if (data.job_id && data.status === "running" && !data.excel_base64) {
        data = await pollJob(data.job_id, setPhase);
      }
      applyResult(data, jobName);
      setPhase(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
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
            <p className="text-xs font-semibold uppercase tracking-[0.3em] text-accent-deep">Engineering workflow</p>
            <h1 className="mt-4 font-semibold uppercase leading-[0.92] tracking-[-0.035em] text-[clamp(2.4rem,6vw,4.5rem)]">
              From drawings to a <span className="text-accent">HAZOP</span> sheet
            </h1>
            <p className="mt-6 max-w-xl text-base leading-relaxed text-muted sm:text-lg">
              Upload the PFD, P&ID, piping specification, and risk matrix. The study drafts nodes,
              deviations, causes, consequences, safeguards, and risk ranking for engineer review.
            </p>
          </div>
          <motion.div
            className="rounded-3xl border border-line bg-paper/70 p-6 shadow-sm backdrop-blur sm:p-8"
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, ease: easeOut }}
          >
            <PfdDiagram label="HAZOP study schematic" />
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
          <div>
            <h2 className="text-[clamp(1.6rem,3vw,2.25rem)] font-semibold uppercase leading-none tracking-[-0.03em]">
              Generate your worksheet
            </h2>
            <p className="mt-2 text-sm text-muted">Four files in → HAZOP worksheet Excel out.</p>
          </div>

          <div className="mt-8 grid gap-6 lg:grid-cols-[1.25fr_0.75fr]">
            <div className="grid gap-4 sm:grid-cols-2">
              {SLOTS.map((slot) => (
                <UploadSlot
                  key={slot.key}
                  slot={slot}
                  file={files[slot.key]}
                  onPick={(file) => setFiles((prev) => ({ ...prev, [slot.key]: file }))}
                />
              ))}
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
              <p className="mt-2 text-xs leading-relaxed text-muted">Used for the work folder and Excel file name.</p>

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
                      name="hazop-interpretation"
                      value="agent"
                      checked={interpretation === "agent"}
                      onChange={() => setInterpretation("agent")}
                      className="mt-1 accent-[var(--accent,#f47a00)]"
                    />
                    <span>
                        <span className="block text-sm font-medium text-ink">Interpretation using Agent</span>
                      <span className="mt-0.5 block text-xs leading-relaxed text-muted">
                        Cursor agent reads all uploaded documents. The knowledge graph is built from that extract.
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
                      name="hazop-interpretation"
                      value="ocr"
                      checked={interpretation === "ocr"}
                      onChange={() => setInterpretation("ocr")}
                      className="mt-1 accent-[var(--accent,#f47a00)]"
                    />
                    <span>
                        <span className="block text-sm font-medium text-ink">Interpretation using Program</span>
                      <span className="mt-0.5 block text-xs leading-relaxed text-muted">
                        Program OCR reads all uploaded documents. The knowledge graph is built from that extract.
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
                  {running ? "Generating…" : "Generate HAZOP worksheet"}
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
                  <div className="rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</div>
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
              <p className="text-xs font-semibold uppercase tracking-[0.25em] text-muted">Waiting for study files</p>
              <p className="mx-auto mt-3 max-w-md text-sm leading-relaxed text-muted">
                Upload the four files and generate. The HAZOP table and Excel download will show up here.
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
                    Your HAZOP worksheet
                  </h2>
                  <p className="mt-2 text-sm text-muted">
                    Job <span className="font-mono text-ink">{result.job}</span>
                    {result.sources ? <> · {result.sources}</> : null}
                  </p>
                </div>
                <a
                  href={result.excelHref}
                  download={result.excelName}
                  className="inline-flex items-center justify-center gap-2 rounded-full bg-ink px-6 py-3 text-xs font-semibold uppercase tracking-[0.18em] text-white transition hover:bg-accent"
                >
                  Download Excel
                </a>
              </div>

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {[
                  { label: "Nodes", value: String(result.summary.nodes ?? result.nodes.length) },
                  { label: "Worksheet rows", value: String(result.summary.rows ?? result.rows.length) },
                  { label: "P&ID valves", value: String(result.summary.pid_valves ?? "—") },
                  { label: "Spec classes", value: String(result.summary.spec_classes ?? "—") },
                ].map((m) => (
                  <div key={m.label} className="rounded-2xl border border-line bg-paper px-4 py-4">
                    <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">{m.label}</p>
                    <p className="mt-2 font-serif text-3xl tracking-tight text-ink">{m.value}</p>
                  </div>
                ))}
              </div>

              <NodeSourceNote summary={result.summary} />

              {result.summary.equipment_list ? (
                <p className="text-sm leading-6 text-muted">
                  {result.summary.interpreter === "agent"
                      ? "The knowledge graph was built from the Cursor agent's extract. "
                    : result.summary.interpreter === "ocr"
                      ? "The knowledge graph was built from the program OCR extract. "
                      : ""}
                  Equipment list {String(result.summary.equipment_list)} was built from the PFD first. Each node uses the equipment purpose, process summary, area summary and facility summary from that list.
                  {Array.isArray(result.summary.skipped_inlets) && result.summary.skipped_inlets.length
                    ? ` Later inlet feeds that join an earlier path were not repeated as nodes: ${result.summary.skipped_inlets.join(", ")}.`
                    : ""}
                </p>
              ) : null}

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => setNodeFilter("all")}
                  className={`rounded-full border px-3 py-1.5 text-[12px] ${
                    nodeFilter === "all" ? "border-accent bg-accent-soft text-ink" : "border-line bg-paper text-muted"
                  }`}
                >
                  All nodes
                </button>
                {result.nodes.map((node) => (
                  <button
                    key={node.node_id}
                    type="button"
                    onClick={() => setNodeFilter(node.node_id)}
                    className={`rounded-full border px-3 py-1.5 text-[12px] ${
                      nodeFilter === node.node_id
                        ? "border-accent bg-accent-soft text-ink"
                        : "border-line bg-paper text-muted"
                    }`}
                  >
                    {node.name && node.name !== node.tag ? node.name : node.tag}
                  </button>
                ))}
              </div>

              {result.nodes
                .filter((node) => nodeFilter === "all" || node.node_id === nodeFilter)
                .map((node) => {
                  const nodeRows = visibleRows.filter((row) => row.node.startsWith(node.node_id));
                  return (
              <div key={node.node_id} className="overflow-hidden rounded-3xl border border-line bg-paper shadow-sm">
                <div className="space-y-3 border-b border-line px-4 py-4 text-sm text-ink">
                  <p className="font-serif text-xl">{node.node_id} · {node.name}</p>
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">Node Description</p>
                    <p className="mt-1 leading-6">{node.node_description || node.design_intent}</p>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">Design Intent</p>
                    <p className="mt-1 leading-6">{node.design_intent}</p>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">Design Conditions</p>
                    <p className="mt-1 leading-6">
                      {node.design_conditions_text
                        || (node.design_conditions || [])
                          .map((cond) => `${cond.tag} ${cond.name || ""}`.trim() + ` operates at ${cond.operating_pressure} and ${cond.operating_temperature}, and is designed for ${cond.design_pressure} and ${cond.design_temperature}.`)
                          .join(" ")
                        || "Operating and design conditions are not stated on the PFD or P&ID."}
                    </p>
                  </div>
                </div>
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
                      {nodeRows.map((row, i) => {
                        const prev = nodeRows[i - 1];
                        const showDeviation =
                          !prev || prev.node !== row.node || prev.deviation !== row.deviation;
                        const deviationSpan = showDeviation
                          ? nodeRows.slice(i).findIndex((next, offset) => offset > 0 && (next.node !== row.node || next.deviation !== row.deviation))
                          : 0;
                        const causeSpan = row.cause_span ?? 1;
                        const consSpan = row.cons_span ?? 1;
                        const spanOf = (key: keyof HazopRow) => {
                          if (key === "deviation") return deviationSpan < 0 ? nodeRows.length - i : deviationSpan;
                          if (key === "causes") return causeSpan;
                          if (key === "safeguards" || key === "tag" || key === "safety_indication") return 1;
                          return consSpan;
                        };
                        return (
                        <tr
                          key={`${row.node}-${row.deviation}-${i}`}
                          className={`border-b border-line/80 last:border-0 hover:bg-soft/80 ${
                            showDeviation ? "border-t border-line" : ""
                          }`}
                        >
                          {TABLE_COLS.map((col) => {
                            const span = spanOf(col.key);
                            if (span === 0) return null;
                            const referring = String(row.consequences || "").startsWith("Refer to ");
                            const hide = referring && col.key !== "deviation" && col.key !== "causes" && col.key !== "consequences";
                            const text = hide ? "" : fmt(row[col.key]);
                            return (
                            <td
                              key={col.key}
                              rowSpan={span > 1 ? span : undefined}
                              className={`max-w-[260px] px-4 py-3 align-top ${
                                col.key === "tag" || col.key === "deviation" || col.key === "safety_indication"
                                  ? "font-mono text-[13px] text-accent-deep"
                                  : "text-ink"
                              } ${col.key === "safety_indication" ? "text-center" : ""}`}
                              title={hide ? "" : col.key === "deviation" ? row.deviation : fmt(row[col.key])}
                            >
                              <span className={col.key === "consequences" || col.key === "safeguards" || col.key === "causes" ? "whitespace-pre-line" : "line-clamp-4"}>{text}</span>
                            </td>
                            );
                          })}
                        </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>
                  );
                })}
              <p className="px-1 text-xs text-muted">
                {visibleRows.length} rows · engineer review required before the worksheet is used as a study record.
              </p>
            </motion.section>
          )}
        </AnimatePresence>

        <p className="mt-12 text-center text-xs leading-relaxed text-muted">
          Causes and safeguards come from the P&ID. Operating conditions come from the PFD. Design limits come from
          the piping spec. Risk comes from the uploaded matrix.
        </p>
      </div>
    </div>
  );
}
