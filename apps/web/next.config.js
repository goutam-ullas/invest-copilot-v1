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
};

module.exports = nextConfig;
