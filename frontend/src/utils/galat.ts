/** The API's error text for a toast, or `cadangan` (FastAPI's 422 `detail` is a list, not text). */
export function detailGalat(e: unknown, cadangan: string): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
  return typeof detail === 'string' && detail ? detail : cadangan
}
