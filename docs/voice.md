# Voice

Talk with the AI and hear its answers. Off by default: Settings, Voice, "Show the microphone button". The microphone opens only after a click on that button.

## Which models

The plan was NVIDIA's `nemotron-voicechat`, one model that listens and speaks. NVIDIA ended it on 10 November 2026: a call answers 410 Gone. It also had no tool calling ("Function Calling: Not supported" on its page). So voice uses NVIDIA's two free speech services, and the main brain does all the thinking:

- hears: `nemotron-asr-streaming`, then `parakeet-ctc-1.1b-asr` if that fails
- speaks: `magpie-tts-multilingual`, English voices Aria, Mia, Sofia, Jason and Leo

Both are reached over gRPC at `grpc.nvcf.nvidia.com` with the saved NVIDIA key. `files/voice/http2.py` is a small client for that on the standard library, so no package is needed. The key stays in the app; the page never sees it.

## How a turn goes

1. `mic.js` hands the microphone sound to the page, which passes it to the app on this PC.
2. `gate.py` waits for speech. Silence and quiet room noise are never sent. From the first sound to the pause that ends the turn, the sound goes to NVIDIA to be written down.
3. `session.py` treats the text as a normal message: same chat, topics, Second Brain, tools, approvals and limits. The brain also gets a note that the message was spoken and that its reply is read aloud.
4. The answer is spoken sentence by sentence while it is still being written. Code, tables, links and sources stay on the screen, and so does the rest of a very long answer.

If the brain needs longer than about two seconds, a short line such as "Let me check" is spoken. After 15 seconds, and once more 25 seconds later, it says what is going on ("My 3 helpers are working on it"), but only if there is something specific to say.

## Interrupting

Talking over the AI for about a quarter of a second silences it at once. What happens then depends on what was said:

- real words: the answer is cut. The chat and the models keep only what was heard, with a note; "Show the full answer" shows the rest.
- nothing, a cough, or the AI's own voice from the speakers: the answer goes on from the sentence that was cut.
- "stop", "never mind": the running work is stopped as well.
- more words before the answer began: both parts become one request.
- a new request while tools are at work: that work is not broken off, the new request comes next. While the screen is being controlled, it goes into that task instead (see screen-control.md).

"Say that again" repeats the last answer. "Goodbye" ends the voice chat, and so does silence (2 minutes unless changed). Work that is still running goes on.

## Safety

- A spoken "yes" never approves anything. Approvals are clicked on the screen.
- Everything the microphone hears counts as the user, also a TV or other people. With file access on Auto, a wrongly heard request can change files without a question. The usual safety nets apply: Recycle Bin, backups, Undo.
- The sound is kept in memory only until it is recognised, and is not written to disk or to the log.
- Every request for speech counts in the limit of requests per minute, together with everything else.

## Tested and not tested

The checks (`tests/test_voice.py`) use a stand-in for NVIDIA's speech services and made-up sound. The page was tried in a muted, invisible browser with a recorded clip in place of the microphone. The real main brain was asked questions as if they had been spoken.

Not tested:

- a real microphone or real speakers, so the loudness limits in `gate.py` may need tuning
- NVIDIA's real speech services: on 25 December 2026 they were down ("failed to establish link to worker"). Whether they accept the saved key, the names of the voices, the speed and how well it hears are therefore unknown.

Known limits: soft words spoken over the AI can be missed, and so can words in the first quarter of a second that it speaks in a voice chat, because it learns its own echo then.

## What it does not have

No model decides whether a sound was meant for the AI, so short sounds are filtered by simple rules. There is also no wake word, it does not lower the sound of other programs, and it does not follow a change of the default microphone during a chat.
