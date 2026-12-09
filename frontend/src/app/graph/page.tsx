"use client";

import Link from "next/link";
import { Plus } from "lucide-react";
import { CaseGraph } from "@/components/graph/CaseGraph";
import { Breadcrumbs } from "@/components/workspace/Breadcrumbs";
import { PageHeader, WorkspacePage, WorkspaceShell } from "@/components/workspace/WorkspaceShell";
import { Button } from "@/components/ui/button";

export default function GraphPage() {
  return (
    <WorkspaceShell>
      <WorkspacePage className="max-w-7xl">
        <Breadcrumbs items={[{ label: "My cases", href: "/investigations" }, { label: "Graph" }]} />
        <PageHeader eyebrow="Graph" title="How your cases connect" description="Cases that share sources, organisations or wording are joined by a line. Use it to spot repeated claims and to see what you have already checked. A link is a suggestion for you to confirm, not a finding."
          actions={<Button asChild variant="outline"><Link href="/investigate"><Plus /> Check a claim</Link></Button>} />
        <CaseGraph />
      </WorkspacePage>
    </WorkspaceShell>
  );
}
