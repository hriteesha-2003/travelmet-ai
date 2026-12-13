/** Shown while a lazily loaded page's code downloads. */
export function PageLoading() {
  return (
    <p role="status" className="p-10 text-center text-ink-600">
      Loading…
    </p>
  );
}
