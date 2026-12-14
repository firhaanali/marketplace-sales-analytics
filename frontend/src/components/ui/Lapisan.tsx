import type { HTMLAttributes } from 'react'
import { createPortal } from 'react-dom'

/**
 * Full-screen modal overlay rendered into <body>. Rendered in place, the page's layout leaks into it:
 * a `space-y-*` parent gives it a top margin (the overlay then starts 20px down and the topbar shows above it),
 * and a transformed ancestor would make `fixed` relative to that ancestor instead of the screen.
 */
export default function Lapisan(props: HTMLAttributes<HTMLDivElement>) {
  return createPortal(<div {...props} />, document.body)
}
