/** The phone's side of playback: expo-file-system for the cache file, expo-audio for the sound. Not unit tested. */
import { createAudioPlayer, setAudioModeAsync } from "expo-audio";
import { File, Paths } from "expo-file-system";

import type { PlaybackPorts } from "./playback";

/** A reply that never reports its end would hold the screen: stop waiting after this long. */
const PLAY_TIMEOUT_MS = 120_000;

export const nativePlaybackPorts: PlaybackPorts = {
  async write(name, bytes) {
    const file = new File(Paths.cache, name);
    file.create({ overwrite: true });
    file.write(bytes);
    return file.uri;
  },

  async play(uri) {
    await setAudioModeAsync({ playsInSilentMode: true, allowsRecording: false });
    await new Promise<void>((resolve, reject) => {
      const player = createAudioPlayer({ uri });
      let timer: ReturnType<typeof setTimeout> | null = null;
      const finish = (error?: unknown) => {
        if (timer !== null) clearTimeout(timer);
        subscription.remove();
        player.remove();
        if (error === undefined) resolve();
        else reject(error);
      };
      const subscription = player.addListener("playbackStatusUpdate", (status) => {
        if (status.didJustFinish) finish();
      });
      timer = setTimeout(() => finish(new Error("playback timed out")), PLAY_TIMEOUT_MS);
      try {
        player.play();
      } catch (error) {
        finish(error);
      }
    });
  },

  async remove(uri) {
    new File(uri).delete();
  },
};
