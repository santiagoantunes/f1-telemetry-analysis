"""
Delta's neural voice: Piper (free, runs on this Mac, ~60-110 MB per voice).

Piper's engine (onnxruntime) doesn't support Python 3.15 yet, so Piper lives in its own small
environment, F1-Telemetry/.venv-voice (Python 3.13), and runs as its own little web server.
The dashboard server starts it, sends it each line and passes the audio on to the browser.

One-time setup, from the F1-Telemetry folder:
    uv venv .venv-voice --python 3.13
    uv pip install --python .venv-voice "piper-tts[http]"
    .venv-voice/bin/python -m piper_tts.download_voices en_GB-alan-medium --download-dir 03_ps5_telemetry/dashboard/voices
(Alan: male, British. With several voices downloaded, the first one alphabetically is used, or set PIPER_VOICE.)

Not set up? Nothing breaks: the browser uses the Mac's built-in voice instead.
"""
import atexit
import glob
import json
import os
import subprocess
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))                    # F1-Telemetry
PYTHON = os.path.join(ROOT, '.venv-voice', 'bin', 'python')
VOICES = os.path.join(HERE, 'voices')
PORT = 5123                                                      # not 5000: macOS uses that for AirPlay
URL = f'http://127.0.0.1:{PORT}'

_process = None
_name = None
_cache = {}                                                      # the same lines come back every lap


def model():
    """The voice to use: $PIPER_VOICE if set, otherwise the first one in voices/."""
    wanted = os.environ.get('PIPER_VOICE')
    found = sorted(glob.glob(os.path.join(VOICES, '*.onnx')))
    if wanted:
        found = [p for p in found if os.path.basename(p) == wanted + '.onnx']
    return found[0] if found else None


def start():
    """Start Piper in the background if it's set up. Returns a short status line for the terminal."""
    global _process, _name
    path = model()
    if not os.path.exists(PYTHON) or path is None:
        return 'Voice: Mac voice (Piper not set up, see dashboard/voice.py)'
    _name = os.path.basename(path)[:-5]
    _process = subprocess.Popen([PYTHON, '-m', 'piper_tts.http_server', '-m', path, '--data-dir', VOICES,
                                 '--host', '127.0.0.1', '--port', str(PORT)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    atexit.register(stop)
    return f'Voice: {_name} (Piper, starting in the background)'


def stop():
    if _process and _process.poll() is None:
        _process.terminate()
        try:
            _process.wait(timeout=5)          # its port is free once it has exited (the dashboard may restart right away)
        except subprocess.TimeoutExpired:
            _process.kill()


def ready():
    """Is Piper running and answering?"""
    if _process is None or _process.poll() is not None:
        return False
    try:
        with urllib.request.urlopen(f'{URL}/health', timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def info():
    return {'neural': ready(), 'name': _name}


def wav(text):
    """The line as WAV audio (bytes). Raises if Piper isn't available."""
    if text in _cache:
        return _cache[text]
    # a touch slower than normal, with a short pause between sentences: clearer at speed, over engine noise
    body = {'text': text, 'length_scale': 1.08, 'sentence_silence': 0.15}
    req = urllib.request.Request(f'{URL}/synthesize', data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json'})
    t = time.time()
    with urllib.request.urlopen(req, timeout=10) as r:
        audio = r.read()
    if len(_cache) > 200:
        _cache.clear()
    _cache[text] = audio
    if time.time() - t > 1:
        print(f'Voice: a line took {time.time() - t:.1f} s to generate')
    return audio
