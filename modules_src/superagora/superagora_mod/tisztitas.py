"""A közös beszélgetés helyi tisztítása: csak ezen a gépen tűnik el, a szerveren nem."""
import hashlib

import wx
from superdl import store

from .esemenyek import hanguzenet


class Elrejtett:
    """Fiókonként az elrejtett üzenetek azonosítói; szöveg és név nem kerül a lemezre."""
    def __init__(self):
        self.fiok, self.azonositok = None, set()

    @staticmethod
    def _fajl():
        return store.CONFIG_DIR / 'superagora-elrejtett.json'

    def _mind(self):
        adat = store.load_json(self._fajl(), {})
        return adat if isinstance(adat, dict) else {}

    def betolt(self, sub):
        self.fiok = hashlib.sha256(sub.encode()).hexdigest()[:16] if sub else None
        sorok = self._mind().get(self.fiok) if self.fiok else None
        self.azonositok = {s for s in sorok if isinstance(s, str)} if isinstance(sorok, list) else set()

    def ment(self, azonositok):
        """Hiba esetén kivétel, és marad az eddigi nézet."""
        uj = set(azonositok)
        if self.fiok:
            adat = self._mind()
            adat[self.fiok] = sorted(uj)
            store.save_json(self._fajl(), adat)
        self.azonositok = uj

    def latszik(self, uzenetek):
        return [m for m in uzenetek if m['id'] not in self.azonositok]


def torlendok(uzenetek, hang_marad):
    return [m for m in uzenetek if not (hang_marad and hanguzenet(m))]


class TisztitasDialog(wx.Dialog):
    def __init__(self, parent, uzenetek):
        super().__init__(parent, title='Előzmény tisztítása')
        hangok = sum(hanguzenet(m) for m in uzenetek)
        box = wx.BoxSizer(wx.VERTICAL)
        szoveg = (f'A közös beszélgetés {len(uzenetek)} üzenete eltűnik ezen a gépen. '
                  'A többiek továbbra is látják, és te is visszahozhatod. '
                  + (f'Van köztük {hangok} hangüzenet.' if hangok else 'Hangüzenet most nincs köztük.'))
        felirat = wx.StaticText(self, label=szoveg)
        felirat.Wrap(420)
        box.Add(felirat, 0, wx.ALL, 10)
        self.hang_marad = wx.CheckBox(self, label='A &hangüzenetek maradjanak')
        self.hang_marad.SetValue(True)
        box.Add(self.hang_marad, 0, wx.ALL, 10)
        gombok = wx.StdDialogButtonSizer()
        gombok.AddButton(wx.Button(self, wx.ID_OK, '&Tisztítás'))
        megse = wx.Button(self, wx.ID_CANCEL, '&Mégse')
        gombok.AddButton(megse)
        gombok.Realize()
        box.Add(gombok, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(box)
        self.SetEscapeId(wx.ID_CANCEL)
        megse.SetDefault()          # véletlen Enter ne tisztítson
        self.hang_marad.SetFocus()
