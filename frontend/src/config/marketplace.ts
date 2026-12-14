
export const DEFAULT_MARKETPLACE = 'tiktok'

export const MARKETPLACES: { value: string; label: string; pendek: string }[] = [
  { value: 'tiktok',    label: 'TikTok Shop', pendek: 'TikTok' },
  { value: 'shopee',    label: 'Shopee',      pendek: 'Shopee' },
  { value: 'lazada',    label: 'Lazada',      pendek: 'Lazada' },
]

export const LABEL_MP: Record<string, string> = Object.fromEntries(MARKETPLACES.map((m) => [m.value, m.label]))
export const LABEL_MP_PENDEK: Record<string, string> = Object.fromEntries(MARKETPLACES.map((m) => [m.value, m.pendek]))
