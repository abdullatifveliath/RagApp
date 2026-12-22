import type { NextConfig } from "next";

// Two ways to ship the frontend:
// - Netlify (STATIC_EXPORT=true, set in netlify.toml): "export" writes plain HTML/JS/CSS
//   files to out/, which any static host serves. That works because every page here is a
//   Client Component that loads its data in the browser.
// - Docker: "standalone" writes .next/standalone, a minimal Node server plus only the
//   node_modules it needs, which keeps the production image small.
const staticExport = process.env.STATIC_EXPORT === "true";

if (staticExport && !process.env.NEXT_PUBLIC_API_URL) {
  // Without it the site would quietly try to reach http://localhost:8000 and every login
  // would fail. Stop the build with a clear message instead.
  throw new Error(
    "NEXT_PUBLIC_API_URL is not set. In Netlify: Site configuration > Environment variables, " +
      "add NEXT_PUBLIC_API_URL = your Render URL (e.g. https://docchat-api.onrender.com).",
  );
}

const nextConfig: NextConfig = {
  output: staticExport ? "export" : "standalone",
  // These rely on partial prerendering, which needs a Next.js server, so a static export
  // must turn them off. All pages here render in the browser, so nothing is lost.
  cacheComponents: !staticExport,
  partialPrefetching: !staticExport,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
