import type { ReactNode } from "react";
import { ConsoleShell } from "@/components/console-shell";
import { RassedTabs } from "@/components/rassed-tabs";

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <ConsoleShell area="rassed">
      <RassedTabs />
      {children}
    </ConsoleShell>
  );
}
