// Adaptado de shadcn/ui Button (MIT). Ver THIRD_PARTY.md.
import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { Slot } from "radix-ui"
import { cn } from "@/lib/utils"

const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-xl text-sm font-semibold transition-colors disabled:opacity-45 disabled:pointer-events-none",
  {variants:{
    variant:{
      default:"bg-primary text-white hover:bg-violet-700",
      outline:"bg-white border border-zinc-200 text-zinc-700 hover:bg-zinc-50",
      ghost:"hover:bg-violet-100 hover:text-violet-800"
    },
    size:{default:"h-11 px-4",icon:"size-10",sm:"h-9 px-3"}
  },defaultVariants:{variant:"default",size:"default"}}
)
export function Button({className,variant,size,asChild=false,...props}:
  React.ComponentProps<"button"> & VariantProps<typeof buttonVariants> & {asChild?:boolean}) {
  const Comp = asChild ? Slot.Root : "button"
  return <Comp data-slot="button" className={cn(buttonVariants({variant,size,className}))} {...props}/>
}
