/** @type {import('next').NextConfig} */
const nextConfig = {
  eslint: {
    // Local/project eslint config currently trips a circular JSON error in Next build.
    // Keep CI/build unblocked while lint is run separately.
    ignoreDuringBuilds: true,
  },
};

module.exports = nextConfig;

