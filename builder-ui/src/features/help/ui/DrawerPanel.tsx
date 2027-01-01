/**
 * The help drawer's content (loaded lazily): the entry a ref resolves to, its fields when it
 * is a heading, and "Open in Guide" for the full page in a new tab. Links inside the text
 * open in the drawer too, so reading never leaves the page underneath.
 */

import { XIcon } from "@phosphor-icons/react"

import { focusOnMount } from "@/shared/lib/focus-on-mount"
import { Button } from "@/shared/ui/button"

import { helpHref } from "../lib/refs"
import { childrenOf, resolveRef, type Resolved } from "../model/content"
import type { HelpRef } from "../model/types"
import { EntryBody, HelpNav, RichText } from "./render"

/** The drawer's content for one ref: its entry, the entry's fields, and "Open in Guide". */
export default function DrawerPanel({
  at,
  onNavigate,
  onClose,
}: {
  at: HelpRef
  onNavigate: (ref: HelpRef) => void
  onClose: () => void
}) {
  const found = resolveRef(at)
  const shown = shownRef(found)
  const children = found?.entry ? childrenOf(found.topic, found.entry.anchor) : []
  const shownKey = shown ? `${shown.topic}#${shown.anchor ?? ""}` : ""

  return (
    <HelpNav.Provider value={onNavigate}>
      <header className="help-drawer-header">
        <div>
          <div className="muted">{found?.topic.title ?? "Help"}</div>
          {/* Keyed by the entry, so each one shown mounts its heading and takes the focus:
              announced, and reachable from the keyboard. */}
          <h2
            key={shownKey}
            ref={focusOnMount}
            tabIndex={-1}
            data-testid="help-drawer-title"
            data-anchor={shown?.anchor ?? ""}
            data-topic={shown?.topic ?? ""}
          >
            {found?.entry?.title ?? found?.topic.title ?? "Not found"}
          </h2>
        </div>
        <Button variant="ghost" size="icon-sm" aria-label="Close help" onClick={onClose}>
          <XIcon aria-hidden="true" />
        </Button>
      </header>
      <div className="help-drawer-body">
        {!found && <p>No guide entry for {at.topic}.</p>}
        {found && !found.exact && at.anchor && (
          <p className="muted" data-testid="help-fallback">
            No entry for <code>{at.anchor}</code>; showing the closest one.
          </p>
        )}
        {found && !found.entry && (
          <>
            <p>
              <RichText text={found.topic.summary} />
            </p>
            <ul>
              {found.topic.entries.flatMap((e) =>
                e.level === 2
                  ? [
                      <li key={e.anchor}>
                        <a
                          href={helpHref({ topic: found.topic.id, anchor: e.anchor })}
                          onClick={(event) => {
                            event.preventDefault()
                            onNavigate({ topic: found.topic.id, anchor: e.anchor })
                          }}
                        >
                          {e.title}
                        </a>
                      </li>,
                    ]
                  : [],
              )}
            </ul>
          </>
        )}
        {found?.entry && <EntryBody entry={found.entry} />}
        {children.map((child) => (
          <section key={child.anchor} className="help-entry level-3">
            <h3>{child.title}</h3>
            <EntryBody entry={child} />
          </section>
        ))}
      </div>
      {shown && (
        <footer className="help-drawer-footer">
          <a href={helpHref(shown)} target="_blank" rel="noreferrer" data-testid="help-open-guide">
            Open in Guide ↗
          </a>
        </footer>
      )}
    </HelpNav.Provider>
  )
}

/** What the drawer shows: the entry it landed on, else the topic; null when none was found. */
function shownRef(found: Resolved | null): HelpRef | null {
  if (!found) return null

  return found.entry
    ? { topic: found.topic.id, anchor: found.entry.anchor }
    : { topic: found.topic.id }
}
