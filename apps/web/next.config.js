/** @type {import('next').NextConfig} */
const nextConfig = {
  eslint: {
    // Local/project eslint config currently trips a circular JSON error in Next build.
    // Keep CI/build unblocked while lint is run separately.
    ignoreDuringBuilds: true,
  },
  experimental: {
    // Work around a Next.js dev bundler bug causing SegmentViewNode manifest errors.
    devtoolSegmentExplorer: false,
  },
  async rewrites() {
    const backendUrl = process.env.BACKEND_URL || "https://api-morning-silence-6501.fly.dev";
    return [
      {
        source: "/api/:path*",
        destination: `${backendUrl}/:path*`,
      },
    ];
  },
  async redirects() {
    // 301 redirect Vercel preview domain to canonical domain for SEO
    return [
      {
        source: "/:path*",
        has: [{ type: "host", value: "web-inky-tau-12.vercel.app" }],
        destination: "https://www.dawo.ai/:path*",
        permanent: true,
      },
      {
        source: "/benchmarks",
        destination: "/accuracy",
        permanent: true,
      },
    ];
  },
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
          { key: "X-DNS-Prefetch-Control", value: "on" },
          { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains; preload" },
          { key: "Content-Security-Policy", value: "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval' https://js.stripe.com https://plausible.io; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; font-src 'self' data:; connect-src 'self' https://api-morning-silence-6501.fly.dev https://*.supabase.co https://js.stripe.com https://plausible.io wss:; frame-src https://js.stripe.com; object-src 'none'; base-uri 'self'" },
        ],
      },
    ];
  },
};

module.exports = nextConfig;
