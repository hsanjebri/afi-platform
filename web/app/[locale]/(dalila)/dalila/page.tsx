import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { unstable_rethrow } from "next/navigation";
import { DalilaWorkspace } from "@/components/dalila/dalila-workspace";
import { routing } from "@/i18n/routing";
import { apiGet } from "@/lib/api";
import { isZoneMarkers, type ZoneMarker } from "@/lib/dalila-map-types";
import { parseBasemap } from "@/lib/dalila-map-style";

/** The zones for the map; any failure (HTTP, network, truncated or malformed body) means the map is unavailable. */
async function readZones(): Promise<ZoneMarker[] | null> {
  try {
    const body = await apiGet<unknown>("/dalila/zones");
    return isZoneMarkers(body) ? body.zones : null;
  } catch (error) {
    unstable_rethrow(error);
    return null;
  }
}

/** Dalila's guided conversation and zone map: needs a Dalila session (dalila_admin or afi_agent), checked by the console layout and the API. */
export default async function Dalila({ params }: { params: Promise<{ locale: string }> }) {
  const { locale: raw } = await params;
  const locale = hasLocale(routing.locales, raw) ? raw : routing.defaultLocale;
  const t = await getTranslations("dalila.conversation");
  const zones = await readZones();
  const basemap = parseBasemap(process.env);

  return (
    <div className="register" data-testid="dalila-page">
      <section className="register-head">
        <h2>{t("title")}</h2>
        <p className="register-lede">{t("lede")}</p>
      </section>
      <DalilaWorkspace locale={locale} zones={zones} basemap={basemap} />
    </div>
  );
}
