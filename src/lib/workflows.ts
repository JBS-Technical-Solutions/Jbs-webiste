export type WorkflowProject = {
  slug: string;
  name: string;
  category: string;
  summary: string;
  description: string;
  tracks: string[];
  outcomes: string[];
  href: string;
};

export const workflows: WorkflowProject[] = [
  {
    slug: "pfd-to-equipment-list",
    name: "PFD to Equipment List",
    category: "Process engineering",
    summary: "PFD PDF → knowledge graph → equipment list Excel.",
    description:
      "Upload a Process Flow Diagram. Equipment tags, stream diamonds, and on-sheet HMB values are mirrored into a knowledge graph, then filled into an equipment-list Excel sheet ready for engineer review.",
    tracks: [
      "Equipment tags & types",
      "Stream diamonds & topology",
      "Heat & material balance (HMB)",
      "Operating & design P / T",
      "Capacity, duty & motor sizing cues",
      "Multi-page PFD sheets",
    ],
    outcomes: [
      "One Equip List sheet per PFD page",
      "Deterministic fill from stream-linked HMB",
      "Downloadable Excel for engineer review",
    ],
    href: "/engineering-workflow/pfd-to-equipment-list",
  },
  {
    slug: "pfd-to-hazop",
    name: "Build HAZOP",
    category: "Process safety",
    summary: "PFD + P&ID + spec + risk matrix → HAZOP worksheet.",
    description:
      "Upload the PFD, P&ID, piping specification, and risk matrix. The study drafts HAZOP nodes, deviations, causes, consequences, safeguards, and risk ranking into a review-ready worksheet.",
    tracks: [
      "PFD streams, HMB, and equipment purpose",
      "P&ID lines, valves, instruments, and PSVs",
      "Piping-spec design P / T",
      "Guide-word deviations",
      "C × L ranking on the project matrix",
    ],
    outcomes: [
      "HAZOP worksheet with Deviation, Causes, Consequences, Safeguards, Tag, Safety Indication, C, L, Risk, Recommendation",
      "Node summary with design intent and operating / design conditions",
      "Downloadable Excel for engineer review",
    ],
    href: "/engineering-workflow/pfd-to-hazop",
  },
];
