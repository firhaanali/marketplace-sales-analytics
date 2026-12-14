export function hasilHargaPeluang(marketplace: string, data: unknown, sku: string): boolean {
  if (!data || typeof data !== 'object') return false
  const result = data as Record<string, unknown>
  if (marketplace === 'lazada') return result.status === 'ok' && result.updated === 1
  if (marketplace !== 'tiktok' || !Array.isArray(result.results) || result.results.length !== 1) return false
  const item = result.results[0]
  return item != null && typeof item === 'object' && item.status === 'ok' &&
    Array.isArray(item.skus) && item.skus.length === 1 && item.skus[0]?.seller_sku === sku
}
