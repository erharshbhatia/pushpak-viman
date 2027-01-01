/**
 * `findBy…` and `waitFor` wait 1 s by default; the full suite runs many files at once, so a
 * render that takes well under a second alone can take longer there.
 */
import { configure } from "@testing-library/react"

configure({ asyncUtilTimeout: 5_000 })
