"""Voice licensing boundaries, native package integrity and shared book wiring."""
import io,json,threading,wave
from pathlib import Path
import pytest
from modules_src.konyvek.konyvek_mod import magyar_catalog as cat,magyar_engine as eng

def test_catalog_sources_and_hungarian_only():
    entries=cat.catalog();assert len(entries)==53
    assert len({e.id for e in entries})==len(entries)
    assert all(e.source and e.policy for e in entries)
    assert not any(e.id.startswith('kokoro') for e in entries)
    assert len([e for e in entries if e.id.startswith('retro_multivox:')])==24
    assert all(e.policy=='own' for e in entries if e.id.startswith(('retro_flexvoice:','retro_sapi:','retro_dec:','retro_sam:')))
    assert all('OpenRAIL' in e.source for e in entries if e.id.startswith('supertonic:'))

def test_existing_flex_is_automatic_and_other_old_voices_are_opt_in(tmp_path,monkeypatch):
    monkeypatch.setenv('SUPERDL_MAGYAR_HOME',str(tmp_path/'config'))
    root=tmp_path/'collection';path=root/'models/retro/flexvoice/synthDrivers/Hungarian/Zita.bin';path.parent.mkdir(parents=True);path.write_bytes(b'local')
    for name in ['fvwrap.dll','FlexVoice_3_01_001.dll','English/Tom.bin']:
        p=root/'models/retro/flexvoice/synthDrivers'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'local')
    cat.save_settings({'collection':str(root)})
    (root/'sam_worker.py').write_bytes(b'local')
    assert len(cat.available())==4  # Existing FlexVoice needs no extra checkbox.
    cat.save_settings({'collection':str(root),'include_own':True})
    assert len(cat.available())==6

def test_multivox_without_collection(tmp_path,monkeypatch):
    monkeypatch.setenv('SUPERDL_MAGYAR_HOME',str(tmp_path))
    (tmp_path/'multivox').mkdir();(tmp_path/'multivox/mvox4tts.dll').write_bytes(b'local')
    assert len(cat.available())==24

def test_bad_collection_never_saved(tmp_path,monkeypatch):
    monkeypatch.setenv('SUPERDL_MAGYAR_HOME',str(tmp_path/'settings'))
    with pytest.raises(ValueError):cat.connect_collection(tmp_path)
    assert not cat.settings()

def test_cancellation_scopes_do_not_leak():
    assert not cat.cancelled()
    with cat.bind_cancel(lambda:True):
        with pytest.raises(eng.Cancelled):eng.check()
        with cat.bind_cancel(lambda:False):assert not cat.cancelled()
        assert cat.cancelled()
    assert not cat.cancelled()

def test_cancelled_write_preserves_existing(tmp_path):
    target=tmp_path/'keep.wav';target.write_bytes(b'keep')
    with cat.bind_cancel(lambda:True),pytest.raises(eng.Cancelled):eng.write_audio(b'bad',str(tmp_path/'keep'))
    assert target.read_bytes()==b'keep'
    assert not list(tmp_path.glob('.*'))

def test_source_is_also_in_audiobook_outro():
    from superdl import audiobook
    source=eng.HungarianEngine().source_line('retro_multivox:15:hu')
    assert 'BME TTT' in source
    assert source in audiobook.zaro_szoveg(eng.HungarianEngine(),'retro_multivox:15:hu')

def test_both_book_windows_register_the_new_engine():
    from modules_src.konyvek.konyvek_mod import readerwin,bookwin
    assert cat.KEY in readerwin.READ_ENGINE_KEYS and cat.KEY in bookwin.ENGINE_ORDER
    assert 'sherpa' in readerwin.READ_ENGINE_KEYS and 'edge' in bookwin.ENGINE_ORDER

def test_source_module_corrects_supertonic_model_license(tmp_path):
    from modules_src.konyvek.konyvek_mod import sherpa_voices
    folder=tmp_path/'supertonic';folder.mkdir();path=folder/'voice.json'
    path.write_text(json.dumps({'engine':'supertonic','speakers':{'0':'F1'}}),encoding='utf-8')
    entries=sherpa_voices.discover([tmp_path])
    assert 'OpenRAIL-M' in entries[0].name and 'OpenRAIL-M' in entries[0].source

def test_original_multivox_import_rejects_changed_archive(tmp_path,monkeypatch):
    from modules_src.konyvek.konyvek_mod.magyar_pack import import_multivox
    monkeypatch.setenv('SUPERDL_MAGYAR_HOME',str(tmp_path/'settings'))
    (tmp_path/'data1.cab').write_bytes(b'changed')
    with pytest.raises(ValueError):import_multivox(tmp_path)
    assert not (tmp_path/'settings/multivox').exists()


def test_old_voice_response_cannot_replace_new_engine_list():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from modules_src.konyvek.konyvek_mod.bookwin import BookFrame
    frame=SimpleNamespace(_engine_key=lambda:cat.KEY,_voice_serial=2,_closing=False,SetStatusText=Mock())
    BookFrame._show_voices(frame,[],None,'edge',1)
    frame.SetStatusText.assert_not_called()


def test_cancelled_preview_callback_cannot_play():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from modules_src.konyvek.konyvek_mod.bookwin import BookFrame
    event=threading.Event();event.set()
    frame=SimpleNamespace(_closing=False,SetStatusText=Mock(),preview=SimpleNamespace(play=Mock()))
    BookFrame._play_preview(frame,'old.wav','old',event)
    frame.preview.play.assert_not_called()


def test_old_core_voice_constructor_is_supported(tmp_path,monkeypatch):
    from superdl import tts
    class OldVoice:
        def __init__(self,id,name,lang=''):self.id=id;self.name=name;self.lang=lang
    monkeypatch.setattr(tts,'Voice',OldVoice)
    monkeypatch.setenv('SUPERDL_MAGYAR_HOME',str(tmp_path))
    (tmp_path/'multivox').mkdir();(tmp_path/'multivox/mvox4tts.dll').write_bytes(b'local')
    voices=eng.HungarianEngine().voices()
    assert len(voices)==24 and voices[0].source and voices[0].playable


def test_ready_pack_needs_no_connected_collection(tmp_path,monkeypatch):
    monkeypatch.setenv('SUPERDL_MAGYAR_HOME',str(tmp_path))
    for relative in ['runtime/SuperDLHungarianTTS/SuperDLHungarianTTS.exe','moss/models/MOSS-TTS-Nano-100M-ONNX/browser_poc_manifest.json','mbrola/hu1']:
        p=tmp_path/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'local')
    assert cat.collection_root() is None
    assert {e.id for e in cat.available()}=={'moss:Ava:hu','moss:Bella:hu','retro_mbrola:hu1'}


def test_prepared_sherpa_replaces_duplicate_collection_entries(monkeypatch):
    prepared=cat.Entry('packed_sherpa:anna:0','Anna','CC0','open',backend_id='prepared')
    monkeypatch.setattr(cat,'packed_sherpa',lambda:[prepared])
    options=cat.options()
    assert options[0] is prepared
    assert not any(e.id.startswith(('hu_HU-','supertonic:')) for e in options)
    assert any(e.id.startswith('retro_multivox:') for e in options)
