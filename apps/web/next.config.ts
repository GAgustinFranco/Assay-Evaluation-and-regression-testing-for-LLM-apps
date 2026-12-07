import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  experimental: {
    // Server actions accept 1 MB bodies by default; CSV imports may be up to the API's 5 MB.
    serverActions: { bodySizeLimit: "6mb" },
  },
};

export default nextConfig;
