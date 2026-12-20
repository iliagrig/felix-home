// The node's cues, made as the node makes them: packages/node/src/felix_node/application/sounds.py.

const LOUDNESS = 0.4

/** «мрр↑», as Felix starts listening; «мрм↓», as it goes back to waiting for its name. */
export function cue(context: AudioContext, kind: "up" | "down"): AudioBuffer {
  return kind === "up"
    ? chirp(context, 420, 880, 0.28, 28, 0)
    : chirp(context, 620, 300, 0.42, 18, 0.15)
}

function chirp(
  context: AudioContext,
  start: number,
  end: number,
  seconds: number,
  roll: number,
  purr: number,
): AudioBuffer {
  const rate = context.sampleRate
  const buffer = context.createBuffer(1, Math.floor(seconds * rate), rate)
  const samples = buffer.getChannelData(0)
  let phase = 0
  let peak = 0
  for (let i = 0; i < samples.length; i++) {
    const t = i / rate
    const x = t / seconds
    phase += (2 * Math.PI * (start + (end - start) * x * x * (3 - 2 * x))) / rate
    const rolled = 1 - 0.45 * (0.5 + 0.5 * Math.sin(2 * Math.PI * roll * t)) * (1 - x)
    const voice = Math.sin(phase) + 0.3 * Math.sin(2 * phase) + 0.12 * Math.sin(3 * phase)
    const rumble = purr * Math.sin(2 * Math.PI * 90 * t)
    const sample = envelope(t, seconds) * rolled * (voice + rumble)
    samples[i] = sample
    peak = Math.max(peak, Math.abs(sample))
  }
  for (let i = 0; i < samples.length; i++) samples[i] = ((samples[i] ?? 0) * LOUDNESS) / peak
  return buffer
}

function envelope(t: number, seconds: number, attack = 0.015, decay = 2.5): number {
  if (t < attack) return t / attack
  const tail = Math.min(1, (seconds - t) / 0.02)
  return Math.exp(-decay * (t - attack)) * Math.max(tail, 0)
}
