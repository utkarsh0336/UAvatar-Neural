import { Sparkles } from 'lucide-react'

export function BrandMark({ size = 44 }: { size?: number }) {
  return (
    <span className="grid shrink-0 place-items-center rounded-full bg-gradient-to-br from-accent-blue to-accent-cyan text-white"
      style={{ width: size, height: size }} aria-hidden="true">
      <Sparkles size={size * 0.48} />
    </span>
  )
}

export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <BrandMark />
      {!compact && (
        <div>
          <div className="text-[17px] font-bold leading-tight text-white">UAvatar</div>
          <div className="text-[10px] font-medium tracking-[0.16em] text-muted">AI NANCY PLATFORM</div>
        </div>
      )}
    </div>
  )
}
