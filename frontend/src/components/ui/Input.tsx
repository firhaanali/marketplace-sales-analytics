import { InputHTMLAttributes, forwardRef } from 'react'

interface Props extends InputHTMLAttributes<HTMLInputElement> {
  label?: string
  error?: string
  hint?: string
}

const Input = forwardRef<HTMLInputElement, Props>(
  ({ label, error, hint, className = '', ...props }, ref) => (
    <div className="flex flex-col gap-1.5">
      {label && (
        <label className="text-xs font-medium text-ink-3">
          {label}
        </label>
      )}

      <input
        ref={ref}
        {...props}
        className={`
          w-full min-h-[42px] px-3 py-2 text-sm rounded-[10px] bg-bg-3
          border transition-colors outline-none
          ${error
            ? 'border-danger text-danger placeholder:text-danger/50'
            : 'border-border-2 text-ink placeholder:text-ink-3'}
          ${className}
        `}
      />

      {error && (
        <p className="text-xs text-danger leading-relaxed break-words">
          {error}
        </p>
      )}

      {hint && !error && (
        <p className="text-xs text-ink-3 leading-relaxed break-words">
          {hint}
        </p>
      )}
    </div>
  )
)

Input.displayName = 'Input'
export default Input