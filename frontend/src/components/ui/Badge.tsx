import React from 'react'

interface Props {
  children: React.ReactNode
  variant?: 'success' | 'danger' | 'warning' | 'info' | 'neutral'
  size?: 'sm' | 'md'
  className?: string
}

const variants = {
  success: 'bg-success-bg text-success',
  danger:  'bg-danger-bg text-danger',
  warning: 'bg-warning-bg text-warning',
  info:    'bg-info-bg text-info',
  neutral: 'bg-bg-3 text-ink-2 border border-border',
}

export default function Badge({ children, variant = 'neutral', size = 'sm', className }: Props) {
  return (
    <span className={`
      inline-flex items-center font-medium rounded-full
      ${size === 'sm' ? 'px-2 py-0.5 text-[11px]' : 'px-3 py-1 text-xs'}
      ${variants[variant as keyof typeof variants]}
      ${className || ''}
    `}>
      {children}
    </span>
  )
}
