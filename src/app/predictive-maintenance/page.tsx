import type { Metadata } from "next";
import Link from "next/link";
import CtaBanner from "@/components/CtaBanner";
import EquipmentDiagram from "@/components/EquipmentDiagram";
import RevealLines from "@/components/motion/RevealLines";
import Reveal from "@/components/motion/Reveal";
import { models } from "@/lib/models";

export const metadata: Metadata = {
  title: "Predictive Maintenance",
  description:
    "Condition-based and predictive maintenance for process plants — rotating equipment, heat exchangers, and critical assets that keep refining, chemicals, and energy facilities running.",
};

const compressor = models.find((m) => m.slug === "compressor")!;
const compressorHref = "/digital-twins/compressor";

const signals = [
  {
    title: "Process & historian data",
    text: "Temperatures, pressures, flows, duty, and efficiency trends from the DCS and plant historian reveal degradation long before a trip or leak appears.",
  },
  {
    title: "Equipment health sensors",
    text: "Vibration, temperature, oil condition, process parameters, and motor current signatures expose early faults in pumps, compressors, fans, exchangers, and agitators.",
  },
  {
    title: "Physics + ML models",
    text: "First-principles equipment models, residual analysis, and machine learning trained on operating history turn raw signals into remaining useful life and failure-mode insight.",
  },
];

const applications = [
  {
    title: "Rotating equipment",
    text: "Detect imbalance, misalignment, cavitation, bearing wear, and seal degradation on pumps, compressors, turbines, and blowers — so work orders land before a forced outage.",
  },
  {
    title: "Heat exchangers & fired heaters",
    text: "Track fouling, tube-side restriction, and duty loss against clean baselines. Schedule cleaning when performance — not the calendar — says it is time.",
  },
  {
    title: "Valves & instrumentation",
    text: "Spot sticky control valves, packing leaks, and sensor drift that quietly erode control quality, product yield, and energy efficiency.",
  },
  {
    title: "Mechanical integrity links",
    text: "Feed condition indicators into inspection planning for pressure vessels, piping, and relief systems so integrity programs focus on the highest-risk assets.",
  },
];

const outcomes = [
  {
    title: "Fewer unplanned shutdowns",
    text: "Intervene on early warnings instead of reacting after a trip, spill, or production loss.",
  },
  {
    title: "Smarter turnaround scope",
    text: "Bring into the TA only what the data says needs work — cut spare-part waste and overtime.",
  },
  {
    title: "Safer operations",
    text: "Reduce the chance of rotating equipment failures, exchanger leaks, and emergency work in hazardous areas.",
  },
  {
    title: "Lower maintenance cost",
    text: "Replace time-based overhauls with condition-based actions that stretch useful life without raising risk.",
  },
];

const steps = [
  {
    title: "Connect",
    text: "Pull historian tags, CMMS work history, and available vibration or IoT streams for the critical asset set.",
  },
  {
    title: "Model",
    text: "Build baselines and degradation models that respect process context — feed changes, rates, and operating modes.",
  },
  {
    title: "Alert",
    text: "Surface clear health scores, likely failure modes, and recommended windows for intervention.",
  },
  {
    title: "Act",
    text: "Close the loop with maintenance planners so insights become planned work, not unread dashboards.",
  },
];

const label = "text-xs font-semibold uppercase tracking-[0.3em] text-accent-deep";
const heading = "font-semibold uppercase leading-[0.92] tracking-[-0.035em]";

