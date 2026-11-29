/** E-04/E-05: a failed query must never look like an empty result. */
export function QueryError({ error, prefix = "No se pudo cargar" }: { error: unknown; prefix?: string }) {
  if (!error) return null;
  const message = error instanceof Error ? error.message : String(error);
  return (
    <p role="alert" className="text-sm text-destructive">
      {prefix}: {message}
    </p>
  );
}

export function ActionError({ error }: { error: unknown }) {
  if (!error) return null;
  const message = error instanceof Error ? error.message : String(error);
  return (
    <p role="alert" className="text-sm text-destructive">
      {message}
    </p>
  );
}
