"""NVIDIA's free speech services: live speech recognition and speech output, both over gRPC."""
import logging, threading, time
from . import http2
from .http2 import LinkError, field, fields

log = logging.getLogger('room')
HOST = ['grpc.nvcf.nvidia.com', 443, True]  # the tests put their stand-in here
RATE_IN, RATE_OUT = 16000, 22050
HEAR = [('nemotron-asr-streaming', 'bb0837de-8c7b-481f-9ec8-ef5663e9c1fa'), ('parakeet-ctc-1.1b-asr', '1598d209-5e27-4d3c-8079-4751568b1081')]
SPEAK = ('magpie-tts-multilingual', '877104f7-e885-42b9-8de8-f6e4c6303969')
VOICES = ('Aria', 'Mia', 'Sofia', 'Jason', 'Leo')
ASR, TTS = '/nvidia.riva.asr.RivaSpeechRecognition/', '/nvidia.riva.tts.RivaSpeechSynthesis/'
FIRST_SOUND, NEXT_SOUND, LAST_WORDS = 10, 8, 8  # seconds to wait: for the first sound, between sounds, for the text after the last word
IDLE = 240  # an unused connection is replaced after this, because servers drop it without a word
_link, _lock = [None], threading.Lock()


def link():
    """The shared connection. Opening one takes over a second, so it is kept."""
    with _lock:
        l = _link[0]
        if l and not l.dead and time.monotonic() - l.used < IDLE: return l
        if l and not l.calls: l.close()
        _link[0] = http2.Link(*HOST)
        return _link[0]


def hang_up():
    with _lock:
        if _link[0]: _link[0].close()
        _link[0] = None


def _meta(key, service): return [('authorization', 'Bearer ' + key), ('function-id', service)]


def plain(e):
    """What to tell the user. The details go to the log."""
    text, status = str(e).lower(), getattr(e, 'status', 0)
    if status in (7, 16) or 'http 401' in text or 'http 403' in text: return 'NVIDIA did not accept the saved key for speech.'
    if status == 8 or 'http 429' in text: return 'NVIDIA is getting too many requests right now.'
    return "NVIDIA's speech service is not answering right now."


class Hearing:
    """Live recognition of one thing the user says. add() sound while they speak, then finish() gives the text."""
    def __init__(self, key, on_partial=lambda text: None, which=0):
        self.final, self.partial, self.error, self.on_partial = [], '', None, on_partial
        self.over = threading.Event()
        self.call = link().call(ASR + 'StreamingRecognize', _meta(key, HEAR[which][1]))
        config = field(1, 1) + field(2, RATE_IN) + field(3, 'en-US') + field(4, 1) + field(7, 1) + field(11, 1)
        self.call.send(field(1, field(1, config) + field(2, 1)))
        threading.Thread(target=self._read, daemon=True).start()

    def text(self): return ' '.join(' '.join(self.final + [self.partial]).split())

    def add(self, pcm):
        if not self.over.is_set(): self.call.send(field(2, pcm))

    def finish(self):
        """No more sound: wait for the last words. What was recognised so far counts if the end does not come."""
        try: self.call.done()
        except LinkError as e: self.error = self.error or e
        if not self.over.wait(LAST_WORDS): self.call.cancel()
        self.over.wait(1)
        if self.error and not self.text(): raise self.error
        return self.text()

    def cancel(self): self.call.cancel()

    def _read(self):
        try:
            while True:
                got = self.call.next(180)
                if got is None: break
                guess = []
                for n, result in fields(got):
                    if n != 1: continue
                    parts = fields(result)
                    said = next((v for k, v in parts if k == 1), b'')
                    words = next((v for k, v in fields(said) if k == 1), b'').decode('utf-8', 'replace').strip()
                    if any(k == 2 and v for k, v in parts):
                        if words: self.final.append(words)
                        guess, self.partial = [], ''
                    elif words: guess.append(words)
                if guess: self.partial = ' '.join(guess)
                self.on_partial(self.text())
        except LinkError as e: self.error = e
        except Exception as e:
            log.exception('recognition failed')
            self.error = LinkError(str(e))
        finally: self.over.set()


def speak(key, text, voice, on_sound, cancelled=lambda: False):
    """Say one piece of text. on_sound gets raw 16-bit mono sound at RATE_OUT, as soon as it is made."""
    call = link().call(TTS + 'SynthesizeOnline', _meta(key, SPEAK[1]))
    try:
        call.send(field(1, text) + field(2, 'en-US') + field(3, 1) + field(4, RATE_OUT) + field(5, 'Magpie-Multilingual.EN-US.' + voice))
        call.done()
        size = 0
        while not cancelled():
            got = call.next(NEXT_SOUND if size else FIRST_SOUND)
            if got is None:
                if not size: raise LinkError('no sound came back')
                return size
            sound = next((v for k, v in fields(got) if k == 1), b'')
            if sound:
                size += len(sound)
                on_sound(sound)
        return size
    finally: call.cancel()
