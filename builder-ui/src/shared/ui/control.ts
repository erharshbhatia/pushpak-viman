/**
 * The look every text control shares (Input, Textarea, Select trigger, InputGroup), from the
 * form controls: a strong border on white, a
 * cobalt border with a 3px light-blue ring on focus, a red border with a pale red ring when
 * invalid, and a grey fill when disabled.
 */
export const controlSurface =
  "rounded-md border border-border-strong bg-surface text-base text-text transition-[color,background-color,border-color,box-shadow] duration-120 ease-out outline-none"

export const controlFocus =
  "focus-visible:border-primary focus-visible:ring-3 focus-visible:ring-blue-100"

export const controlInvalid =
  "aria-invalid:border-danger aria-invalid:ring-3 aria-invalid:ring-danger-bg"

export const controlDisabled =
  "disabled:cursor-not-allowed disabled:border-border disabled:bg-subtle disabled:text-text-tertiary"

export const controlPlaceholder = "placeholder:text-text-tertiary"
