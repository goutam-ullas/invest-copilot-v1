// Metro config for the Dawo monorepo.
// Lets Metro resolve workspace packages (@dawo/core, @dawo/tokens) that live
// outside apps/mobile, and de-dupes React/React Native to the app's copy.
const { getDefaultConfig } = require("expo/metro-config");
const path = require("path");

const projectRoot = __dirname;
const monorepoRoot = path.resolve(projectRoot, "../..");

const config = getDefaultConfig(projectRoot);

// 1. Watch the whole monorepo so changes in packages/* hot-reload.
config.watchFolders = [monorepoRoot];

// 2. Resolve modules from the app first, then the monorepo root.
config.resolver.nodeModulesPaths = [
  path.resolve(projectRoot, "node_modules"),
  path.resolve(monorepoRoot, "node_modules"),
];

// 3. Ensure a single React / React Native instance (avoids invalid-hook errors).
config.resolver.disableHierarchicalLookup = true;

module.exports = config;
