# Wake word

A node hears «Феликс» and starts a turn, the same turn Enter starts. Any word works without training: a tool rates how well the detector catches it, then bakes its model in minutes ([0016](../adr/0016-wake-words-baked-and-rated-per-word.md)).

## Goal

```
$ uv run felix-node
felix-node: connected to ws://127.0.0.1:8765 as mac
Say "Феликс" or press Enter: talk, a pause: done, Ctrl-D: quit
woke: 0.91           # "Феликс, который час"; the answer plays
turn 3: first audio in 0.58 s
woke: 0.64           # "…Феникс…"; nothing plays
```

```
$ uv run felix hub
mac > который час
mac < Сейчас 14:05.
mac: woke at 0.64, but nobody named Феликс: dropped
```

```
$ cd training/wakeword
$ uv run felix-wakeword rate Ф+еликс П+олтэр      # + marks the stress
Феликс     as felix      catches 84% at 1 false alarm an hour: works; the hub's check carries more
Полтэр     as полтэр     catches 62% at 1 false alarm an hour: poor, pick another word
$ uv run felix-wakeword bake Ф+еликс --name felix --spelling felix
felix.onnx, felix.json: catches 84%, sure above 0.64
```

## Two stages

The node fires generously; when it's unsure, the hub confirms the word in the transcript.

```mermaid
sequenceDiagram
    actor U as User
    participant N as Node
    participant H as Hub
    U->>N: "Феликс, который час"
    Note over N: detected at 0.64: below sure
    N->>H: phrase_start 3, wake: sure false
    N->>H: audio from the word's start, then live
    N->>H: phrase_end 3
    Note over H: STT: "Феликс, который час"
    alt names the word in its first three words
        Note over H: answers "который час"
        H->>N: speak 3, audio, turn_end 3
    else doesn't
        H->>N: turn_end 3, no speak
    end
```

| Score | Node | Hub |
|---|---|---|
| Below `threshold` | Nothing: the audio stays in memory | Nothing |
| `threshold` to `sure` | Starts a turn, `sure: false` | Answers only if the transcript names the word |
| Above `sure` | Starts a turn, `sure: true` | Answers: STT misspelling the name doesn't matter |

- `threshold`: the score that gives about one false alarm an hour on the calibration negatives.
- `sure`: the lowest score no negative reached. A word that some negative scores high gets a higher `sure`; one where no gap exists has none, and the hub checks every wake.
- The hub strips the name and any words before it. «Феликс, который час» reaches the assistant as «который час».
- The hub matches the word's spellings: «феликс», «felix»; case and «ё» don't matter. Edit distance would let in «Феникс».
- A dropped wake logs at INFO without its words; the transcript goes to debug.

## What leaves the node

```mermaid
stateDiagram-v2
    direction LR
    state "Following up" as F
    [*] --> Listening
    Listening --> Turn: the word, or Enter
    Turn --> Listening: turn_end, the model starts fresh
    Turn --> F: turn_end with listen
    F --> Turn: speech within 8 s
    F --> Listening: silence, or an announcement
```

