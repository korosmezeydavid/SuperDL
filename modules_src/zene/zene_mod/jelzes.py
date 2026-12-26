# -*- coding: utf-8 -*-
"""A karaoke hangjelzései.

⚠️ NEM a Core `sounds` modulja: az mindig a rendszer alapértelmezett
kimenetén szól. Aki a zenét fejhallgatóra irányította, az a jelzést a
hangszóróban, vagyis sehol nem hallaná.
"""

import math
import struct
import tempfile
import wave
from pathlib import Path

RATA = 44100
# (frekvencia, másodperc); 0 Hz = szünet
JELEK = {
    "elkuldve": [(523, 0.09), (659, 0.09), (784, 0.16)],
    "dolgozik": [(440, 0.06), (0, 0.06), (440, 0.06)],
    "kesz": [(784, 0.09), (1047, 0.09), (1319, 0.09), (1568, 0.28)],
    "hiba": [(440, 0.14), (311, 0.24)],
}


def minta(jel: str, ero: float = 0.5) -> bytes:
    ki = bytearray()
    for hz, mp in JELEK[jel]:
        n = int(RATA * mp)
        el = int(0.008 * RATA)
        for i in range(n):
            burok = min(1.0, i / el, (n - i) / (3 * el))
            v = int(math.sin(2 * math.pi * hz * i / RATA) * burok * ero * 32767)
            ki += struct.pack("<hh", v, v)
    return bytes(ki)


class Jelzo:
    def __init__(self):
        self._p = None

    def szol(self, jel: str, kimenet: str = "", hangero: float = 1.0) -> None:
        """Hiba esetén néma marad: egy jelzés miatt semmi ne álljon meg."""
        try:
            f = Path(tempfile.gettempdir()) / f"superdl-zene-{jel}-1.wav"
            if not f.is_file():
                with wave.open(str(f), "wb") as w:
                    w.setnchannels(2)
                    w.setsampwidth(2)
                    w.setframerate(RATA)
                    w.writeframes(minta(jel))
            if self._p is None:
                from superdl.audioengine import Player
                self._p = Player()
            if kimenet != self._p.device:
                self._p.set_device(kimenet)
            # halk zenénél is hallható legyen
            self._p.set_volume(max(0.35, hangero))
            self._p.play(str(f), title="jelzés")
        except Exception:
            pass

    def bezar(self) -> None:
        if self._p is not None:
            try:
                self._p.stop()
            except Exception:
                pass
