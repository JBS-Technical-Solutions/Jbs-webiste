"use client";

import { motion, type SVGMotionProps } from "motion/react";
import { easeInOut } from "@/components/motion/easing";

const draw = {
  initial: { pathLength: 0, opacity: 0 },
  whileInView: { pathLength: 1, opacity: 1 },
  viewport: { once: true, margin: "0px 0px -15% 0px" },
};

function Line({
  d,
  delay = 0,
  accent = false,
  ...rest
}: { d: string; delay?: number; accent?: boolean } & SVGMotionProps<SVGPathElement>) {
  return (
    <motion.path
      d={d}
      fill="none"
      stroke="currentColor"
      strokeWidth={accent ? 2 : 1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={accent ? "text-accent" : "text-ink/70"}
      transition={{ duration: 1.4, delay, ease: easeInOut }}
      {...draw}
      {...rest}
    />
  );
}

function Flow({ d, delay = 0 }: { d: string; delay?: number }) {
  return (
    <motion.path
      d={d}
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeDasharray="4 10"
      className="text-accent"
      initial={{ opacity: 0, strokeDashoffset: 0 }}
      whileInView={{ opacity: 1, strokeDashoffset: -56 }}
      viewport={{ once: true }}
      transition={{
        opacity: { duration: 0.6, delay: delay + 1 },
        strokeDashoffset: { duration: 2, repeat: Infinity, ease: "linear", delay: delay + 1 },
      }}
    />
  );
}

function Box({
  x,
  y,
  w,
  h,
  delay = 0,
}: {
  x: number;
  y: number;
  w: number;
  h: number;
  delay?: number;
}) {
  return <Line d={`M${x} ${y} H${x + w} V${y + h} H${x} Z`} delay={delay} />;
}

/** Minimal PFD-style schematic: feed → vessel → exchanger → product. */
export default function PfdDiagram({ label }: { label: string }) {
  return (
    <svg viewBox="0 0 400 300" role="img" aria-label={label} className="h-full w-full">
      <Box x={48} y={118} w={56} h={64} />
      <Line d="M76 118 V96 H104 V118" delay={0.15} />
      <Box x={168} y={108} w={72} h={84} delay={0.25} />
      <Line d="M186 108 V86 H222 V108" delay={0.35} />
      <Box x={292} y={124} w={64} h={52} delay={0.45} />
      <Line d="M324 124 V102 H348 V124" delay={0.55} />

      <Line d="M104 150 H168" delay={0.5} accent />
      <Line d="M240 150 H292" delay={0.6} accent />
      <Line d="M356 150 H382" delay={0.7} accent />

      <motion.circle
        cx={136}
        cy={150}
        r={10}
        fill="none"
        stroke="currentColor"
        strokeWidth={1.5}
        className="text-accent"
        initial={{ opacity: 0, scale: 0.6 }}
        whileInView={{ opacity: 1, scale: 1 }}
        viewport={{ once: true }}
        transition={{ duration: 0.5, delay: 1.1 }}
      />
      <motion.text
        x={136}
        y={154}
        textAnchor="middle"
        className="fill-accent text-[10px] font-semibold"
        initial={{ opacity: 0 }}
        whileInView={{ opacity: 1 }}
        viewport={{ once: true }}
        transition={{ delay: 1.2 }}
      >
        01
      </motion.text>

      <motion.circle
        cx={266}
        cy={150}
        r={10}
        fill="none"
        stroke="currentColor"
        strokeWidth={1.5}
        className="text-accent"
        initial={{ opacity: 0, scale: 0.6 }}
        whileInView={{ opacity: 1, scale: 1 }}
        viewport={{ once: true }}
        transition={{ duration: 0.5, delay: 1.25 }}
      />
      <motion.text
        x={266}
        y={154}
        textAnchor="middle"
        className="fill-accent text-[10px] font-semibold"
        initial={{ opacity: 0 }}
        whileInView={{ opacity: 1 }}
        viewport={{ once: true }}
        transition={{ delay: 1.35 }}
      >
        02
      </motion.text>

      <Line d="M40 210 H360" delay={0.8} />
      <Line d="M76 182 V210 M204 192 V210 M324 176 V210" delay={0.9} />

      <Flow d="M30 150 H48" />
      <Flow d="M104 150 H168" delay={0.15} />
      <Flow d="M240 150 H292" delay={0.3} />
      <Flow d="M356 150 H390" delay={0.45} />
    </svg>
  );
}