export default function PredictiveMaintenancePage() {
  return (
    <>
      <section className="mx-auto w-full max-w-7xl px-6 pb-20 pt-40 lg:px-12 lg:pt-48">
        <RevealLines as="p" className={label} lines={["Predictive Maintenance"]} />
        <RevealLines
          as="h1"
          delay={0.1}
          className={`mt-6 text-[clamp(2.4rem,6.5vw,6.5rem)] ${heading}`}
          lines={[
            "See failure",
            <span key="before">
              <span className="text-accent">before</span> it stops
            </span>,
            "the plant.",
          ]}
        />
        <Reveal delay={0.4} className="mt-10 max-w-2xl">
          <p className="text-lg leading-relaxed text-muted">
            In refinery, chemicals, midstream or upstream facility, an unplanned failure could cost unwanted downtime and
            asset loss. Predictive maintenance uses live process data and equipment health models to tell you{" "}
            <span className="text-ink">what will fail, why and when to act</span> — while the unit is still running, so
            you can make an informed decision for plant turnaround.
          </p>
        </Reveal>
      </section>

      <section className="border-t border-line bg-surface">
        <div className="mx-auto max-w-7xl px-6 py-28 lg:px-12">
          <div className="grid gap-10 lg:grid-cols-[1fr_1.4fr] lg:gap-16">
            <div>
              <RevealLines as="p" className={label} lines={["Process industry"]} />
              <RevealLines
                as="h2"
                delay={0.1}
                className={`mt-5 text-[clamp(2rem,4.5vw,3.75rem)] ${heading}`}
                lines={[
                  "Built for",
                  <span key="plants" className="text-accent">
                    continuous plants
                  </span>,
                ]}
              />
            </div>
            <Reveal delay={0.15}>
              <p className="text-xl font-medium leading-snug tracking-tight sm:text-2xl">
                Calendar-based overhauls ignore how hard or how mild an asset has actually run. In a process plant, load,
                feed quality, and operating mode change every shift — so degradation does too.
              </p>
              <div className="mt-8 space-y-5 text-[17px] leading-relaxed text-muted">
                <p>
                  Predictive maintenance in process industries starts with the same signals operators already trust:
                  flow, temperature, pressure, vibration, and power. We combine those with equipment rating, residual
                  analysis, and machine learning so early drift — fouling, cavitation, seal wear, catalyst decline —
                  becomes a planned work order, not a midnight call-out.
                </p>
                <p>
                  The goal is not another dashboard. It is fewer forced outages, tighter turnaround scope, and
                  maintenance spend that follows risk instead of just calendar.
                </p>
              </div>
            </Reveal>
          </div>
        </div>
      </section>

      <section className="mx-auto w-full max-w-7xl px-6 py-28 lg:px-12">
        <RevealLines as="p" className={label} lines={["How it works"]} />
        <RevealLines
          as="h2"
          delay={0.1}
          className={`mt-5 text-[clamp(2rem,4.5vw,3.75rem)] ${heading}`}
          lines={["From signal", "to work order"]}
        />
        <div className="mt-16 border-t border-line">
          {signals.map((item, i) => (
            <Reveal key={item.title} delay={0.05}>
              <article className="group grid gap-4 border-b border-line py-10 md:grid-cols-[80px_1fr_1.4fr] md:gap-10">
                <span className="font-mono text-sm text-muted transition-colors group-hover:text-accent">
                  0{i + 1}
                </span>
                <h3 className="text-2xl font-semibold uppercase tracking-tight transition-transform duration-500 group-hover:translate-x-2 sm:text-3xl">
                  {item.title}
                </h3>
                <p className="leading-relaxed text-muted">{item.text}</p>
              </article>
            </Reveal>
          ))}
        </div>
      </section>

      <section className="border-t border-line bg-soft/40">
        <div className="mx-auto max-w-7xl px-6 py-28 lg:px-12">
          <div className="grid gap-8 lg:grid-cols-2 lg:items-end">
            <div>
              <RevealLines as="p" className={label} lines={["Live model"]} />
              <RevealLines
                as="h2"
                delay={0.1}
                className={`mt-5 text-[clamp(2rem,4.5vw,3.75rem)] ${heading}`}
                lines={[
                  "Compressor",
                  <span key="model" className="text-accent">
                    model
                  </span>,
                ]}
              />
            </div>
            <Reveal delay={0.2}>
              <p className="max-w-lg leading-relaxed text-muted">
                Open the centrifugal compressor failure detection model to see predictive maintenance in action —
                healthy performance baseline residuals, fouling vs seal-leak diagnosis, and a continuous deterioration
                rate.
              </p>
            </Reveal>
          </div>

          <Reveal delay={0.1} className="mt-14 overflow-hidden rounded-3xl border border-line bg-paper shadow-sm">
            <div className="grid md:grid-cols-2 lg:grid-cols-[1.1fr_1fr]">
              <div className="bg-soft">
                <div className="relative flex aspect-[16/10] items-center px-8 pb-4 pt-14 md:aspect-auto md:min-h-[520px] md:p-10 lg:p-12">
                  <span className="absolute left-6 top-6 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.25em] text-muted sm:left-8 sm:top-8">
                    <span className="relative flex h-2 w-2">
                      <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent opacity-60" />
                      <span className="relative inline-flex h-2 w-2 rounded-full bg-accent" />
                    </span>
                    Failure detection · live
                  </span>
                  <div className="w-full">
                    <EquipmentDiagram kind="compressor" label={`${compressor.name} schematic`} />
                  </div>
                </div>
              </div>

              <div className="p-8 sm:p-10">
                <p className="text-xs font-semibold uppercase tracking-[0.3em] text-accent-deep">
                  {compressor.category}
                </p>
                <h3 className="mt-4 text-[clamp(2rem,4vw,3.25rem)] font-semibold uppercase leading-[0.92] tracking-[-0.035em]">
                  {compressor.name}
                </h3>
                <p className="mt-5 leading-relaxed text-muted">{compressor.description}</p>

                <h4 className="mt-8 text-xs font-semibold uppercase tracking-[0.25em]">What it tracks</h4>
                <ul className="mt-3 flex flex-wrap gap-2">
                  {compressor.tracks.map((item) => (
                    <li key={item} className="rounded-full border border-line bg-surface px-3 py-1.5 text-[13px]">
                      {item}
                    </li>
                  ))}
                </ul>

                <h4 className="mt-8 text-xs font-semibold uppercase tracking-[0.25em]">What you get</h4>
                <ul className="mt-3 space-y-1.5">
                  {compressor.outcomes.map((item) => (
                    <li key={item} className="flex gap-3 text-[15px]">
                      <span aria-hidden="true" className="text-accent">
                        →
                      </span>
                      {item}
                    </li>
                  ))}
                </ul>

                <div className="mt-10">
                  <Link
                    href={compressorHref}
                    className="inline-flex items-center gap-3 rounded-full bg-accent px-6 py-3 text-xs font-semibold uppercase tracking-[0.18em] text-white transition-colors hover:bg-accent-deep"
                  >
                    <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="currentColor" aria-hidden="true">
                      <path d="M7 4.5v15a1 1 0 0 0 1.5.86l12-7.5a1 1 0 0 0 0-1.72l-12-7.5A1 1 0 0 0 7 4.5Z" />
                    </svg>
                    Open compressor model
                  </Link>
                </div>
              </div>
            </div>
          </Reveal>
        </div>
      </section>

      <section className="border-t border-line">
        <div className="mx-auto max-w-7xl px-6 py-28 lg:px-12">
          <RevealLines as="p" className={label} lines={["Where it applies"]} />
          <RevealLines
            as="h2"
            delay={0.1}
            className={`mt-5 text-[clamp(2rem,4.5vw,3.75rem)] ${heading}`}
            lines={[
              "Critical assets",
              <span key="across" className="text-accent">
                across the site
              </span>,
            ]}
          />
          <div className="mt-16 border-t border-line">
            {applications.map((item, i) => (
              <Reveal key={item.title} delay={0.05}>
                <article className="group grid gap-4 border-b border-line py-10 md:grid-cols-[80px_1fr_1.4fr] md:gap-10">
                  <span className="font-mono text-sm text-muted transition-colors group-hover:text-accent">
                    0{i + 1}
                  </span>
                  <h3 className="text-2xl font-semibold uppercase tracking-tight transition-transform duration-500 group-hover:translate-x-2 sm:text-3xl">
                    {item.title}
                  </h3>
                  <p className="leading-relaxed text-muted">{item.text}</p>
                </article>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto w-full max-w-7xl px-6 py-28 lg:px-12">
        <div className="grid gap-10 lg:grid-cols-[1fr_2fr] lg:gap-16">
          <div>
            <RevealLines as="p" className={label} lines={["Delivery"]} />
            <RevealLines
              as="h2"
              delay={0.1}
              className={`mt-5 text-4xl sm:text-5xl ${heading}`}
              lines={["A practical", "path"]}
            />
          </div>
          <ol className="border-t border-line">
            {steps.map((step, i) => (
              <Reveal key={step.title} delay={0.05 * i}>
                <li className="grid gap-3 border-b border-line py-8 sm:grid-cols-[4rem_1fr] sm:gap-8">
                  <span className="font-mono text-sm text-accent">0{i + 1}</span>
                  <div>
                    <h3 className="text-xl font-semibold uppercase tracking-tight">{step.title}</h3>
                    <p className="mt-2 leading-relaxed text-muted">{step.text}</p>
                  </div>
                </li>
              </Reveal>
            ))}
          </ol>
        </div>
      </section>

      <section className="border-t border-line bg-surface">
        <div className="mx-auto max-w-7xl px-6 py-28 lg:px-12">
          <RevealLines as="p" className={label} lines={["Outcomes"]} />
          <RevealLines
            as="h2"
            delay={0.1}
            className={`mt-5 text-[clamp(2rem,4.5vw,3.75rem)] ${heading}`}
            lines={["What plants", "gain"]}
          />
          <dl className="mt-16 grid border-t border-line sm:grid-cols-2">
            {outcomes.map((item, i) => (
              <Reveal
                key={item.title}
                delay={0.05 * i}
                className={`border-b border-line py-10 sm:px-8 sm:odd:pl-0 ${
                  i % 2 === 1 ? "sm:border-l" : ""
                }`}
              >
                <dt className="text-xl font-semibold uppercase tracking-tight">{item.title}</dt>
                <dd className="mt-3 leading-relaxed text-muted">{item.text}</dd>
              </Reveal>
            ))}
          </dl>
        </div>
      </section>

      <div className="pt-16">
        <CtaBanner title="Ready to cut unplanned downtime?" highlight="Start with your critical assets." />
      </div>
    </>
  );
}
