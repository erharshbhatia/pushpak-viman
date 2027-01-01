import "./app/styles/builder.css"
import "./app/styles/builder-inline.css"
import "./app/styles/console.css"
import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import { App } from "./app/App"

const root = document.getElementById("root")

if (!root) throw new Error("index.html has no #root")

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
