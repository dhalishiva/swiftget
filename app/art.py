"""Small vector icons rendered by the desktop's SVG loader."""
from gi.repository import GdkPixbuf, Gtk

PATHS = {
    'all': 'M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z',
    'down': 'M12 3v12m-5-5 5 5 5-5M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4',
    'pause': 'M8 5v14M16 5v14',
    'play': 'M7 4l12 8-12 8z',
    'done': 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12l3 3 7-7',
    'error': 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 7v6m0 3v.3',
    'folder': 'M2 7V5a1 1 0 0 1 1-1h6l3 3h9a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zM2 10h20',
    'settings': 'M3 7h4m5 0h9M3 17h9m5 0h4M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M17 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
    'add': 'M12 4v16M4 12h16',
    'video': 'M4 4h16v16H4zM10 9l5 3-5 3z',
    'music': 'M9 17V6l11-3v12M9 17a3 3 0 1 1-6 0 3 3 0 1 1 6 0M20 15a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
    'file': 'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6M9 17h5',
    'archive': 'M3 4h18v4H3zM5 8v12h14V8M10 12h4',
    'image': 'M3 4h18v16H3zM3 18l5-5 3 3 5-6 5 6M9 9a1 1 0 1 1-2 0 1 1 0 1 1 2 0',
    'remove': 'M5 5l14 14M5 19 19 5',
    'speed': 'M3 17a10 10 0 1 1 18 0M12 14l5-6M14 15a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
    'copy': 'M9 8h11v13H9zM5 15H4V3h11v1',
}
COLORS = {'video': '#9551da', 'music': '#dc5383', 'archive': '#c37819',
          'file': '#4464dc', 'image': '#098f85'}
CACHE = {}


def svg(content):
    loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
    loader.write(content.encode('utf8'))
    loader.close()
    return loader.get_pixbuf()


def icon(name, size=18, color='#535f7a', tile=False):
    key = name, size, color, tile
    if key not in CACHE:
        field, rect = '0 0 24 24', ''
        if tile:
            color = COLORS[name]
            field = '-9 -9 42 42'
            rect = '<rect x="-9" y="-9" width="42" height="42" rx="10" fill="{}" opacity=".10"/>'.format(color)
        CACHE[key] = svg('<svg xmlns="http://www.w3.org/2000/svg" width="{0}" height="{0}" viewBox="{1}">{2}'
                         '<path stroke="{3}" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round" '
                         'fill="none" d="{4}"/></svg>'.format(size, field, rect, color, PATHS[name]))
    return Gtk.Image.new_from_pixbuf(CACHE[key])


def illustration():
    return Gtk.Image.new_from_pixbuf(svg('''<svg xmlns="http://www.w3.org/2000/svg" width="206" height="140" viewBox="0 0 206 140">
      <circle cx="103" cy="71" r="64" fill="#f1f2ff"/>
      <g stroke="#7c82ed" stroke-width="2.5" stroke-linecap="round"><path d="M22 84h8m-4-4v8M158 19h10m-5-5v10"/></g>
      <g fill="#4bc5aa"><circle cx="47" cy="29" r="4"/><circle cx="182" cy="78" r="3"/></g>
      <path d="M50 65Q49 55 60 55h86q9 0 10 10l9 38H41Z" fill="#abb5fa"/>
      <g transform="rotate(9 103 64)"><rect x="72" y="22" width="64" height="78" rx="8" fill="white" stroke="#d2d6fc" stroke-width="2"/>
      <path d="M105 36v31M92 54l13 13 13-13" stroke="#5554df" stroke-width="6" fill="none" stroke-linecap="round" stroke-linejoin="round"/></g>
      <path d="M42 88q0-6 6-6h33l9 13h27l9-13h32q6 0 6 6v19q0 10-10 10H52q-10 0-10-10Z" fill="#5352da"/>
      <path d="M55 105h18" stroke="#76f7d8" stroke-width="4" stroke-linecap="round"/>
    </svg>'''))
