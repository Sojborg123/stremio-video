"""Which episodes of an anime are not from its manga? From animefillerlist.com, where fans keep a list of that.
    python filler.py ID NAME      the id and the name of a show in Stremio's catalogue
Prints {"tt1:1:2": "filler"}, or "mixed" for those that are only partly so. Asks for each show once a month, and keeps the answer in filler.json.
That list counts through all seasons. So an episode only gets its mark if the name or the day it came out is the same as well."""
import html, json, re, sys, time
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))   # the bundled Python does not look next to the script
from titles import CATALOGUE, Failed, curl, get, number, plain

SITE, KEPT, MONTH = 'https://www.animefillerlist.com/shows', Path(__file__).with_name('filler.json'), 30 * 86400
KINDS = {'filler': 'filler', 'mixed_canon/filler': 'mixed'}


def page(url):
    text = curl(url, '-m', '30').stdout.decode('utf-8', 'replace')
    if '</html>' not in text:
        raise Failed('no answer')
    return text


def shows(text):
    """{plain name: part of the address}. Some have a second name in brackets: "Ace of the Diamond (Diamond no Ace)". A first name goes before another show's second one."""
    listed = [(where, html.unescape(name)) for where, name in re.findall(r'href="/shows/([a-z0-9-]+)"[^>]*>([^<]+)<', text)]
    found = {}
    for ways in (lambda name: [name, re.sub(r'\([^)]*\)', '', name)], lambda name: re.findall(r'\(([^)]+)\)', name)):
        for where, name in listed:
            for one in ways(name):
                found.setdefault(plain(one), where)
    return found


def rows(text):
    """[(number, name, kind, day)]"""
    out = []
    for kind, body in re.findall(r'<tr class="(\S+) (?:odd|even)" id="eps-\d+">(.*?)</tr>', text, re.S):
        cell = lambda name: html.unescape(re.sub(r'<[^>]+>', '', (re.search(rf'<td class="{name}">(.*?)</td>', body, re.S) or ['', ''])[1])).strip()
        out.append((int(cell('Number') or 0), cell('Title'), kind, cell('Date')))
    return out


def near(a, b):
    """Is it about the same day? Zones and streaming services differ by a day or two."""
    try:
        return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days) <= 2
    except ValueError:
        return False


def alike(a, b):
    a, b = plain(a), plain(b)
    return bool(a and b) and (a == b or SequenceMatcher(None, a, b).ratio() > 0.75)


def match(videos, listed):
    """{episode: "filler" or "mixed"}"""
    videos = sorted((v for v in videos if number(v)[0]), key=number)
    by_number, marks = {n: row for n, *row in listed}, {}
    for count, v in enumerate(videos, 1):
        name, day = v.get('name') or v.get('title') or '', v.get('released') or ''
        fits = lambda row: bool(row) and (alike(name, row[0]) or near(day, row[2]))
        row = by_number.get(count)
        if not fits(row):   # one list has an episode more than the other before this one
            row = next((by_number[n] for gap in range(1, 6) for n in (count - gap, count + gap) if n in by_number and alike(name, by_number[n][0]) and near(day, by_number[n][2])), None)
        if row and row[1] in KINDS:
            marks[v['id']] = KINDS[row[1]]
    return marks


def main(id_, name):
    try:
        kept = json.loads(KEPT.read_text('utf-8'))
    except (OSError, ValueError):
        kept = {}
    known = kept.get(id_)
    if not known or time.time() - known['at'] > MONTH:
        try:
            if time.time() - kept.get('shows', {}).get('at', 0) > MONTH:
                kept['shows'] = {'at': time.time(), 'marks': shows(page(SITE))}
            where = kept['shows']['marks'].get(plain(name))
            marks = match(get(f'{CATALOGUE}/meta/series/{id_}.json')['meta'].get('videos') or [], rows(page(f'{SITE}/{where}'))) if where else {}
            known = kept[id_] = {'at': time.time(), 'marks': marks}
            draft = KEPT.with_suffix('.tmp')
            draft.write_text(json.dumps(kept), 'utf-8')
            draft.replace(KEPT)
        except (Failed, KeyError, OSError):
            known = known or {'marks': {}}
    print(json.dumps(known['marks']))


if __name__ == '__main__':
    main(*sys.argv[1:])
