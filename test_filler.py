"""Checks filler.py with made-up lists, without the internet."""
import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import filler
assert filler.shows('<a href="/shows/one-pace">One Pace (One Piece)</a><a href="/shows/one-piece" x="1">One Piece</a><a href="/shows/ace">Ace of the Diamond (Diamond no Ace)</a>') == {
    'onepaceonepiece': 'one-pace', 'onepace': 'one-pace', 'onepiece': 'one-piece', 'aceofthediamonddiamondnoace': 'ace', 'aceofthediamond': 'ace', 'diamondnoace': 'ace'}
row = lambda n, name, kind, day, side='odd': f'<tr class="{kind} {side}" id="eps-{n}"><td class="Number">{n}</td><td class="Title"><a href="/x" rel="nofollow">{name}</a></td><td class="Type"><span>?</span></td><td class="Date">{day}</td> </tr>'
listed = filler.rows(row(1, 'The Start', 'manga_canon', '2020-01-01') + row(2, 'A Man&#039;s Vow', 'mixed_canon/filler', '2020-01-08', 'even') + row(3, 'Beach Day', 'filler', '2020-01-15') + row(4, 'Recap', 'filler', '2020-01-22', 'even') + row(5, 'Back to It', 'manga_canon', '2020-01-29'))
assert listed[1] == (2, "A Man's Vow", 'mixed_canon/filler', '2020-01-08')
video = lambda season, n, name, day: {'id': f'tt1:{season}:{n}', 'season': season, 'number': n, 'name': name, 'released': f'{day}T09:30:00.000Z'}
# Season 0 does not count. Another translation with the same day, and the same name on another day. Here the recap is missing, so the numbers after it are off by one.
videos = [video(0, 1, 'Special', '2019-01-01'), video(1, 1, 'The Start', '2020-01-01'), video(1, 2, 'The Promise of a Boy', '2020-01-09'), video(2, 1, 'Beach Day!', '2021-05-05'), video(2, 2, 'Back to It', '2020-01-29')]
assert filler.match(videos, listed) == {'tt1:1:2': 'mixed', 'tt1:2:1': 'filler'}, filler.match(videos, listed)
assert filler.match([video(1, 1, 'Something Else', '1999-01-01')], [(1, 'Beach Day', 'filler', '2020-01-15')]) == {}   # not the same show after all
print('all good')
