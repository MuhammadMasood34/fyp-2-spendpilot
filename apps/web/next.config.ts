import path from "node:path";
import type { NextConfig } from "next";

const development = process.env.NODE_ENV === "development";
const api = process.env.NEXT_PUBLIC_API_URL ?? "";
const supabase = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";

// Next.js puts small inline scripts in its pages, so scripts need 'unsafe-inline' until we add
// nonces. The rest is closed: data can go only to our API and to Supabase.
const policy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${development ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  // Receipts are shown from private storage, through links that work for a few minutes.
  `img-src 'self' data: blob: ${supabase}`,
  "font-src 'self'",
  `connect-src 'self' ${api} ${supabase}${development ? " ws:" : ""}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

// make demo: one address for everything. The web app passes the API, sign-in and the two signed
// storage links on to the servers on this Mac. Nothing else of Supabase is reachable: no admin
// routes, no Data API, never the database.
const sameOrigin = process.env.NEXT_PUBLIC_SAME_ORIGIN === "1";
const apiOrigin = process.env.DEMO_API_ORIGIN ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  // make demo builds into its own folder, so `make build` and `make dev` never mix with it.
  distDir: process.env.NEXT_DIST_DIR ?? ".next",
  rewrites: async () =>
    sameOrigin
      ? {
          beforeFiles: [
            { source: "/v1/:path*", destination: `${apiOrigin}/v1/:path*` },
            {
              source: "/auth/v1/:path((?!admin).*)",
              destination: `${supabase}/auth/v1/:path`,
            },
            {
              source: "/storage/v1/object/upload/sign/:path*",
              destination: `${supabase}/storage/v1/object/upload/sign/:path*`,
            },
            {
              source: "/storage/v1/object/sign/:path*",
              destination: `${supabase}/storage/v1/object/sign/:path*`,
            },
          ],
          afterFiles: [],
          fallback: [],
        }
      : { beforeFiles: [], afterFiles: [], fallback: [] },
  poweredByHeader: false,
  // Next.js would otherwise write its own AGENTS.md here. CLAUDE.md is our only rule file.
  agentRules: false,
  devIndicators: { position: "bottom-right" },
  experimental: { agentUpgrade: false },
  // The design tokens live in /design, one level above this app.
  turbopack: { root: path.join(import.meta.dirname, "../..") },
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "Content-Security-Policy", value: policy },
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
      ],
    },
  ],
};

export default config;
