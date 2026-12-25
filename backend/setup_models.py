"""Download the models SpeechForge needs. Usage: python setup_models.py [whisper size ...]"""

import sys

import config
from engine.registry import SPECS, ModelStore

if __name__ == "__main__":
    sizes = sys.argv[1:] or [config.DEFAULT_ASR]
    store = ModelStore([], config.MODELS_DIR)
    for key in [k for k, s in SPECS.items() if s.kind != "asr"] + [f"whisper-{s}" for s in sizes]:
        if key not in SPECS:
            sys.exit(f"Unknown Whisper size in '{key}'. Use tiny, base, small or turbo.")
        if store.installed(key):
            print(f"{SPECS[key].label}: already installed", flush=True)
            continue
        print(f"{SPECS[key].label}: downloading {SPECS[key].download_mb} MB", flush=True)
        store.ensure(key)
    print("All models are ready.")
