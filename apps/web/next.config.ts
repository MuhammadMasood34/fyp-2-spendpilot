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

const config: NextConfig = {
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
