# IPTV

Автоматична збірка IPTV-плейлистів та EPG.

## Структура
- `scripts/build_playlist.py` — завантаження джерел, очищення та об'єднання плейлистів, зіставлення EPG.
- `.github/workflows/update-playlist.yml` — автоматичний запуск кожні 6 годин і вручну.
- `tests/test_build_playlist.py` — базові тести.
- `docs/` — результати збірки.

## Результати
- `docs/channels.m3u`
- `docs/movies.m3u`
- `docs/series.m3u`
- `docs/iptv.m3u`
- `docs/epg.xml.gz`
- `docs/build_manifest.json`

## Посилання
- IPTV: https://raw.githubusercontent.com/marisava/iptv/main/docs/iptv.m3u
- EPG: https://raw.githubusercontent.com/marisava/iptv/main/docs/epg.xml.gz

## Джерела
- Україна: https://dearbulut.github.io/iptv/playlists/country/ua.m3u
- Росія: https://dearbulut.github.io/iptv/playlists/country/ru.m3u
- Білорусь: https://dearbulut.github.io/iptv/playlists/country/by.m3u
- EPG: https://epg.one/epg.xml.gz

## Запуск
```bash
python scripts/build_playlist.py
python -m unittest discover -s tests -v
```
