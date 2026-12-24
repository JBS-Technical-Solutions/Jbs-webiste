import type { Metadata } from "next";
import Link from "next/link";
import CtaBanner from "@/components/CtaBanner";
import PfdDiagram from "@/components/workflow/PfdDiagram";
import RevealLines from "@/components/motion/RevealLines";
import Reveal from "@/components/motion/Reveal";
import { workflows } from "@/lib/workflows";

export const metadata: Metadata = {
  title: "Engineering Workflow",
  description:
    "Modernize process engineering workflows — from PFD to equipment list and HAZOP, with fewer handoffs and a living record of decisions.",
};

const label = "text-xs font-semibold uppercase tracking-[0.3em] text-accent-deep";
const heading = "font-semibold uppercase leading-[0.92] tracking-[-0.035em]";

export default function EngineeringWorkflowPage() {
  return (
    <>
      <section className="mx-auto w-full max-w-7xl px-6 pb-20 pt-40 lg:px-12 lg:pt-48">
        <RevealLines as="p" className={label} lines={["Engineering Workflow"]} />
        <RevealLines
          as="h1"
          delay={0.1}
          className={`mt-6 text-[clamp(2.6rem,7vw,7rem)] ${heading}`}
          lines={[
            "From scattered",
            <span key="tools">
              tools to a <span className="text-accent">clear</span>
            </span>,
            "engineering flow.",
          ]}
        />
        <Reveal delay={0.35} className="mt-10 max-w-2xl">
          <p className="text-lg leading-relaxed text-muted">
            We digitize the process engineering workflows that slow projects down — so teams deliver
            faster, with fewer handoff errors and a living record of how decisions were made.
          </p>
        </Reveal>
      </section>

      {workflows.map((workflow) => {
        const hasTo = workflow.name.includes(" to ");
        const [lead, ...rest] = hasTo ? workflow.name.split(" to ") : workflow.name.split(" ");
        const trail = hasTo ? rest.join(" to ") : rest.join(" ");
        return (
          <section key={workflow.slug} className="border-t border-line">
            <div className="mx-auto max-w-7xl px-6 py-28 lg:px-12">
              <div className="flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
                <div>
                  <RevealLines
                    as="p"
                    className={label}
                    lines={["Live workflow"]}
                  />
                  <RevealLines
                    as="h2"
                    delay={0.1}
                    className={`mt-5 text-[clamp(2rem,4.5vw,3.75rem)] ${heading}`}
                    lines={
                      hasTo
                        ? [
                            `${lead} to`,
                            <span key={`${workflow.slug}-accent`} className="text-accent">
                              {trail}
                            </span>,
                          ]
                        : [
                            lead,
                            <span key={`${workflow.slug}-accent`} className="text-accent">
                              {trail}
                            </span>,
                          ]
                    }
                  />
                </div>
                <Reveal delay={0.2}>
                  <p className="max-w-lg leading-relaxed text-muted">{workflow.summary}</p>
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
                        Workflow · live
                      </span>
                      <div className="w-full">
                        <PfdDiagram label={`${workflow.name} schematic`} />
                      </div>
                    </div>
                  </div>

                  <div className="p-8 sm:p-10">
                    <p className="text-xs font-semibold uppercase tracking-[0.3em] text-accent-deep">
                      {workflow.category}
                    </p>
                    <h3 className="mt-4 text-[clamp(2rem,4vw,3.25rem)] font-semibold uppercase leading-[0.92] tracking-[-0.035em]">
                      {workflow.name}
                    </h3>
                    <p className="mt-5 leading-relaxed text-muted">{workflow.description}</p>

                    <h4 className="mt-8 text-xs font-semibold uppercase tracking-[0.25em]">What it tracks</h4>
                    <ul className="mt-3 flex flex-wrap gap-2">
                      {workflow.tracks.map((item) => (
                        <li
                          key={item}
                          className="rounded-full border border-line bg-surface px-3 py-1.5 text-[13px]"
                        >
                          {item}
                        </li>
                      ))}
                    </ul>

                    <h4 className="mt-8 text-xs font-semibold uppercase tracking-[0.25em]">What you get</h4>
                    <ul className="mt-3 space-y-1.5">
                      {workflow.outcomes.map((item) => (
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
                        href={workflow.href}
                        className="inline-flex items-center gap-3 rounded-full bg-accent px-6 py-3 text-xs font-semibold uppercase tracking-[0.18em] text-white transition-colors hover:bg-accent-deep"
                      >
                        <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="currentColor" aria-hidden="true">
                          <path d="M7 4.5v15a1 1 0 0 0 1.5.86l12-7.5a1 1 0 0 0 0-1.72l-12-7.5A1 1 0 0 0 7 4.5Z" />
                        </svg>
                        Open {workflow.name}
                      </Link>
                    </div>
                  </div>
                </div>
              </Reveal>
            </div>
          </section>
        );
      })}

      <CtaBanner
        title="Ready to modernize your engineering workflow?"
        highlight="Let's talk."
      />
    </>
  );
}
