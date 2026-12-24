/** Twins that are live on a direct URL only — not listed on Digital Twins. */
export const HIDDEN_TWIN_PATHS = [
  "/digital-twins/methanol-heating-media",
  "/digital-twins/compressor",
] as const;

/** Full-viewport workflow tools (Streamlit / sim embeds) — skip site header/footer. */
export const EMBEDDED_WORKFLOW_PATHS = [
  "/engineering-workflow/pfd-to-equipment-list",
  "/engineering-workflow/pfd-to-hazop",
] as const;

export function isHiddenTwinPath(pathname: string | null | undefined) {
  if (!pathname) return false;
  return HIDDEN_TWIN_PATHS.some((path) => pathname === path || pathname.startsWith(`${path}/`));
}

export function isEmbeddedWorkflowPath(pathname: string | null | undefined) {
  if (!pathname) return false;
  return EMBEDDED_WORKFLOW_PATHS.some(
    (path) => pathname === path || pathname.startsWith(`${path}/`),
  );
}