- **Listening:** the mic stays open. The last 2 s of audio stay in memory; nothing is written or sent.
- **On the word:** the node sends from `pre_roll` before the detection, then live audio until the pause. `pre_roll` reaches 0.3 s before the word's start: the 95th percentile of start-to-detection in the rating's clips, plus 0.3 s, about 1 s.
- **The pause** counts from speech after the detection. «Феликс… который час» with a breath works; 5 s of silence ends the phrase, as after Enter.
- **During a turn** the detector is off, and the mic closes once the phrase ends: without echo cancellation, Felix would hear itself.
- **After an answer** the hub may ask the node to hear the room 8 s more: speech that starts goes up from 0.3 s before it, without the word, as a [follow-up](agent.md#conversation). The detector is off meanwhile: a name at the start counts on the hub.
- **A sound on a wake**: «мрр↑», the node's [sounds](node.md#sounds). Without echo cancellation it may land in the command: it's short and quiet, so speech to text ignores it. The Mac also prints `woke`.

## Rating and baking a word

```mermaid
flowchart LR
    W["a word: Ф+еликс"] --> S["Silero: 29 voices, alone and before a command"]
    W --> B["LiveKit's encoder, baked for each spelling"]
    N["speech, sounds, noise: clean pools"] --> C["calibrate: 0.5 = one false alarm an hour"]
    B --> C
    S --> R["rating: share caught at 0.5"]
    C --> R
    C --> M["felix.onnx, felix.json"]
```

- **Bake:** livekit-wakeword's phrase encoder turns the word into scales and shifts, folded into the detector's weights. No training: a spelling takes about 75 s on the Mac's GPU, most of it calibration.
- **Spelling:** the phrase encoder reads any text, but each spelling rates differently. The tool bakes the word as written and its transliterations, up to 8 in all, and keeps the best. Spelling matters: «Полтэр» catches 62% as written, 3% as `polter`; «Феликс» 84% as `felix`, 41% as written.
- **Calibrate:** livekit-wakeword's method on our pools: 8 h of speech, 2 h of sounds and music, 40 min of noise alone, through simulated rooms, noise and codecs. The threshold allows one false alarm an hour on the speech, and on the rest. It folds into the head, so 0.5 is that threshold.
- **Rate:** Silero `v5_cis_base` says the word in its 29 Russian voices, alone and before a command. `+` marks the stress, «Ф+еликс»; without it Silero guesses. The rating is the share of those 58 clips scoring 0.5 or more.

| Rating | Means |
|---|---|
| 90% and up | Good |
| 70–90% | Works; the hub's check carries more |
| Below 70% | Pick another word, or train it |

The bands are a start: they move once live recordings show how synthetic ratings compare.

```json
{"word": "Феликс", "baked": "felix", "rating": 0.84, "threshold": 0.5, "sure": 0.64, "pre_roll": 1.21, "spellings": ["феликс", "felix"]}
```

- `spellings`: the word lowercased, the baked spelling if it's Latin, and any given with `--spelling`. System evals show what STT really writes.
- `bake` takes `--as felix` to skip the search, `--name` and `--out` for the files.
- The tool runs where torch does: the Mac, or any machine with torch. The hub doesn't run it in this version.
- The first run downloads about 750 MB, once, into `~/.cache/felix/wakeword` and Hugging Face's cache.
- The plugin ships the default word's model, [trained](#training) by this tool.

## Data

| Data | Sources | Use |
|---|---|---|
| Rating voices | Silero `v5_cis_base`, MIT: 29 Russian voices | Rating, `pre_roll`, training |
| Training voices | Qwen3-TTS 1.7B VoiceDesign, Apache-2.0: designed voices; and Silero's | [Training](#voices) |
| Eval voices | VoxCPM2: designed voices; CosyVoice3 cloning them. Also played through a speaker in a room | Evals: other models than training's, so they don't share its quirks |
| Confusables | «Феникс», «Алекс», «Филипп», «рефлекс», «эффект», …, in the training voices and, apart, the eval voices | Training, evals |
| Live | The household at 0.5, 2 and 4 m: the word and its confusables. Private | Evals, later training |
| Speech | FLEURS ru and en, Common Voice 17 ru. LibriSpeech, Russian LibriSpeech, SOVA RuDevices: a train shard each for calibration, other files, mostly test and dev, for evals | Calibration, evals |
| Noise, music | MUSAN noise, public domain and CC BY. FSD50K and FMA, only their CC0, public-domain and CC BY files: FSD50K's dev split and an FMA shard for calibration, its eval split and another shard for evals | Calibration, evals |
| Rooms | Calibration: 300 rooms simulated with pyroomacoustics. Evals add BUT ReverbDB: 9 real rooms | Calibration, evals |

- `sources.toml` names each dataset and model with its license, URL and use. A run that uses a source missing from it fails.
- Left out: ElevenLabs and LiveKit Inference, whose terms forbid it; Piper, a GPL engine with two Russian voices; Golos, CHiME, DEMAND, share-alike; OpenSTT, ESC-50, WHAM!, non-commercial; AudioSet, MIT's room survey and DNS noise, unclear licenses. livekit-wakeword calibrates and trains on the last two by default: the tool brings its own pools.
- Left out of evals: ACE, CC BY on Zenodo but CC BY-ND on its owners' page; M-AILABS, a custom license on its last host, likely the same recordings as Russian LibriSpeech. Russian LibriSpeech drops «Ледяной поход»: public domain in the USA, under copyright in Russia.
- Live recordings live in `~/.local/share/felix/recordings`, outside the repo.

## Training

The baked model knows «Феликс» said alone. People run a command into it, and there it misses:

| Said | Caught at 0.5 |
|---|---|
| «Феликс!», Silero's 29 voices | 29 |
| «Феликс, включи свет на кухне», the same voices | 22 |
| «Феликс, который час?», the same voices | 10 |
| Live on the Mac: 9 wakes | All 9 scored 0.53–0.62, just above 0.5; other times «Феликс» didn't wake it at all |

Training fine-tunes the baked model on many voices saying the word, alone and run into a command, so it fires with a margin. The node and the hub don't change: a new `felix.onnx` and `felix.json` replace the old.

```
$ cd training/wakeword
$ uv run felix-wakeword train Ф+еликс --name felix
clips to train on: 2620 positive, 1404 confusable, 149 speech
clips for evals: 705 positive, 258 confusable; to listen to: ~/.cache/felix/wakeword/clips/felix/listen
training and evals: 5000 steps, 60 min
          misses  alarms/h  misses at 1/h  confusables  held-out Qwen
baked      82.6%      0.36          78.6%         0.0%          91.8%
trained    28.5%      0.76          25.6%         0.8%          20.9%
felix.onnx, felix.json
```

```mermaid
flowchart LR
    T["texts: the word alone,<br/>run into commands; confusables"] --> V[training voices]
    V --> A["ASR: says it?<br/>where does the word end?"]
    A --> L["livekit-wakeword's trainer:<br/>top 2 encoder blocks and head"]
    P["background speech,<br/>our noise and rooms"] --> L
    L --> C[calibrate on our pools]
    C --> E{"evals: fewer misses<br/>at 1 false alarm an hour?"}
    E -->|yes| M["felix.onnx, felix.json"]
    E -->|no| K[keep the baked model]
```

| Clips | What | How many |
|---|---|---|
| Positives | «Феликс» alone; run into a command with no pause, «Феликс, который час»; after a filler, «ну, Феликс, …» | 3,000 |
| Confusables | «Феникс», «Алекс», «Филипп», «рефлекс», «эффект», «фикус», … alone and in sentences. Not «Феликса» or «Феликсу»: they name it too | 1,500 |
| Commands alone | The same commands without the word | 150, as livekit-wakeword makes |
| Background speech | livekit-wakeword's stream: LibriSpeech, FLEURS and Common Voice train splits, 16 languages | Streamed |
| Noise, rooms | Calibration's pools: MUSAN's clean files, 300 simulated rooms | Calibration's |

- **Commands** come from `evals/intents` and a list of everyday ones, in Russian and English, so the word runs into the sounds users will put after it.
- **Where the word ends:** the training voices say the whole phrase, and faster-whisper's word timestamps find the end. Whisper cuts quiet endings, «Феликс» loses its «с» by 0.1 to 0.3 s, so the end moves on to where the sound stops: across the stop before «с», never past the next word's start. The trainer counts frames up to 0.5 s after the end as positive and ignores the 0.25 s before it.
- **What's dropped:** a clip where Whisper doesn't hear its word or confusable, or hears the word where it shouldn't.
- **Each TTS in its own environment:** qwen-tts pins transformers, VoxCPM2 pulls gradio and modelscope, CosyVoice3 isn't on PyPI and wants Python 3.10. Each runs as a uv script with pinned dependencies and writes WAV files.
- **Cached:** clips, transcripts and trained weights. A stopped run resumes; a rerun that changes only calibration or evals doesn't train again.
- **By ear:** 20 clips of each model and kind go to `listen/`, since only Silero's stress is controllable.
- `--scale 0.01` runs the whole thing on 1% of the clips and steps; `--confusable` adds words it mustn't be taken for.
- **Steps:** livekit-wakeword's defaults: 5,000 steps of 256 windows of 2.56 s, the encoder's top 2 blocks at a 10× lower rate than the head.
- **Ships** only if the evals improve: fewer node misses at 1 false alarm an hour on the eval negatives, and at most 2 an hour at the model's own 0.5. Otherwise the baked model stays. System false alarms join the rule with the system evals.

### Voices

Training and evals use different TTS models, so a trained model is judged on voices it never heard:

| Use | Model, license | Voices | Stress |
|---|---|---|---|
| Training | Qwen3-TTS 1.7B VoiceDesign, Apache-2.0 | ~300, designed from descriptions: age, gender, timbre, pace, mood | Not controllable: a sample is checked by ear |
| Training | Silero `v5_cis_base`, MIT | 29 | Exact, `Ф+еликс`: it says the confusables right too |
| Evals | VoxCPM2, Apache-2.0 | Designed, as Qwen's are | Checked by ear |
| Evals | CosyVoice3 0.5B, Apache-2.0 | Clones of VoxCPM2's voices: a second decoder, no timbre from training | Checked by ear |
| Diagnostic | Qwen3-TTS, as training | 40 descriptions training didn't use | Misses far below VoxCPM2's mean it learned Qwen, not the word. Doesn't decide shipping |

- Silero now trains too, so its rating no longer measures a trained word: a trained word reports its evals.
- Out: Chatterbox Multilingual, MIT, watermarks every clip, a shortcut a detector could learn, and is unmaintained since August 2026. Fish Speech, F5-TTS, XTTS-v2, MMS-TTS and IndexTTS2 forbid commercial use or training on their output. Only Silero's `v5_cis_base` is MIT; its other Russian models are CC BY-NC.

### Where it runs

| Where | One round | Generating the clips | Notes |
|---|---|---|---|
| The Mac, M6 | 43 min: 0.52 s a step, measured | About 1.5 h: Qwen3-TTS at 2–3× real time, Whisper on the GPU at 0.15 s a clip, measured | The default |
| A rented GPU, RTX 4090 | ~10–15 min, estimated | ~30 min: 2.5 h of clips at Qwen3-TTS's published 4× real time | ~$0.50 an hour on vast.ai |
| The VPS, 4 cores | 6–8 h, estimated | Too slow | |

- A rented machine gets only synthetic clips and public data: no household recordings, no keys.
- A rented GPU swaps the lock's CPU torch for CUDA wheels of the same versions; `--no-sync` keeps `uv run` from swapping them back:
  ```
  uv sync
  uv pip freeze | grep -E '^torch(audio)?==' | sed 's/+cpu//' > torch.txt
  uv pip install --reinstall --torch-backend=auto -r torch.txt
  uv run --no-sync felix-wakeword train Ф+еликс --name felix
  ```
- Background speech streams from Hugging Face during training: it needs the network.

## Evals

```
$ uv run poe evals-wakeword      # needs eval data, ~10 GB; the system row needs GLADIA_API_KEY
wakeword felix: 412 positives, misses 4.1% at 0.50; 61 h of negatives, 1.2 false alarms an hour; sure above 0.93
wakeword felix + gladia: misses 5.8%, 0.04 false alarms an hour; spellings: феликс 391, felix 17
```

| Measure | On | Target |
|---|---|---|
| Node misses at `threshold` | 200+ live positives. Until those exist, the eval voices, also through a speaker | ≤ 3–5% |
| Node false alarms | 60+ h: Russian and English speech, TV, music, kitchen noise | ≤ 1–2 an hour |
| System misses: node, then the hub's check | The same positives through STT | ≤ 5–7% |
| System false alarms | The node's false alarms through STT | ≤ 0.05 an hour: about one a day |
| Word end to `phrase_start` | Positives | ≤ 0.3 s |
| End to end | «Феликс, …» before each phrase of `evals/intents`, in eval voices | As `evals/intents`: no wrong command |

- Today `train` runs the node rows on the eval voices: positives through BUT's rooms with FSD50K noise at 5 to 25 dB, about 63 h of negatives. The rest comes with `evals-wakeword`.
- On demand, like `evals-stt`: CI has neither the data nor the keys.
- Negatives download once to `~/.cache/felix/evals/wakeword`; live positives come from the private folder.
- The evals write `threshold`, `sure` and the spellings they measure into `felix.json`.

## API

```python
@dataclass(frozen=True)
class WakeWord:
    spellings: tuple[str, ...]
    """How speech to text writes it, lowercased: the hub looks for one of these."""
    pre_roll: float
    """Seconds before a detection that reach back to 0.3 s before the word's start."""


@dataclass(frozen=True)
class Woke:
    score: float
    sure: bool
    """Above any negative: the hub needn't find the word in the transcript."""


@runtime_checkable
class WakeWordDetector(Protocol):
    @property
    def word(self) -> WakeWord: ...

    def listen(self) -> Callable[[bytes], Woke | None]:
        """A check for one audio stream: whether its next chunk completes the word.

        Chunks: audio at `SAMPLE_RATE`, any length. Runs in the event loop: keep it fast.
        """
        ...
```

```
node → hub  {"type": "phrase_start", "turn": 3, "wake": {"score": 0.64, "sure": false, "spellings": ["феликс", "felix"]}}
```

- `wake` is absent after Enter: the hub answers as now.
- The node sends the spellings, so the hub knows no model. Another word needs no change on the hub.

```toml
# node.toml
[plugins.livekit]
threshold = 0.5        # default: the model's .json
model = "felix"        # or the path to a model felix-wakeword wrote
```

- `enabled = false` in `[plugins.livekit]` turns the wake word off: Enter only.
- The plugin, `plugins/wakeword/livekit`, ships `felix.onnx` and `felix.json`, Apache-2.0 like the tool that writes them. A node works offline from install.

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| The word | «Полтэр» · «Феликс» · another name | «Феликс»: it rates 84%, «Полтэр» 62%, and few people around share it |
| Per word | Train each word · bake it untrained and rate it, train later | Bake and rate: a word works in minutes, and the rating steers people to words that work. Training waits for a word that needs it |
| Where the tool runs | On the hub · `training/wakeword`, on any machine with torch | `training/wakeword`: torch and Silero would add about 1 GB to the hub's image. The dashboard may run it on the hub later |
| Rating voices | Silero · Qwen3-TTS · VoxCPM2 | Silero `v5_cis_base`: MIT, 50× real time on a CPU, so a rating's 58 clips take seconds. Evals use other models, so a word isn't judged by the voices it was rated on |
| Training voices | Qwen3-TTS and Silero · add Chatterbox · VoxCPM2 | Qwen3-TTS for hundreds of designed voices, Silero for exact stress. VoxCPM2 and CosyVoice3 stay for evals. Chatterbox watermarks its output |
| Engine | livekit-wakeword v2 · openWakeWord · microWakeWord · Porcupine | livekit-wakeword v2: [0016](../adr/0016-wake-words-baked-and-rated-per-word.md) |
| What leaves the node | All audio · after the word · from the word's start | From 0.3 s before the word's start, only after a detection: the hub can check the word, and nothing said before it leaves. After an answer, also a follow-up ([0017](../adr/0017-conversations-memory-per-node-and-follow-ups.md)) |
| Who confirms | The node alone · the hub, always · the hub, when the node is unsure | The hub, when unsure: a sure wake doesn't depend on how STT spells a name, and a check costs nothing: the transcript is made anyway |
| How the hub matches | Edit distance · the word's spellings | Spellings: edit distance 1 takes «Феникс» for «Феликс» |
| Where spellings live | The hub's config · the model's `.json`, sent with each wake | The model's: one file describes the word, and the hub stays unaware of models |
| Sound on a wake | A beep · none · a cat's chirp | A cat's chirp (user's ask, 2026-12-20): without a screen, nobody knows Felix listens. Short and quiet, as it may land in the command; until then, none for that risk |
| The tool's code | Another repo · this repo, AGPL · this repo, Apache-2.0, its own uv project | This repo, Apache-2.0, its own project: anyone may reuse it, and torch stays out of `uv sync` |
| livekit-wakeword's internals | Fork · a wrapper on a pinned version | A wrapper on `==2.2.0`: it reuses baking, augmentation and export, and calibrates by livekit-wakeword's method on our pools. A fork if an upgrade moves them |
| Tier | Standard · micro | Standard: a Pi runs ONNX. Micro is for an ESP32, later |
| Model in git | In the plugin · downloaded on first start | In the plugin: 7 MB, and no download at first start |
| How to train | livekit-wakeword's `setup` and `train` · our clips through its `train` | Ours: its `setup` makes speech with LiveKit Inference, which [0016](../adr/0016-wake-words-baked-and-rated-per-word.md) rules out, and its default noise and rooms have unclear licenses. The tool writes clips in its bench format and swaps in our pools, as calibration does |
| What to fine-tune | The head · the top 2 encoder blocks and the head · everything | The top 2 and the head, livekit-wakeword's default: enough to learn the word run into speech, while the rest keeps what it learned from far more voices |
| Where the word ends in a phrase | Say the word and the command apart and join them · the whole phrase, timed by ASR | The whole phrase: a join sounds unlike anyone, and the model could learn it. The same ASR pass drops clips that don't say the word |
| Timing ASR | faster-whisper · a wav2vec2 CTC aligner | faster-whisper `large-v3-turbo`, MIT: word timestamps and a transcript to check, in one pass. Its ends, moved to where the sound stops |
| Where each TTS runs | One environment with the tool · a uv script each | A script each: their pins clash with the tool's and each other's. The tool reads only WAV files |
| Eval voices from training's model | None · a diagnostic row | A diagnostic row: it shows what training learned of Qwen3-TTS itself, but a model judged on its training model's voices would look better than it is |
| Calibration negatives | livekit-wakeword's 2 h of speech · also other files of the eval sets | Also the eval sets' other files: on 2.7 h, the trained «Феликс» fired 5 times an hour on the evals' 61 h at its threshold. Evals keep files calibration doesn't read |
| Confusables | livekit-wakeword's · our own per word | Our own: livekit-wakeword makes them only for English. `--confusable` adds more |
| When a trained model ships | Always · if evals improve | If evals improve: fewer misses at the same false alarms, on voices it never heard |
| CUDA on Linux | An extra · CUDA by default, CI on a `cpu` extra · swapped in on the rented GPU | Swapped in: uv can't make CPU wheels the default with CUDA behind an extra, and CUDA by default puts gigabytes on every Linux install for a rare run |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | «Феликс» in any language. STT may write it in Cyrillic or Latin: both match. Rating needs a word Silero's Russian voices can say |
| Time: zones, daylight saving | Doesn't apply |
| Errors: what the user hears, what the logs get | No plugin, or a missing or broken model: the node warns and keeps Enter, as without VAD. The detector fails: the node names it and keeps Enter. A dropped wake: one INFO line on the hub, without words |
| Offline: what works without internet | Detection: it runs on the node. The turn needs the hub, as before |
| Users: who asked, what they may do | Anyone in the room. Telling voices apart comes with users |
| Security: untrusted input, secrets | The mic is always open; the last 2 s stay in memory. Audio leaves only after a detection, from the word's start, or as a follow-up: speech that starts within 8 s of an answer. At one false alarm an hour, ~25 snippets of a few seconds a day reach the cloud STT. Recordings: consent, outside the repo |
| Latency: how long, against which budget | The turn starts ≤ 0.3 s after the word; from then on, as with Enter. The detector takes 3.4 ms per 0.1 s chunk on a Mac, on one thread and 4% of a core: onnxruntime's default pool spins between chunks and takes 79%, no faster. On a Pi it's measured with the Pi node: over 10 ms, it moves to a thread |
| Config: what is configurable | `node.toml`: `threshold`, `model`, `enabled` in `[plugins.livekit]`. Nothing on the hub |
| Tests: how we check it, evals included | The node on a fake detector: what it sends, from where, the pause after the word, Enter beside it. The hub's check and stripping on transcripts. The protocol's `wake`. The plugin: its model fires on a short clip of «Феликс» kept in the tests, not on «Феникс». The tool: rating, baking and a few training steps on a tiny untrained encoder; the model it writes streams in onnxruntime. Quality: [evals](#evals) |
| Plugin authors: what they have to write | A wake word plugin: `word` and `listen`, like VAD's `listen` |

## Out of scope

- Household recordings in training: once everyone consents, per [0016](../adr/0016-wake-words-baked-and-rated-per-word.md).
- Rating, baking or training from the dashboard, on the hub.
- Waking while Felix talks: needs echo cancellation.
- Several words, or a word per user.
- Telling household voices apart.
- Words Silero's Russian voices can't say: need another rating voice.
- The micro tier for microcontrollers.
