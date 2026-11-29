import { hasLocale } from "next-intl";
import { Conversation } from "@/components/dalila/conversation";
import { routing } from "@/i18n/routing";
import "@/components/dalila/dalila-chat.css";

/** Dalila's guided conversation, as a chat: a public screen, no session needed. */
export default async function Dalila({ params }: { params: Promise<{ locale: string }> }) {
  const { locale: raw } = await params;
  const locale = hasLocale(routing.locales, raw) ? raw : routing.defaultLocale;

  return (
    <div className="dchat-page" data-testid="dalila-page">
      <Conversation locale={locale} />
    </div>
  );
}
