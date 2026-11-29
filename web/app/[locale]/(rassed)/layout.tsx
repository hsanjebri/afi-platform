import type { ReactNode } from "react";
import { ConsoleShell } from "@/components/console-shell";
import { RassedNav } from "@/components/rassed-tabs";
import { MascotProvider } from "@/components/RassedMascot";

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <MascotProvider>
      <ConsoleShell area="rassed" screens={<RassedNav />}>
        {children}
      </ConsoleShell>
    </MascotProvider>
  );
}
