import Link from "next/link";
import { ChevronRight } from "lucide-react";

export type Crumb = { label: string; href?: string };

/** Shows where the person is. The last crumb is the current page and is not a link. */
export function Breadcrumbs({ items }: { items: Crumb[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-5">
      <ol className="flex flex-wrap items-center gap-1.5 text-sm text-muted">
        {items.map((item, index) => {
          const last = index === items.length - 1;
          return (
            <li key={`${item.label}-${index}`} className="flex min-w-0 items-center gap-1.5">
              {item.href && !last
                ? <Link href={item.href} className="inline-flex min-h-11 items-center font-medium hover:text-ink hover:underline">{item.label}</Link>
                : <span aria-current={last ? "page" : undefined} className={last ? "truncate font-mono text-ink" : undefined}>{item.label}</span>}
              {!last && <ChevronRight className="size-3.5 text-faint" aria-hidden />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
