import Link from "next/link";
import { ChevronRight } from "lucide-react";

export type Crumb = { label: string; href?: string };

/** Shows where the person is. The last crumb is the current page and is not a link. */
export function Breadcrumbs({ items }: { items: Crumb[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-4">
      <ol className="flex flex-wrap items-center gap-1 text-small text-muted">
        {items.map((item, index) => {
          const last = index === items.length - 1;
          return (
            <li key={`${item.label}-${index}`} className="flex min-w-0 items-center gap-1">
              {item.href && !last
                ? <Link href={item.href} className="inline-flex min-h-11 items-center rounded-md px-1 font-medium transition-colors hover:text-ink">{item.label}</Link>
                : <span aria-current={last ? "page" : undefined} className={last ? "truncate px-1 font-mono text-ink" : "px-1"}>{item.label}</span>}
              {!last && <ChevronRight className="size-3.5 text-faint" aria-hidden />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
