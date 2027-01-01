/**
 * A random v4 UUID that also works on plain-HTTP pages. `crypto.randomUUID` exists only in secure
 * contexts (HTTPS or localhost), so a console served over HTTP on an IP address has none and the
 * pages that mint ids would crash; `crypto.getRandomValues` is available in every context.
 */
import { defined } from "@/shared/lib/defined"

export function randomUuid(
  cryptoApi: Pick<Crypto, "getRandomValues"> & Partial<Pick<Crypto, "randomUUID">> = crypto,
): string {
  if (typeof cryptoApi.randomUUID === "function") return cryptoApi.randomUUID()

  const bytes = cryptoApi.getRandomValues(new Uint8Array(16))

  bytes[6] = (defined(bytes[6], "bytes[6]") & 0x0f) | 0x40 // version 4
  bytes[8] = (defined(bytes[8], "bytes[8]") & 0x3f) | 0x80 // RFC 4122 variant
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")

  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}
