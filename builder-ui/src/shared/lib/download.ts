/** A text file the browser should save. */
export interface TextFile {
  filename: string
  text: string
  /** The file's MIME type, e.g. `application/yaml`. */
  type: string
}

/** Hand a text file to the browser as a download (a temporary link, clicked and removed). */
export function downloadText({ filename, text, type }: TextFile): void {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const link = document.createElement("a")

  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
