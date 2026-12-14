import type { Config } from 'tailwindcss'

// Token warna di index.css berupa kanal RGB → opasitas Tailwind bekerja dan
// didukung semua browser (color-mix baru ada di Chrome 111 / iOS 16.2).
const tema = (nama: string) => `rgb(var(--${nama}) / <alpha-value>)`

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  // Dark mode via class on <html>
  darkMode: 'class',
  theme: {
    extend: {
      fontFamily: {
        display: ['"DM Serif Display"', 'serif'],
        body:    ['"DM Sans"', 'sans-serif'],
      },
      // Warna tema = CSS var (berganti saat dark mode). `var(--x)` polos membuat
      // Tailwind TIDAK menghasilkan kelas ber-opasitas (bg-accent/10,
      // border-danger/30, bg-bg/80, …) — 385 pemakaian di src diam-diam tanpa
      // CSS, sehingga sorotan, bingkai, dan latar semi-transparan hilang dan
      // bar yang menempel (topbar, menu bawah HP) tembus pandang. Kanal RGB +
      // <alpha-value> membuat opasitas bekerja; tanpa modifier = warna penuh.
      colors: {
        bg:      { DEFAULT: tema('bg'),      2: tema('bg-2'),     3: tema('bg-3') },
        border:  { DEFAULT: tema('border'),  2: tema('border-2') },
        ink:     { DEFAULT: tema('ink'),     2: tema('ink-2'),    3: tema('ink-3') },
        accent:  { DEFAULT: tema('accent'),  2: tema('accent-2') },
        success: { DEFAULT: tema('success'), bg: tema('success-bg') },
        danger:  { DEFAULT: tema('danger'),  bg: tema('danger-bg') },
        warning: { DEFAULT: tema('warning'), bg: tema('warning-bg') },
        info:    { DEFAULT: tema('info'),    bg: tema('info-bg') },
      },
      borderRadius: {
        DEFAULT: '10px',
        lg: '16px',
      },
    },
  },
  plugins: [],
} satisfies Config
