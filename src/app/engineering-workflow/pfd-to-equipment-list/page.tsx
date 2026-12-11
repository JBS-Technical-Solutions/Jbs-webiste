import type { Metadata } from "next";
import PfdElView from "./PfdElView";

export const metadata: Metadata = {
  title: "PFD to Equipment List",
  description:
    "Upload a Process Flow Diagram, build a knowledge graph, and download an equipment list Excel sheet.",
  robots: { index: false, follow: false },
};

export default function PfdToEquipmentListPage() {
  return <PfdElView />;
}
