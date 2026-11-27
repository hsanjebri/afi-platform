import { existsSync } from "node:fs";
import { join } from "node:path";

/**
 * AFI's logo, read from public/brand/ (afi-logo.svg, else afi-logo.png). Brand guide: top left on
 * websites, clear space equal to the height of the "A", never stretched or recoloured, on a white
 * background. Until the file is added, the agency name stands in, set in the brand navy.
 */
const CANDIDATES = ["afi-logo.svg", "afi-logo.png"];

function logoFile(): string | null {
  for (const name of CANDIDATES) {
    if (existsSync(join(process.cwd(), "public", "brand", name))) return `/brand/${name}`;
  }
  return null;
}

export function AfiLogo({ alt }: { alt: string }) {
  const src = logoFile();
  if (src) {
    // eslint-disable-next-line @next/next/no-img-element -- fixed brand asset, sized by height only
    return <img src={src} alt={alt} className="afi-logo" />;
  }
  return (
    <span className="afi-logo-text" aria-label={alt}>
      <span className="afi-logo-letters">AFI</span>
      <span className="afi-logo-name">{alt}</span>
    </span>
  );
}
