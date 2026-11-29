"use client";

import { useMemo } from "react";
import { createVoiceTransport } from "@/lib/voice-transport";
import { VoiceDock } from "./voice-dock";

/** One push-to-talk transport per mounted panel (#61). */
export function useVoiceTransport() {
  return useMemo(() => (typeof window === "undefined" ? null : createVoiceTransport()), []);
}

/** The Director General's voice panel with the platform transport plugged in. */
export function WiredVoiceDock() {
  return <VoiceDock transport={useVoiceTransport()} />;
}
