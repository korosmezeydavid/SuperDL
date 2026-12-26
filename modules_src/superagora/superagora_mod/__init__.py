"""Super Agora native Windows module."""
APP_TITLE = 'Super Agora – A te közösséged!'
_item = None


def register(core):
    global _item
    from .window import AgoraFrame
    opener = core.register_window('superagora_module', lambda parent: AgoraFrame(parent, core))
    menu = core.add_submenu('&Kommunikáció', '&Super Agora')
    _item = core.add_menu_item(menu, '&Super Agora…', opener,
                               help=APP_TITLE)


def unregister(core):
    global _item
    if _item is not None:
        core.remove_menu_item(_item)
        _item = None
