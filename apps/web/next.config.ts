import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // The default corner covers the account menu (development only).
  devIndicators: { position: "bottom-right" },
  // The case-study page reads its report from disk; ship it with the standalone server.
  outputFileTracingIncludes: { "/case-study": ["./content/**/*"] },
  experimental: {
    // Server actions accept 1 MB bodies by default; CSV imports may be up to the API's 5 MB.
    serverActions: { bodySizeLimit: "6mb" },
  },
};

export default nextConfig;
