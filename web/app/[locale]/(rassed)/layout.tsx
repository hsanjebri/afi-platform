import type { ReactNode } from "react";
import { ConsoleShell } from "@/components/console-shell";
import { RassedNav } from "@/components/rassed-tabs";

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <ConsoleShell area="rassed" screens={<RassedNav />}>
      {children}
    </ConsoleShell>
  );
}
