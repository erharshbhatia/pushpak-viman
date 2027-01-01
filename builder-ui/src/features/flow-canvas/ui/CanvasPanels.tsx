/**
 * The flow canvas's small panels: "Start here" on an empty draft, the usual failure, the legend,
 * and the layout numbers (a development aid only).
 */
import { GROUP_LABEL, type Group } from "../model/flow-model"
import { NAME_PX, nameScaleAt, type Metrics } from "../model/metrics"
import { Icon } from "./icons"

const LEGEND: readonly Group[] = [
  "talk",
  "lookup",
  "act",
  "decide",
  "wait",
  "ai",
  "reuse",
  "finish",
  "person",
]

/** An empty draft's first hint: drag a step onto the canvas. */
export function StartHere() {
  return (
    <div className="flow-start-here" data-testid="canvas-start-here" role="note">
      <strong>▶ Start here</strong>
      <span>
        Drag a step from the list on the left onto the canvas. The first step you place is where the
        conversation starts.
      </span>
    </div>
  )
}

/** Where failures usually go, and how many failure exits are folded into the red badges. */
export function FailPanel(props: {
  failure: { targetName: string; steps: number }
  hiddenExits: number
  showAll: boolean
}) {
  const { failure, hiddenExits, showAll } = props

  return (
    <div className="panel fail-panel">
      <span className="fail-dot">!</span>
      <div>
        <b>If anything fails:</b> usually → {failure.targetName}{" "}
        <span className="muted">({failure.steps} steps)</span>
        <div className="muted small">
          {hiddenExits} failure exits are folded into the red badges
          {showAll ? " — all drawn now" : ""}. Hover a badge for the list.
        </div>
      </div>
    </div>
  )
}

/** The kinds of step, each with its colour and icon. */
export function Legend() {
  return (
    <div className="legend panel">
      {LEGEND.map((g) => (
        <span key={g} className={`legend-item g-${g}`}>
          <span className="legend-swatch">
            <Icon name={g} size={12} />
          </span>
          {GROUP_LABEL[g]}
        </span>
      ))}
    </div>
  )
}

/** The layout numbers ("quality bar"), shown in development only. */
export function LayoutNumbers(props: {
  metrics: Metrics
  /** Screen px from the right (clear of the drawer), or undefined. */
  right: number | undefined
  /** The room the layout was laid out for ("WxH"), or null for the assumed window. */
  room: string | null
  stages: number
  collapsed: number
  rows: number
  fitZoom: number | null
}) {
  const { metrics: m, right, room, stages, collapsed, rows, fitZoom } = props

  return (
    <div
      className="panel metrics"
      style={right === undefined ? undefined : { right }}
      data-testid="flow-metrics"
    >
      <div className="metrics-title">Layout numbers (development only)</div>
      <table>
        <tbody>
          <tr>
            <td>Nodes drawn (steps + end markers)</td>
            <td>
              {m.drawnNodes} ({m.stepNodes} + {m.endNodes})
            </td>
          </tr>
          <tr className={m.edgesPerNode <= 1.2 ? "ok" : "warn"}>
            <td>Drawn edges per node</td>
            <td>
              {m.edgesPerNode.toFixed(2)} <span className="muted">({m.drawnEdges} edges)</span>
            </td>
          </tr>
          <tr className={m.spineCrossings === 0 ? "ok" : "warn"}>
            <td>Crossings: main path · all</td>
            <td>
              {m.spineCrossings} · {m.crossings}
            </td>
          </tr>
          <tr className={m.overlaps === 0 ? "ok" : "warn"}>
            <td>Overlaps · label collisions</td>
            <td>
              {m.overlaps} · {m.labelOverlaps}
            </td>
          </tr>
          <tr>
            <td>Fit zoom laid out for {room ? room.replace("x", "×") : "1600×1000"}</td>
            <td>
              {(m.fitZoom * 100).toFixed(0)}%{" "}
              <span className="muted">
                → names {(NAME_PX * nameScaleAt(m.fitZoom) * m.fitZoom).toFixed(1)} px
              </span>
            </td>
          </tr>
          {stages > 0 && (
            <tr>
              <td>Stages · collapsed</td>
              <td>
                {stages} · {collapsed}
              </td>
            </tr>
          )}
          <tr>
            <td>Rows · loops drawn/badged</td>
            <td>
              {rows || 1} · {m.loopLines}/{m.loopBadges}
            </td>
          </tr>
          {fitZoom !== null && (
            <tr>
              <td>Fit here</td>
              <td>{(fitZoom * 100).toFixed(0)}%</td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  )
}
