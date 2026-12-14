import { ButtonHTMLAttributes, ReactNode } from 'react'
import Spinner from './Spinner'

interface Props extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'outline' | 'ghost' | 'danger'
  size?: 'sm' | 'md' | 'lg'
  loading?: boolean
  children: ReactNode
}

const variants = {
  primary: 'bg-accent text-white hover:bg-accent/90 disabled:opacity-50',
  outline: 'bg-transparent border border-border-2 text-ink-2 hover:bg-bg-3 disabled:opacity-50',
  ghost:   'bg-transparent text-ink-2 hover:bg-bg-3 disabled:opacity-50',
  danger:  'bg-danger text-white hover:bg-danger/90 disabled:opacity-50',
}

const sizes = {
  sm: 'px-3 py-1.5 text-xs rounded-lg',
  md: 'px-4 py-2.5 text-sm rounded-[10px]',
  lg: 'px-5 py-3 text-sm rounded-[10px] w-full',
}

export default function Button({
  variant = 'primary', size = 'md', loading, children, disabled, className = '', ...props
}: Props) {
  return (
    <button
      {...props}
      disabled={disabled || loading}
      className={`
        inline-flex items-center justify-center gap-2 font-medium
        transition-[background-color,border-color,color,opacity,transform] duration-150 cursor-pointer
        disabled:cursor-not-allowed
        ${variants[variant]} ${sizes[size]} ${className}
      `}
    >
      {loading && <Spinner size="sm" />}
      {children}
    </button>
  )
}