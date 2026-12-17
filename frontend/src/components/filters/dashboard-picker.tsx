import { Check, ChevronDown } from "lucide-react"
import { useId, useRef } from "react"

import { Button } from "@/components/ui/button"
import type { DashboardFilterOption } from "@/types/dashboard"

type DashboardPickerProps = {
  label: string
  title: string
  value: string
  valueLabel: string
  options: DashboardFilterOption[]
  status: "pending" | "error" | "success"
  emptyMessage: string
  disabled?: boolean
  onSelect: (id: string) => void
}

export function DashboardPicker({
  label, title, value, valueLabel, options, status, emptyMessage, disabled, onSelect,
}: DashboardPickerProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const id = useId()

  return (
    <div className="min-w-0 space-y-1.5">
      <span id={`${id}-label`} className="text-xs font-medium text-muted-foreground">{label}</span>
      <Button
        aria-labelledby={`${id}-label ${id}-value`}
        aria-haspopup="dialog"
        className="w-full min-w-0 justify-between text-left font-normal"
        disabled={disabled}
        onClick={() => dialog.current?.showModal()}
        type="button"
        variant="outline"
      >
        <span id={`${id}-value`} className="min-w-0 truncate" title={valueLabel}>{valueLabel}</span>
        <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      </Button>
      <dialog
        ref={dialog}
        aria-labelledby={`${id}-title`}
        className="m-auto w-[calc(100%-2rem)] max-w-md rounded-xl border bg-card p-5 text-foreground shadow-xl backdrop:bg-black/60"
      >
        <h2 id={`${id}-title`} className="mb-3 text-lg font-semibold">{title}</h2>
        <div className="max-h-[50vh] overflow-y-auto">
          {options.length ? (
            <ul className="space-y-1">
              {options.map((option) => (
                <li key={option.id}>
                  <Button
                    aria-pressed={value === option.id}
                    className="h-auto min-h-10 w-full justify-between gap-3 whitespace-normal text-left"
                    variant={value === option.id ? "secondary" : "ghost"}
                    type="button"
                    onClick={() => {
                      dialog.current?.close()
                      onSelect(option.id)
                    }}
                  >
                    <span className="min-w-0 break-words">{option.name}</span>
                    {value === option.id ? <Check className="h-4 w-4 shrink-0" aria-hidden="true" /> : null}
                  </Button>
                </li>
              ))}
            </ul>
          ) : null}
          <p role="status" className="px-1 py-2 text-sm text-muted-foreground empty:hidden">
            {status === "pending" ? "Carregando opções…" : null}
            {status === "error" ? "Não foi possível atualizar a lista. Use Atualizar no painel para tentar novamente." : null}
            {status === "success" && !options.length ? emptyMessage : null}
          </p>
        </div>
        <div className="mt-4 flex justify-end">
          <Button type="button" variant="outline" onClick={() => dialog.current?.close()}>Fechar</Button>
        </div>
      </dialog>
    </div>
  )
}
