interface Props {
  size?: 'sm' | 'md' | 'lg'
  className?: string
}

const sizes = {
  sm: 'w-3.5 h-3.5 border-[1.5px]',
  md: 'w-5 h-5 border-2',
  lg: 'w-7 h-7 border-2',
}

export default function Spinner({ size = 'md', className = '' }: Props) {
  return (
    <div className={`
      rounded-full border-border-2 border-t-accent
      animate-spin ${sizes[size]} ${className}
    `} />
  )
}