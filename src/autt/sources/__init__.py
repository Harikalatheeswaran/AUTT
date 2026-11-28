"""Where audio comes from: any microphone or speaker, or a fake one for tests."""
from .base import FRAME, AudioSource, AudioUnavailable
from .fake import FakeSource
from .soundcard_source import SoundcardSource

__all__ = ["FRAME", "AudioSource", "AudioUnavailable", "FakeSource", "SoundcardSource"]
