// Collects the microphone's mono frames for the Director General's push-to-talk turn (#61).
// Runs in the audio thread: it copies each block and posts it to the page; nothing is kept or sent from here.
class VoiceCaptureProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel && channel.length) this.port.postMessage(new Float32Array(channel));
    return true;
  }
}
registerProcessor("voice-capture", VoiceCaptureProcessor);
