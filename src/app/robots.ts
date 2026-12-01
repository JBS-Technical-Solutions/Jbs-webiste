import type { MetadataRoute } from "next";
import { site } from "@/lib/site";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: ["/api/", "/digital-twins/methanol-heating-media", "/digital-twins/compressor"],
    },
    sitemap: `${site.url}/sitemap.xml`,
  };
}
