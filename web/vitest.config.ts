import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL(".", import.meta.url)) } },
  test: {
    include: ["tests/**/*.test.{ts,tsx}"],
    environment: "node",
    // next-intl imports "next/server" without an extension, which only a bundler resolves
    server: { deps: { inline: ["next-intl"] } },
  },
});
