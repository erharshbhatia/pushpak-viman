/**
 * What dialogs, alert dialogs and sheets share: a
 * dark navy backdrop at 36% with no blur, and a white panel with 12px corners and a deep shadow.
 */
export const overlayBackdrop =
  "fixed inset-0 isolate z-50 bg-gray-900/36 duration-160 ease-out data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0"

export const dialogSurface =
  "fixed top-1/2 left-1/2 z-50 w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 rounded-lg bg-surface text-text shadow-[0_24px_48px_#1018283d] duration-160 ease-out outline-none data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95"
