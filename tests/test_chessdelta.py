"""Behavioral tests: annotate -> analyze -> export -> compare on an anonymous 3-game fixture.

The engine test needs Stockfish (`chessdelta setup` or STOCKFISH=path); it is skipped otherwise.
"""
import copy, json, os, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import chessdelta as cd  # noqa: E402

PGN = os.path.join(HERE, 'fixtures', 'sample.pgn')


def test_game_id_and_url_cover_both_sites():
    text = open(PGN, encoding='utf-8').read().split('\n\n[Event')
    assert cd.game_id(text[0]) == '1001'
    assert cd.game_id('[Event' + text[1]) == 'abcd1234'
    assert cd.game_url('1001') == 'https://www.chess.com/game/live/1001'
    assert cd.game_url('abcd1234') == 'https://lichess.org/abcd1234'


def test_read_games_skips_daily_and_other_players():
    assert len(cd.read_games(PGN, 'PlayerA', '')) == 2
    assert len(cd.read_games(PGN, 'PlayerA', '2025-01-02')) == 1
    assert cd.read_games(PGN, 'nobody', '') == []


def test_clock_band():
    assert cd.clock_band(0.05) == 'under 10% clock'
    assert cd.clock_band(0.9) == 'over 50% clock'
    assert cd.clock_band(float('nan')) == 'no clock'


def _metrics(top_label, top_rate, labels_rates, punish=0.5):
    cl = [dict(label=top_label, per_100=top_rate, motif='m')] + [dict(label=l, per_100=r, motif='m') for l, r in labels_rates]
    return dict(motifs=[dict(motif='m', per_game=top_rate / 100)], punish_rate=punish, clusters=cl)


@pytest.mark.parametrize('new,verdict', [
    (_metrics('B', 9.0, [('A', 5.0)]), 'corrected'),        # top changed, old top dropped 50%
    (_metrics('B', 12.0, [('A', 10.0)]), 're-described'),   # top changed, old top barely moved
    (_metrics('A', 7.0, [('B', 3.0)]), 'improving'),        # same top, dropped
    (_metrics('A', 10.0, [('B', 3.0)]), 'not moving: split or re-rank this cluster'),
])
def test_compare_verdicts(new, verdict):
    old = _metrics('A', 10.0, [('B', 6.0)])
    assert cd.compare(old, new)['verdict'] == verdict


def test_compare_without_clusters():
    old = _metrics('A', 10.0, []); old.pop('clusters')
    assert cd.compare(old, copy.deepcopy(old))['verdict'] == 'no clusters'


@pytest.mark.skipif(not cd.find_stockfish(), reason='stockfish not installed')
def test_pipeline_end_to_end(tmp_path):
    work = str(tmp_path / 'work')
    cd.main(['annotate', '--pgn', PGN, '--user', 'PlayerA', '--work', work, '--nodes', '20000', '--procs', '1'])
    cd.main(['analyze', '--user', 'PlayerA', '--work', work, '--min-n', '1'])
    met = json.load(open(os.path.join(work, 'metrics.json'), encoding='utf-8'))
    assert met['games'] == 2
    motifs = {m['motif'] for m in met['motifs']}
    assert 'allowed mate <=3' in motifs        # 3...Nf6?? allows Qxf7#
    assert 'hung moved piece' in motifs        # 3.Qxe5+?? Nxe5
    assert met['clusters'] and met['clusters'][0]['score'] >= met['clusters'][-1]['score']
    report = open(os.path.join(work, 'report.md'), encoding='utf-8').read()
    assert 'lichess.org/training/hangingPiece' in report
    links = open(os.path.join(work, 'delta_positions.csv'), encoding='utf-8').read()
    assert 'https://lichess.org/abcd1234' in links and 'chess.com/game/live/1001' in links

    cd.main(['export', '--work', work])
    import chess, chess.pgn
    with open(os.path.join(work, 'drills.pgn'), encoding='utf-8') as f:
        drills = []
        while (g := chess.pgn.read_game(f)) is not None: drills.append(g)
    assert len(drills) >= 2
    for g in drills:   # each puzzle's solution is a legal move from its start position
        assert g.board().is_legal(g.variations[0].move)
    note = lambda n: ' '.join(n.comments) if hasattr(n, 'comments') else n.comment
    assert any('Qxe5' in note(g.variations[0]) for g in drills)
