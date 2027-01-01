/**
 * The test customer a test chat's setup starts with: the described customers, the ones
 * made for this workflow first, "Show all customers" for the rest, and the one picked.
 */
import { useMemo, useState } from "react"

import {
  customerKey,
  defaultCustomer,
  describedCustomers,
  shownCustomers,
  type DescribedCustomer,
} from "@/entities/scenario"
import type { PreviewOptions } from "@/shared/api/builder/dto"
import type { JsonObject } from "@/shared/lib/json"

/** The customer a restarted chat carried over: its fixture and user key, when it had one. */
export interface CarriedCustomer {
  fixture?: string | null
  userKey?: string | null
}

interface InitialCustomerInput {
  all: readonly DescribedCustomer[]
  first: DescribedCustomer | null
  carried: CarriedCustomer | undefined
}

/** The customer first picked: the one carried over, else the first made for this workflow. */
function initialCustomer({ all, first, carried }: InitialCustomerInput): string {
  if (carried?.fixture) {
    const { fixture, userKey } = carried

    return (
      all.find((c) => c.fixture === fixture && c.userKey === userKey)?.key ??
      customerKey({ fixture, userKey: userKey ?? "" })
    )
  }

  return first ? first.key : ""
}

interface UseSetupCustomerInput {
  options: PreviewOptions
  spec: JsonObject
  carried: CarriedCustomer | undefined
}

/** The setup's customer picker: every customer, the ones shown, and the fixture and key picked. */
export function useSetupCustomer({ options, spec, carried }: UseSetupCustomerInput) {
  const all = useMemo(() => describedCustomers(options, spec), [options, spec])
  const first = defaultCustomer(all)
  const [showAll, setShowAll] = useState(false)
  const [customer, setCustomer] = useState(() => initialCustomer({ all, first, carried }))
  const picked = all.find((c) => c.key === customer) ?? null
  // A customer the options no longer list (carried over from a running chat) is still sent as it was.
  const [keptFixture = "", keptUser = ""] = customer.split("|")
  const fixture = picked?.fixture ?? keptFixture
  const userKey = picked?.userKey ?? keptUser
  const shown = shownCustomers(all, showAll || (picked !== null && picked.relevant !== true))

  return { all, first, showAll, setShowAll, customer, setCustomer, fixture, userKey, shown }
}
