import type { Metadata } from "next";
import CompressorView from "./CompressorView";

export const metadata: Metadata = {
  title: "Compressor Model",
  description:
    "Centrifugal compressor failure detection model with healthy performance baseline and fouling vs seal-leak diagnosis.",
  robots: { index: false, follow: false },
};

export default function CompressorPage() {
  return <CompressorView />;
}
