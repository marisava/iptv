# IPTV

Автоматична збірка IPTV-плейлистів, VOD-каталогів та EPG.

## Структура
- `scripts/build_playlist.py` — завантаження джерел, фільтрація за мовою мовлення, очищення та об'єднання плейлистів, зіставлення EPG.
- `scripts/discover_channels.py` — пошук відкритих M3U-джерел у GitHub, перевірка доступності потоків та наявності відеодоріжки через FFprobe.
- `scripts/source_registry.json` — реєстр джерел із рівнями довіри та мовними позначками.
- `.github/workflows/update-playlist.yml` — збірка плейлистів та EPG кожні 12 годин і вручну.
- `.github/workflows/daily-discovery.yml` — щоденний пошук джерел і перевірка кандидатів.
- `tests/` — автоматичні тести.
- `docs/` — результати збірки.

## Мовна політика
До основного списку телеканалів включаються каталоги української (`ukr`), російської (`rus`) та білоруської (`bel`) мовлення. Країна походження каналу не використовується як заміна мови мовлення.

Нові або неперевірені джерела не публікуються автоматично. Для автопублікації джерело має бути позначене як `approved_public`, а потік має пройти технічну перевірку. Технічна доступність сама по собі не підтверджує право на повторне поширення.

## Результати
- `docs/channels.m3u` — телеканали.
- `docs/movies.m3u` — VOD-каталог фільмів, не список телеканалів.
- `docs/series.m3u` — VOD-каталог серіалів, не список телеканалів.
- `docs/iptv.m3u` — об'єднаний плейлист.
- `docs/epg.xml.gz` — телепрограма.
- `docs/build_manifest.json` — статистика збірки.
- `docs/discovery_candidates.m3u` — технічно перевірені кандидати для перегляду.
- `docs/approved_discovered_channels.m3u` — канали з дозволених джерел, які пройшли технічну перевірку.
- `docs/discovery_report.json` — звіт пошуку та перевірок.

## Посилання
- IPTV: https://raw.githubusercontent.com/marisava/iptv/main/docs/iptv.m3u
- Канали: https://raw.githubusercontent.com/marisava/iptv/main/docs/channels.m3u
- Фільми VOD: https://raw.githubusercontent.com/marisava/iptv/main/docs/movies.m3u
- Серіали VOD: https://raw.githubusercontent.com/marisava/iptv/main/docs/series.m3u
- EPG: https://raw.githubusercontent.com/marisava/iptv/main/docs/epg.xml.gz

## Джерела каналів
- Українська мова: https://iptv-org.github.io/iptv/languages/ukr.m3u
- Російська мова: https://iptv-org.github.io/iptv/languages/rus.m3u
- Білоруська мова: https://iptv-org.github.io/iptv/languages/bel.m3u
- EPG: https://epg.one/epg.xml.gz

## Локальний запуск
```bash
python -m unittest discover -s tests -v
python scripts/build_playlist.py
```
