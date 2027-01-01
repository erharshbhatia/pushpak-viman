/**
 * Who a live web chat runs as: the demo's test customers, one each, then someone with nothing on
 * record. The picker shows names and what is going on, never the key the chat is sent under.
 */
import { describedCustomers, type DescribedCustomer } from "@/entities/scenario"
import type { PreviewOptions } from "@/shared/api/builder/dto"

/** The demo customers a live chat can run as, each key once. */
export function liveCustomers(options: PreviewOptions | undefined): DescribedCustomer[] {
  if (!options) return []

  const seen = new Set<string>()

  return describedCustomers(options, {}).filter((customer) => {
    if (!customer.userKey || seen.has(customer.userKey)) return false

    seen.add(customer.userKey)

    return true
  })
}

/** The name the chat shows for someone who is not a demo customer. */
export const NEW_CUSTOMER = "A new customer"
