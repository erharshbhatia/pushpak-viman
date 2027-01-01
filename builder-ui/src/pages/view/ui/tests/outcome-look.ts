/** How the Tests page marks a test's result: icon, colour, words and badge tone. */
import {
  CheckCircleIcon,
  CircleDashedIcon,
  WarningCircleIcon,
  XCircleIcon,
  type Icon,
} from "@phosphor-icons/react"

import type { Outcome } from "../../model/outcome"

interface OutcomeLook {
  icon: Icon
  className: string
  label: string
  tone: "success" | "danger" | "warning" | "muted"
}

export const OUTCOME_LOOK = {
  passed: { icon: CheckCircleIcon, className: "text-success", label: "Passed", tone: "success" },
  failed: { icon: XCircleIcon, className: "text-danger", label: "Failed", tone: "danger" },
  error: {
    icon: WarningCircleIcon,
    className: "text-warning",
    label: "Could not run",
    tone: "warning",
  },
  "not-run": {
    icon: CircleDashedIcon,
    className: "text-gray-400",
    label: "Not run",
    tone: "muted",
  },
} satisfies Record<Outcome, OutcomeLook>
