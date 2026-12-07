"""Super TTS: the complete offline Hungarian voice pack for SuperDL."""
_item = None


def register(core):
    global _item
    from .window import TTSFrame
    opener = core.register_window('supertts_module', TTSFrame)
    menu = core.add_menu('&Könyvek')
    _item = core.add_menu_item(menu, 'Super &TTS – magyar hangok…', opener,
        help='40 offline magyar hangprofil telepítése és forrásai')


def unregister(core):
    global _item
    if _item is not None:
        core.remove_menu_item(_item)
    _item = None
