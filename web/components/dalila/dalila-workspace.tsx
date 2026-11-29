"use client";

import { useState } from "react";
import { Conversation } from "@/components/dalila/conversation";
import { DalilaMap, type DalilaMapProps } from "@/components/dalila/dalila-map";
import type { AppLocale } from "@/i18n/routing";
import type { RankedLot, Reply } from "@/lib/dalila-conversation";

/**
 * The conversation and the zone map side by side: the map draws the ranked lots the conversation
 * reports, in the order it gave them.
 */
export function DalilaWorkspace({
  locale,
  zones,
  basemap,
  initialReply = null,
  initialZoneLots,
  loadLots,
  loadMapLib,
}: Pick<DalilaMapProps, "zones" | "basemap" | "initialZoneLots" | "loadLots" | "loadMapLib"> & {
  locale: AppLocale;
  /** Only a test sets it; the page leaves it out. */
  initialReply?: Reply | null;
}) {
  const [ranked, setRanked] = useState<RankedLot[]>(initialReply?.ranked ?? []);

  return (
    <div className="dalila-workspace">
      <div className="dalila-workspace-chat">
        <Conversation locale={locale} initialReply={initialReply} onRankedChange={setRanked} />
      </div>
      <div className="dalila-workspace-map">
        <DalilaMap
          locale={locale}
          zones={zones}
          ranked={ranked}
          basemap={basemap}
          initialZoneLots={initialZoneLots}
          loadLots={loadLots}
          loadMapLib={loadMapLib}
        />
      </div>
    </div>
  );
}
