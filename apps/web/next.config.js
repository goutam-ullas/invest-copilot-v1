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
      {
        // /sample is not a route — the nav scrolls to the #sample section on
        // the home page. Anyone bookmarking/sharing/typing /sample hit a 404.
        source: "/sample",
        destination: "/#sample",
        permanent: true,
      },
      {
        // The track-record page was renamed to /methodology (2026-06-11).
        // Preserve old links/SEO with a permanent redirect.
        source: "/track-record",
        destination: "/methodology",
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
          // 2026-05-15 — added PostHog domains. Without these, the
          // browser CSP blocks every analytics call (us.i.posthog.com
          // for events + us-assets.i.posthog.com for the JS array
          // bundle), so events are captured by the SDK in-memory but
          // never reach the dashboard. `worker-src 'self' blob:`
          // covers PostHog's session-recording worker which the SDK
          // spawns from a blob URL.
          {
            key: "Content-Security-Policy",
            // Several calls go direct to the backend rather than through the
            // /api proxy, to dodge the platform's 10s proxy timeout. Against a
            // local backend those are cross-origin, so development has to
            // admit localhost or the whole direct path fails silently — which
            // reads as "the feature is broken" rather than "the browser
            // refused the connection". Production is unchanged.
            value:
              "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval' https://js.stripe.com https://plausible.io https://*.i.posthog.com; worker-src 'self' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; media-src 'self'; font-src 'self' data:; connect-src 'self' https://api-morning-silence-6501.fly.dev https://*.supabase.co https://js.stripe.com https://plausible.io https://*.i.posthog.com wss:" +
              (process.env.NODE_ENV === "development" ? " http://localhost:8080 http://127.0.0.1:8080" : "") +
              "; frame-src https://js.stripe.com; object-src 'none'; base-uri 'self'",
          },
        ],
      },
    ];
  },
};

module.exports = nextConfig;
