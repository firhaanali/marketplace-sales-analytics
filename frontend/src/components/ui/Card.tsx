import { ReactNode } from 'react'

interface Props {
  children: ReactNode
  className?: string
  accent?: string
}

export function Card({ children, className = '', accent }: Props) {
  return (
    <div
      className={`h-full bg-bg-2 border border-border rounded-[10px] overflow-hidden ${className}`}
      style={accent ? { borderTop: `2px solid ${accent}` } : undefined}
    >
      {children}
    </div>
  )
}

interface SectionProps {
  children: ReactNode
  className?: string
}

export function CardHeader({ children, className = '' }: SectionProps) {
  return (
    <div
      className={`px-4 py-3 sm:px-5 border-b border-border flex items-center gap-2 ${className}`}
    >
      {children}
    </div>
  )
}

export function CardBody({ children, className = '' }: SectionProps) {
  return (
    <div className={`p-4 sm:p-5 ${className}`}>
      {children}
    </div>
  )
}