/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Base URL of the builder API as the browser calls it (default `/v1/builder`, proxied). */
  readonly VITE_BUILDER_API_BASE?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
