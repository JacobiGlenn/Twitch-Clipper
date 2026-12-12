"""Optional background music. Off unless a job asks for it."""

from clipforge.audio.mix import MusicMix
from clipforge.audio.session import choose_mix

__all__ = ["MusicMix", "choose_mix"]
