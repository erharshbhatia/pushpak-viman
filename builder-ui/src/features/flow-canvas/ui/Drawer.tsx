/**
 * The node details drawer, after n8n's node view: what the step does, its settings, where it
 * goes. Read-only: it opens over the canvas where there is no side panel (version, diff and the
 * chat's run view). The draft edits steps in its side panel instead.
 */
import { XIcon } from "@phosphor-icons/react"

import { nodesOf } from "@/entities/flow"
import type { StoryVocabulary } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"
import { Button } from "@/shared/ui/button"

import { describe } from "../model/describe"
import { groupOf, kindLabel, type FlowModel } from "../model/flow-model"
import { Icon, iconKey } from "./icons"

export interface DrawerProps {
  stepId: string
  spec: JsonObject
  model: FlowModel
  vocabulary: StoryVocabulary
  onClose: () => void
  onSelect: (stepId: string) => void
}

/** The open step's details over the canvas: what it does, its settings and where it goes. */
export function Drawer({ stepId, spec, model, vocabulary, onClose, onSelect }: DrawerProps) {
  const node = nodesOf(spec).get(stepId)

  if (!node) return null

  const { type } = node
  const group = groupOf(type)
  const d = describe({ node, spec, vocabulary })
  const exits = model.exits.get(stepId) ?? []
  const into = [...model.exits].flatMap(([from, list]) =>
    list.flatMap((e) => (e.target === stepId ? [{ from, e }] : [])),
  )
  const ending = model.endings.has(stepId)

  return (
    <aside className="drawer" aria-label="Step details">
      <header className={`drawer-head g-${type === "FAIL" ? "fail" : group}`}>
        <span className="drawer-icon">
          <Icon name={iconKey({ type, group, kind: "step" })} size={22} />
        </span>
        <div className="drawer-titles">
          <div className="drawer-kind">
            {kindLabel(type)}
            {model.spine.includes(stepId) ? " · on the main path" : ""}
            {ending ? " · ending" : ""}
          </div>
          <h2>{model.names.get(stepId) ?? stepId}</h2>
        </div>
        <Button variant="ghost" size="icon-sm" onClick={onClose} aria-label="Close">
          <XIcon aria-hidden="true" />
        </Button>
      </header>
      <div className="drawer-body">
        <section>
          <h3>What it does</h3>
          <p className="sentence">{d.sentence}</p>
          {textKeys(d.notes, (n) => n).map(([key, n]) => (
            <p key={key} className="note">
              {n}
            </p>
          ))}
        </section>
        {d.settings.length > 0 && (
          <section>
            <h3>Settings</h3>
            <dl className="settings">
              {textKeys(d.settings, (s) => s.label).map(([key, s]) => (
                <div key={key} className="setting">
                  <dt>{s.label}</dt>
                  <dd>
                    {s.text && <div className={s.quote ? "quote" : "plain"}>{s.text}</div>}
                    {s.chips && s.chips.length > 0 && (
                      <div className="chips">
                        {textKeys(s.chips, (c) => c).map(([chipKey, c]) => (
                          <span key={chipKey} className="chip">
                            {c}
                          </span>
                        ))}
                      </div>
                    )}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        )}
        <section>
          <h3>What happens next</h3>
          {exits.length === 0 && <p className="note">Nowhere: the conversation ends here.</p>}
          <ul className="exits">
            {exits.map((e) => (
              <li key={e.edgeId} className={e.failure ? "is-failure" : ""}>
                <span className="exit-words">{e.words}</span>
                <span className="exit-arrow">→</span>
                <Button variant="link" size="sm" onClick={() => onSelect(e.target)}>
                  {e.targetName}
                </Button>
                <span className="exit-tags">
                  {e.failure && <span className="tag red">failure</span>}
                  {e.loop && <span className="tag">↺ loop</span>}
                  {!e.drawnAs && <span className="tag muted">not drawn</span>}
                </span>
              </li>
            ))}
          </ul>
        </section>
        {into.length > 0 && (
          <section>
            <h3>Reached from</h3>
            <ul className="exits">
              {into.map(({ from, e }) => (
                <li key={e.edgeId} className={e.failure ? "is-failure" : ""}>
                  <Button variant="link" size="sm" onClick={() => onSelect(from)}>
                    {model.names.get(from) ?? from}
                  </Button>
                  <span className="exit-arrow">·</span>
                  <span className="exit-words">{e.words}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
        <section className="raw">
          <details>
            <summary>Show technical details</summary>
            <pre>{JSON.stringify(node.stored, null, 2)}</pre>
          </details>
        </section>
      </div>
    </aside>
  )
}
