import { Slot } from "radix-ui";
import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

// One action hierarchy: primary (lime, once per view), dark (strong secondary), outline, ghost, link.
// "glass" is the outline for night surfaces. Every control is at least 44px tall.
export const buttonVariants = cva(
  "inline-flex min-h-11 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-md text-small font-semibold transition-[background-color,color,border-color,transform,box-shadow] duration-150 ease-out active:scale-[.97] disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "bg-brand text-ink shadow-[inset_0_-1px_0_rgb(0_0_0/12%),0_0_0_1px_rgb(0_0_0/6%)] hover:bg-brand-strong",
        glass: "border border-white/20 bg-white/5 text-white hover:bg-white/10",
        dark: "bg-ink text-white hover:bg-ink-soft",
        outline: "border border-line-strong bg-surface text-ink shadow-card hover:bg-subtle",
        ghost: "text-ink-soft hover:bg-subtle",
        link: "h-auto min-h-11 p-0 text-brand-ink underline-offset-4 hover:underline",
      },
      size: { sm: "h-9 px-3.5", md: "h-11 px-5", lg: "h-12 px-6 text-[15px]", icon: "size-11" },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);

export function Button({ className, variant, size, asChild = false, ...props }: ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot.Root : "button";
  return <Comp className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}
