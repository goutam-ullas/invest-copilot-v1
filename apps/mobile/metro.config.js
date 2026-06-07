// Metro config for the Dawo monorepo.
// Lets Metro resolve workspace packages (@dawo/core, @dawo/tokens) that live
// outside apps/mobile, and de-dupes React/React Native to the app's copy.
const { getDefaultConfig } = require("expo/metro-config");
const path = require("path");

const projectRoot = __dirname;
const monorepoRoot = path.resolve(projectRoot, "../..");

const config = getDefaultConfig(projectRoot);

// 1. Watch only what we need to hot-reload (the shared packages) plus the root
//    node_modules. Watching the entire monorepo root makes Metro crawl the
//    635MB Python .venv + 851MB apps/web/node_modules + .next build output,
//    which pushes the cold-start bundle to ~200s. Scoping to packages/ + the
//    hoisted node_modules keeps the graph crawl fast while still resolving
//    @dawo/core and @dawo/tokens.
config.watchFolders = [
  path.resolve(monorepoRoot, "packages"),
  path.resolve(monorepoRoot, "node_modules"),
];

// 2. Resolve modules from the app first, then the monorepo root.
//    (Hierarchical lookup is intentionally LEFT ON — disabling it breaks
//    expo-router's virtual context modules, e.g. `expo-router/_ctx-shared`.
//    The nodeModulesPaths order above is enough to keep a single React copy.)
config.resolver.nodeModulesPaths = [
  path.resolve(projectRoot, "node_modules"),
  path.resolve(monorepoRoot, "node_modules"),
];

module.exports = config;
