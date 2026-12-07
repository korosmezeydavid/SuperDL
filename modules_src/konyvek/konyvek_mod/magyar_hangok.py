"""Native, labelled voice/source management shared by both book windows."""
import threading
from pathlib import Path
import wx
from . import magyar_catalog as catalog,valaszto

PACK_ROUTE = 'Könyvek → Super TTS – magyar hangok → Teljes hangcsomag telepítése'


def show(parent):
    dialog=wx.Dialog(parent,title='Magyar hangok és források',size=(850,650),style=wx.DEFAULT_DIALOG_STYLE|wx.RESIZE_BORDER)
    box=wx.BoxSizer(wx.VERTICAL)
    info=wx.StaticText(dialog,label='A hangok eredeti készítőjét és felhasználási feltételeit minden hangnál feltüntetjük. A nyílt, az ingyenes és a saját engedélyköteles hang külön jelzést kap. A Multivox hangokat a teljes hangcsomag telepíti. A kézi import a már meglévő eredeti telepítőhöz való.')
    info.Wrap(780);box.Add(info,0,wx.ALL,10)
    install_help = wx.StaticText(dialog, label=PACK_ROUTE + '. Ezután indítsd újra a SuperDL-t.')
    install_help.Wrap(780)
    box.Add(install_help, 0, wx.LEFT|wx.RIGHT|wx.BOTTOM, 10)
    box.Add(wx.StaticText(dialog,label='&Hanglista:'),0,wx.LEFT,10)
    voices=wx.ListBox(dialog);voices.SetName('Magyar hangok, eredet és elérhetőség');box.Add(voices,1,wx.EXPAND|wx.ALL,10)
    box.Add(wx.StaticText(dialog,label='&Forrás és felhasználási feltételek:'),0,wx.LEFT,10)
    details=wx.TextCtrl(dialog,style=wx.TE_MULTILINE|wx.TE_READONLY,size=(-1,170));details.SetName('Forrás, licenc, eredet és gépigény');box.Add(details,1,wx.EXPAND|wx.ALL,10)
    own=wx.CheckBox(dialog,label='Saját, külön engedélyhez kötött régi hangok meg&jelenítése')
    own.SetValue(bool(catalog.settings().get('include_own',False)));box.Add(own,0,wx.ALL,10)
    buttons=wx.BoxSizer(wx.HORIZONTAL)
    mv=wx.Button(dialog,label='&Multivox kézi importálása…');mv.SetName('Meglévő eredeti Multivox telepítő kézi importálása')
    collection=wx.Button(dialog,label='Saját hanggyűjtemény &csatlakoztatása…');collection.SetName('Saját vágólap-felolvasó hanggyűjteményének csatlakoztatása')
    buttons.Add(mv,0,wx.RIGHT,8);buttons.Add(collection,0);box.Add(buttons,0,wx.ALL,10)
    status=wx.TextCtrl(dialog,value='A lista elérhető. A részleteket Tabbal éred el.',style=wx.TE_READONLY);status.SetName('Hangkezelés állapota');box.Add(status,0,wx.EXPAND|wx.ALL,10)
    close=dialog.CreateStdDialogButtonSizer(wx.CLOSE);box.Add(close,0,wx.EXPAND|wx.ALL,10)
    def announce(message):
        status.ChangeValue(message)
        try:
            from superdl import screenreader
            screenreader.speak(message)
        except Exception:
            pass
    entries=catalog.options()
    def selected(event=None):
        i=voices.GetSelection()
        if i<0:return
        entry=entries[i]
        performance=('Nagyobb gépigény, kísérleti és lassabb.' if entry.id.startswith('moss:') else 'CPU-n futó neurális motor.' if entry.id.startswith(('supertonic:','hu_HU-')) else 'Kis gépigényű régi hangmotor.')
        policy={'open':'Nyílt modell / hangadat; a hivatkozott licencek szerint.','freeware':'Ingyenes, eredeti csomagként terjeszthető, nem nyílt forrású motor.','own':'Saját példány. Szabad továbbterjesztési engedély nincs igazolva.','restricted':'A hangadat értékesítéséhez és fizetős termékbe építéséhez külön engedély kell. Ingyenes terjesztéskor a licencet meg kell tartani.','conditional':'A pontos helyi modellverzió licencét ellenőrizni kell.'}[entry.policy]
        details.ChangeValue(entry.name+'\n\n'+entry.source+'\n\n'+policy+'\n'+performance)
    def refresh():
        active={e.id for e in catalog.available()};index=max(0,voices.GetSelection())
        voices.Set([e.name+(' – csatlakoztatva' if e.id in active else ' – nincs csatlakoztatva') for e in entries]);voices.SetSelection(min(index,len(entries)-1));selected()
    def toggle(event):
        data=catalog.settings();data['include_own']=own.GetValue();catalog.save_settings(data);refresh()
    def add_collection(event):
        folder=valaszto.egy_mappa(dialog,'A meglévő vágólap-felolvasó főmappája')
        if not folder:return
        try:catalog.connect_collection(folder);refresh();announce('A saját hanggyűjtemény csatlakoztatva. A hangok a helyükön maradtak.')
        except Exception as exc:announce(str(exc))
    busy=[False];closing=[False]
    def add_multivox(event):
        folder=valaszto.egy_mappa(dialog,'A már meglévő eredeti Multivox 4 telepítő mappája')
        if not folder:return
        busy[0]=True;mv.Disable();collection.Disable();announce('Az eredeti Multivox csomag előkészítése…')
        def finish(error):
            busy[0]=False
            if closing[0]:return
            mv.Enable();collection.Enable();refresh();announce(error or 'A 24 magyar Multivox hang használatra kész.')
        def work():
            try:
                from .magyar_pack import import_multivox,ensure_bridge
                import_multivox(folder);ensure_bridge();error=''
            except Exception as exc:
                error = str(exc) + '\nA teljes csomag telepítése: ' + PACK_ROUTE + '.'
            wx.CallAfter(finish,error)
        threading.Thread(target=work,daemon=True).start()
    voices.Bind(wx.EVT_LISTBOX,selected);own.Bind(wx.EVT_CHECKBOX,toggle);mv.Bind(wx.EVT_BUTTON,add_multivox);collection.Bind(wx.EVT_BUTTON,add_collection)
    dialog.Bind(wx.EVT_BUTTON,lambda event:dialog.EndModal(wx.ID_CLOSE),id=wx.ID_CLOSE)
    dialog.SetSizer(box);refresh();voices.SetFocus()
    try:dialog.ShowModal()
    finally:closing[0]=True;dialog.Destroy()
