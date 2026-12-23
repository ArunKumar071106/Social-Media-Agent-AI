import type { NextConfig } from "next";

// The browser only ever talks to this app, so the session cookie stays first-party.
// Rewrites are fixed at build time: set BACKEND_URL when running `next build`.
const backend = process.env.BACKEND_URL ?? "http://localhost:8000";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // Media uploads pass through here. Keep this above the API's MAX_UPLOAD_MB (50).
  // Creating an image can take longer than the default 30 seconds.
  experimental: { proxyClientMaxBodySize: "64mb", proxyTimeout: 200_000 },
  rewrites: async () => [{ source: "/api/:path*", destination: `${backend}/api/:path*` }],
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "X-Frame-Options", value: "DENY" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "same-origin" },
      ],
    },
  ],
};

export default config;
