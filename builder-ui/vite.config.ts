import path from "node:path"

import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig, loadEnv } from "vite"

/** `@/` points at `src/` (tsconfig.json `paths` and vitest.config.ts say the same). */
const alias = { "@": path.resolve(import.meta.dirname, "src") }

/**
 * Entity and feature slices run no code at import time beyond building their own values, so the
 * bundler may follow a slice's `index.ts` re-exports to the module each import uses. Without this
 * it counts every module a slice re-exports as a dependency of each importer, and a lazy tab that
 * needs one helper loads the whole slice. Style sheets keep their side effect.
 */
const PURE_SLICES = /\/src\/(entities|features)\//

function moduleSideEffects(id: string): boolean {
  return !PURE_SLICES.test(id) || id.endsWith(".css")
}

/**
 * The builder API is local-only (engine/entrypoints/api/local_only.py): it refuses forwarding
 * headers and a non-loopback Host. Vite's proxy sends neither (no `xfwd`, `changeOrigin: false`
 * keeps Host at 127.0.0.1:<vite port>), so `/v1/builder` is proxied same-origin and the page
 * needs no CORS configuration. `/v1/chat` (the test chat) is proxied the same way.
 * VITE_ENGINE_API names the engine-api to proxy to.
 */
export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), "VITE_"), ...process.env }
  const target = env.VITE_ENGINE_API ?? "http://127.0.0.1:8080"

  return {
    plugins: [react(), tailwindcss()],
    resolve: { alias },
    server: {
      host: "127.0.0.1",
      proxy: {
        "/v1/builder": { target, changeOrigin: false, xfwd: false },
        // The chat API, same rules: same-origin for the page, no forwarding headers.
        "/v1/chat": { target, changeOrigin: false, xfwd: false },
      },
    },
    build: { chunkSizeWarningLimit: 4096, rolldownOptions: { treeshake: { moduleSideEffects } } },
  }
})
