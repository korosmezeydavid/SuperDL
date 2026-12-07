"""Hungarian text-to-IPA only. No eSpeak audio is requested or played."""
import os
import unicodedata


def normalize_punctuation(ipa):
    result=[]
    for char in ipa:
        if char in '.,!?;:':
            result.append(char)
        elif char in '-–—…':
            result.append('.' if char=='…' else ',')
        elif unicodedata.category(char).startswith('P'):
            result.append(' ')
        else:
            result.append(char)
    return ''.join(result)


def hungarian_ipa(text):
    import espeakng_loader
    os.environ['ESPEAK_DATA_PATH'] = espeakng_loader.get_data_path()
    from phonemizer.backend import EspeakBackend
    from phonemizer.separator import Separator
    EspeakBackend.set_library(espeakng_loader.get_library_path())
    backend = EspeakBackend('hu', with_stress=True, preserve_punctuation=True)
    ipa = backend.phonemize([text], separator=Separator(phone='|', word=' ', syllable=''), strip=True)[0]
    return normalize_punctuation(ipa)
