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
];
