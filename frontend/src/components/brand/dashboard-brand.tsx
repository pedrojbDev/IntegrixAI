import brandMark from "@/assets/plano-brasil-saude.jpg?no-inline"
import { cn } from "@/lib/utils"

export function DashboardBrand({ className }: { className?: string }) {
  return (
    <div className={cn("flex items-center gap-3", className)}>
      <img
        alt=""
        className="size-10 shrink-0 rounded-lg ring-1 ring-white/25"
        height={40}
        src={brandMark}
        width={40}
      />
      <p className="text-balance text-base font-semibold leading-tight tracking-tight">IA Plano Brasil Saúde</p>
    </div>
  )
}
