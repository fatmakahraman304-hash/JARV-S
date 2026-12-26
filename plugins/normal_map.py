"""User-initiated place search for FRIDAY's native, pannable street map."""
import json
import math
import os
import re
import threading
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PLUGIN = {
    'name': 'normal_map',
    'description': 'Control the native Turkish 2D Dünya Haritası within FRIDAY. Use action=open to open the world overview, action=close to return to CORE, or pass place to show a city, country, street or landmark (include known location context), or a place the user saved on the phone by its name (araba, şantiye). Driving route / yol tarifi / rota oluştur: action=route with origin and destination (ask for the origin when missing; never use an approximate IP location as a precise start; no live traffic or turn-by-turn).',
    'parameters': {'type': 'OBJECT', 'properties': {
        'action': {'type': 'STRING', 'enum': ['open', 'close', 'route'], 'description': 'open / close the world map, or route between origin and destination.'},
        'origin': {'type': 'STRING', 'description': 'route: start place'},
        'destination': {'type': 'STRING', 'description': 'route: destination'},
        'place': {'type': 'STRING', 'description': 'Place or full address, with city or country if known.'},
    }}}
_lock = threading.Lock()
_cache = {}
_CACHE_LIMIT = 128
_CACHE_SECONDS = 900
_last_request = 0.0


def map_command_for_text(text):
    text = " ".join(text.replace("İ", "i").casefold().split()).rstrip(".!?")
    text = re.sub(r"^(?:friday)[, ]+", "", text)
    match = re.fullmatch(r"(?:dünya haritası(?:nı)?|haritayı|harita) (aç|göster|kapat)", text)
    return match[1] != "kapat" if match else None


def search(place):
    global _last_request
    with _lock:
        key = " ".join(place.strip().casefold().split())
        cached = _cache.get(key)
        if cached and time.monotonic() - cached[0] < _CACHE_SECONDS:
            return [dict(item) for item in cached[1]]
        _cache.pop(key, None)
        time.sleep(max(0, 1.1 - (time.monotonic() - _last_request)))
        _last_request = time.monotonic()
        endpoint = (os.environ.get('FRIDAY_GEOCODER_URL') or os.environ.get('AETHER_GEOCODER_URL') or 'https://nominatim.openstreetmap.org/search')
        request = Request(endpoint + '?' + urlencode({'q':place, 'format':'jsonv2', 'limit':5, 'accept-language':'tr'}),
            headers={'User-Agent':'FridayPersonalMap/1.0 (https://github.com/fatmakahraman304-hash/FRIDAY)'})
        with urlopen(request, timeout=12) as response:
            values = json.loads(response.read(200000))
        if not isinstance(values, list):
            raise ValueError('Yer arama servisi geçersiz yanıt döndürdü.')
        results = []
        for item in values[:5]:
            if not isinstance(item, dict) or not isinstance(item.get('display_name'), str):
                continue
            try:
                lat, lon = float(item['lat']), float(item['lon'])
            except (KeyError, TypeError, ValueError):
                continue
            if not math.isfinite(lat) or not math.isfinite(lon) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            kind = item.get('addresstype', '')
            zoom = 5 if kind == 'country' else 10 if kind in {'state','province'} else 12 if kind in {'city','town','village'} else 16
            results.append({'name':str(item['display_name']), 'lat':lat, 'lon':lon, 'zoom':zoom})
        if results:
            if len(_cache) >= _CACHE_LIMIT:
                _cache.pop(next(iter(_cache)))
            _cache[key] = (time.monotonic(), results)
        return [dict(item) for item in results]


def saved_place(name):
    """A place the user saved by name on the phone ("arabayı buraya park ettim" → notes "konum: araba"), as a search result."""
    from memory.memory_manager import load_memory
    fold = lambda t: ' '.join(str(t).translate(str.maketrans('Iİ', 'ıi')).casefold().replace('benim ', '').split())  # noqa: E731
    asked = fold(name)
    for key, entry in ((load_memory() or {}).get('notes') or {}).items():
        if not str(key).startswith('konum: '):
            continue
        known = fold(str(key)[7:])
        extra = len(asked) - len(known)                  # "arabam", "şantiyeye": the name with an ending
        if not known or not (asked == known or (asked.startswith(known) and ' ' not in asked[len(known):] and extra <= (3 if len(known) > 3 else 2))):
            continue
        match = re.match(r'\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)', str(entry.get('value', '') if isinstance(entry, dict) else entry))
        if match and abs(float(match[1])) <= 90 and abs(float(match[2])) <= 180:
            return [{'name': str(key)[7:], 'lat': float(match[1]), 'lon': float(match[2]), 'zoom': 17}]
    return []


def find(place):
    return saved_place(place) or search(place)


def run(parameters, player=None, session_memory=None):
    action = parameters.get('action')
    if action == 'route' or (parameters.get('origin') and parameters.get('destination')):
        from plugins import _map_route
        return _map_route.start(parameters, player)
    if action in ('open', 'close'):
        show = getattr(player, 'show_world_map', None)
        if not callable(show):
            return 'Dünya Haritası için FRIDAY arayüzü açık olmalı.'
        show(action == 'open')
        return 'Dünya Haritası açılıyor.' if action == 'open' else 'Harita kapatılıyor.'
    place = str(parameters.get('place', '')).strip()
    if not place or len(place)>500:
        return 'Haritada açılacak yerin adını söyle.'
    if player is None or not callable(getattr(player, 'show_map_places', None)):
        return 'Normal harita için FRIDAY arayüzü açık olmalı.'
    def work():
        try:
            results = find(place)
            if results:
                player.show_map_places(results)
            else:
                player.write_log('HARİTA: Yer bulunamadı. Şehir veya ülkeyi de belirt.')
        except Exception:
            player.write_log('HARİTA: Yer arama servisine ulaşılamadı. Mevcut harita korundu; tekrar dene.')
    threading.Thread(target=work, daemon=True, name='friday-map-search').start()
    return 'Yer normal haritada aranıyor; birden fazla eşleşme varsa seçim gösterilecek.'
