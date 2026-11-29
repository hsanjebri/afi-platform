import type { ReactNode } from "react";
import { ConsoleShell } from "@/components/console-shell";
import { DalilaNav } from "@/components/dalila-nav";

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <ConsoleShell area="dalila" screens={<DalilaNav />}>
      {children}
    </ConsoleShell>
  );
}
