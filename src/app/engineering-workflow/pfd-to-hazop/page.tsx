import type { Metadata } from "next";
import HazopView from "./HazopView";

export const metadata: Metadata = {
  title: "Build HAZOP",
  description:
    "Upload a PFD, P&ID, piping specification, and risk matrix, then draft a HAZOP worksheet for engineer review.",
  robots: { index: false, follow: false },
};

export default function PfdToHazopPage() {
  return <HazopView />;
}
