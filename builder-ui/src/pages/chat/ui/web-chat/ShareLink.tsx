/** A saved chat's view-only link, to copy or open. */
import { useState } from "react"

import { routes } from "@/shared/config/routes"
import { Button, buttonVariants } from "@/shared/ui/button"
import { Input } from "@/shared/ui/input"

/** The link's whole address. */
function linkTo(token: string): string {
  return `${window.location.origin}${routes.sharedChat(token)}`
}

/** "Copy link", saying whether it was copied; `name` tells one saved chat's button from another's. */
export function CopyLinkButton({ token, name }: { token: string; name?: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle")
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(linkTo(token))
      setState("copied")
    } catch {
      setState("failed")
    }
  }

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        aria-label={name ? `Copy the link to ${name}` : undefined}
        onClick={() => void copy()}
        onBlur={() => setState("idle")}
      >
        {state === "copied" ? "Copied" : "Copy link"}
      </Button>
      <output className={state === "failed" ? "text-xs leading-xs text-danger-text" : "sr-only"}>
        {state === "copied" && "Link copied"}
        {state === "failed" && "Could not copy: open the link and copy its address"}
      </output>
    </>
  )
}

/** The link in a field, with Copy and Open. */
export function ShareLink({ token }: { token: string }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Input
        readOnly
        aria-label="View-only link"
        data-testid="share-link"
        value={linkTo(token)}
        onFocus={(event) => event.target.select()}
        className="min-w-[200px] flex-1 font-regular"
      />
      <CopyLinkButton token={token} />
      <a
        href={routes.sharedChat(token)}
        target="_blank"
        rel="noopener noreferrer"
        className={buttonVariants({ variant: "ghost", size: "sm" })}
      >
        Open link
      </a>
    </div>
  )
}
