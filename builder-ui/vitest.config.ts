import path from "node:path"

import { defineConfig } from "vitest/config"

export default defineConfig({
  // `@/` → src/, as in vite.config.ts and tsconfig.json.
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  test: {
    include: ["tests/unit/**/*.test.{ts,tsx}", "tests/*.test.ts"],
    environment: "node",
    // The full suite runs many files at once, so a jsdom render that takes under a second alone
    // can wait well past the 5 s default.
    testTimeout: 20_000,
    setupFiles: ["tests/unit/setup.ts"],
    // Node 25 turns on its own `localStorage`, an empty stub without a storage file, which hides
    // jsdom's. Off, the jsdom tests get jsdom's storage on every Node version.
    execArgv: ["--no-experimental-webstorage"],
  },
})
