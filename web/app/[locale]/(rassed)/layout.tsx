import type { ReactNode } from "react";
import { ConsoleShell } from "@/components/console-shell";

export default function Layout({ children }: { children: ReactNode }) {
  return <ConsoleShell area="rassed">{children}</ConsoleShell>;
}
