#!/usr/bin/env python3
"""chessdelta - rank a player's correctable deltas from a chess.com or Lichess PGN export.

  chessdelta setup
  chessdelta annotate --pgn games.pgn --user NAME [--work work] [--nodes 30000] [--since 2024-01-01]
  chessdelta analyze  --user NAME [--work work]
  chessdelta export   [--work work] [--per-motif 25]
  chessdelta compare  OLD/metrics.json NEW/metrics.json

annotate is resumable/incremental: re-run with a newer export and only new games are evaluated.
analyze writes work/metrics.json, work/report.md, work/delta_positions.csv.
export writes work/drills.pgn; compare applies the loop's convergence criterion to two analyze runs.
"""
import argparse, csv, io, json, os, platform, re, sys, tarfile, urllib.request, zipfile, multiprocessing as mp
HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, 'vendor')
sys.path.insert(0, os.path.join(VENDOR, 'python-chess'))

SF_TAG = 'sf_17.1'
SF_ASSETS = {  # (system, avx2) -> asset
    ('Linux', True): 'stockfish-ubuntu-x86-64-avx2.tar', ('Linux', False): 'stockfish-ubuntu-x86-64.tar',
    ('Windows', True): 'stockfish-windows-x86-64-avx2.zip', ('Windows', False): 'stockfish-windows-x86-64.zip',
    ('Darwin', True): 'stockfish-macos-m1-apple-silicon.tar', ('Darwin', False): 'stockfish-macos-x86-64.tar'}

# ---------------------------------------------------------------- setup
def find_stockfish():
    if os.environ.get('STOCKFISH'): return os.environ['STOCKFISH']
    for root, _, files in os.walk(os.path.join(VENDOR, 'stockfish')):
        for f in files:
            if f.startswith('stockfish') and not f.endswith(('.tar', '.zip', '.md', '.txt', '.cff')):
                return os.path.join(root, f)
    from shutil import which
    return which('stockfish')

def cmd_setup(a):
    os.makedirs(VENDOR, exist_ok=True)
    try:
        import chess  # noqa
        print('python-chess OK')
    except ImportError:
        print('fetching python-chess from GitHub ...')
        url = 'https://codeload.github.com/niklasf/python-chess/zip/refs/heads/master'
        try:
            z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(url).read())); z.extractall(VENDOR)
            os.rename(os.path.join(VENDOR, 'python-chess-master'), os.path.join(VENDOR, 'python-chess'))
        except Exception as e:
            print('  download failed (%s); trying git clone' % e)
            os.system('git clone -q --depth 1 https://github.com/niklasf/python-chess.git "%s"' % os.path.join(VENDOR, 'python-chess'))
    if find_stockfish():
        print('stockfish OK:', find_stockfish()); return
    sysname = platform.system()
    avx2 = True
    if sysname == 'Linux':
        avx2 = 'avx2' in open('/proc/cpuinfo').read()
    elif sysname == 'Darwin':
        avx2 = platform.machine() == 'arm64'
    asset = SF_ASSETS[(sysname, avx2)]
    url = 'https://github.com/official-stockfish/Stockfish/releases/download/%s/%s' % (SF_TAG, asset)
    print('fetching', url)
    data = urllib.request.urlopen(url).read()
    dest = os.path.join(VENDOR, 'stockfish')
    if asset.endswith('.zip'): zipfile.ZipFile(io.BytesIO(data)).extractall(dest)
    else: tarfile.open(fileobj=io.BytesIO(data)).extractall(dest)
    sf = find_stockfish(); os.chmod(sf, 0o755); print('stockfish OK:', sf)

# ---------------------------------------------------------------- annotate
FIELDS = ['gid','date','time','tc','tclass','color','user_elo','opp_elo','score','term','opening','eco',
          'ply','fullmove','is_user','fen','move','san','best','best_san','clk',
          'ev_before','mate_before','ev_after','mate_after','captured','piece','is_check']

def time_class(tc):
    if tc.startswith('1/') or tc in ('-', ''): return 'daily'
    b, _, i = tc.partition('+'); t = int(b) + 40*int(i or 0)
    return 'bullet' if t < 180 else 'blitz' if t < 600 else 'rapid'

def termination(h, user):
    t = h.get('Termination', '').lower()
    for k, v in [('checkmate','checkmate'),('resignation','resignation'),('time vs insufficient','timeout-insufficient'),
                 ('on time','timeout'),('abandon','abandoned'),('stalemate','stalemate'),('repetition','repetition'),
                 ('insufficient','insufficient'),('agreement','agreement'),('50','50-move')]:
        if k in t: return v
    return 'other'

def score_for(h, user):
    r = h.get('Result'); white = h.get('White', '').lower() == user.lower()
    return {'1-0': 1.0 if white else 0.0, '0-1': 0.0 if white else 1.0}.get(r, 0.5)

def opening_name(h):
    u = h.get('ECOUrl', '')   # chess.com; Lichess puts the name in [Opening]
    if u: return u.rsplit('/', 1)[-1].replace('-', ' ')
    return re.sub(r'[:,].*', '', h.get('Opening', '')).strip() or h.get('ECO', '') or 'Unknown'

def game_id(pgn_text):
    """chess.com: numeric id from [Link]; Lichess: 8-char id from [Site]."""
    m = re.search(r'\[(?:Link|Site) "https?://[^"]*?/([A-Za-z0-9]+)/?"\]', pgn_text)
    return m[1] if m else ''

def game_url(gid):
    gid = str(gid)
    return 'https://www.chess.com/game/live/' + gid if gid.isdigit() else 'https://lichess.org/' + gid

def read_games(pgn_path, user, since):
    import chess.pgn
    out = []
    with open(pgn_path, encoding='utf-8', errors='replace') as f:
        while True:
            g = chess.pgn.read_game(f)
            if g is None: break
            h = g.headers
            if h.get('Variant') or user.lower() not in (h.get('White','').lower(), h.get('Black','').lower()): continue
            if time_class(h.get('TimeControl','-')) == 'daily': continue
            d = h.get('UTCDate', h.get('Date', '')).replace('.', '-')
            if since and d < since: continue
            out.append(str(g))
    return out

def _work(args):
    pgn_text, user, sf, nodes = args
    import chess, chess.pgn, chess.engine
    g = chess.pgn.read_game(io.StringIO(pgn_text)); h = g.headers
    color = chess.WHITE if h['White'].lower() == user.lower() else chess.BLACK
    gid = game_id(pgn_text)
    nodes_list = list(g.mainline()); b = g.board(); positions = [b.copy()]
    for n in nodes_list: b.push(n.move); positions.append(b.copy())
    eng = chess.engine.SimpleEngine.popen_uci(sf); eng.configure({'Threads': 1, 'Hash': 32})
    evals = []
    for p in positions:
        if p.is_game_over(): evals.append((None, None, None)); continue
        info = eng.analyse(p, chess.engine.Limit(nodes=nodes)); s = info['score'].pov(color)
        pv = info.get('pv') or [None]
        evals.append((None, s.mate(), pv[0]) if s.mate() is not None else (s.score(), None, pv[0]))
    eng.quit()
    common = dict(gid=gid, date=h.get('UTCDate','').replace('.', '-'), time=h.get('UTCTime',''), tc=h.get('TimeControl'),
                  tclass=time_class(h.get('TimeControl','-')), color='w' if color else 'b',
                  user_elo=h.get('WhiteElo' if color else 'BlackElo'), opp_elo=h.get('BlackElo' if color else 'WhiteElo'),
                  score=score_for(h, user), term=termination(h, user), opening=opening_name(h), eco=h.get('ECO'))
    rows = []
    for i, n in enumerate(nodes_list):
        p, mv, nxt = positions[i], n.move, positions[i+1]
        cp0, m0, best = evals[i]; cp1, m1, _ = evals[i+1]
        if nxt.is_checkmate(): cp1, m1 = (100000 if p.turn == color else -100000), None
        elif nxt.is_game_over(): cp1, m1 = 0, None
        cap = p.piece_at(mv.to_square)
        if p.is_en_passant(mv): cap = chess.Piece(chess.PAWN, not p.turn)
        ck = n.clock()
        rows.append(dict(common, ply=i, fullmove=p.fullmove_number, is_user=int(p.turn == color), fen=p.fen(),
            move=mv.uci(), san=p.san(mv), best=best.uci() if best else '', best_san=p.san(best) if best else '',
            clk='' if ck is None else ck, ev_before='' if cp0 is None else cp0, mate_before='' if m0 is None else m0,
            ev_after='' if cp1 is None else cp1, mate_after='' if m1 is None else m1,
            captured=cap.symbol().lower() if cap else '', piece=p.piece_at(mv.from_square).symbol().lower(),
            is_check=int(nxt.is_check())))
    return rows

def cmd_annotate(a):
    sf = find_stockfish()
    if not sf: sys.exit('stockfish not found: run `setup` or set STOCKFISH=path')
    os.makedirs(a.work, exist_ok=True); out = os.path.join(a.work, 'moves.csv')
    done = set()
    if os.path.exists(out):
        with open(out, encoding='utf-8', newline='') as f: done = {r['gid'] for r in csv.DictReader(f)}
    games = read_games(a.pgn, a.user, a.since)
    todo = [g for g in games if game_id(g) not in done]
    if a.limit: todo = todo[:a.limit]
    print('%d games in export, %d already annotated, %d to do (~%.0f min)' %
          (len(games), len(done), len(todo), len(todo)*3.0*a.nodes/30000/(a.procs or mp.cpu_count())/60))
    new = not os.path.exists(out)
    with open(out, 'a', newline='', encoding='utf-8') as f, mp.Pool(a.procs or mp.cpu_count()) as pool:
        w = csv.DictWriter(f, FIELDS)
        if new: w.writeheader()
        for k, rows in enumerate(pool.imap_unordered(_work, [(g, a.user, sf, a.nodes) for g in todo], chunksize=2)):
            w.writerows(rows); f.flush()
            if k % 50 == 0: print(' ', k, flush=True)
    print('annotated ->', out)

# ---------------------------------------------------------------- analyze
def cmd_analyze(a):
    import numpy as np, pandas as pd, chess
    m = pd.read_csv(os.path.join(a.work, 'moves.csv'), dtype={'gid': str}).drop_duplicates(['gid','ply'])
    m = m[m.tclass.isin(a.classes.split(','))].sort_values(['gid','ply']).reset_index(drop=True)

    def W(cp, mate):
        w = 50 + 50*(2/(1+np.exp(-0.00368208*np.clip(cp.fillna(0), -2000, 2000)))-1)
        w = np.where(mate.notna() & (mate > 0), 100, w); w = np.where(mate.notna() & (mate < 0), 0, w)
        return np.where(cp >= 100000, 100, np.where(cp <= -100000, 0, w))
    m['w0'] = W(m.ev_before, m.mate_before); m['w1'] = W(m.ev_after, m.mate_after)
    m['loss'] = np.where(m.is_user == 1, m.w0 - m.w1, m.w1 - m.w0)
    VAL = {'n':3,'b':3,'r':5,'q':9}
    m['npm'] = m.fen.map(lambda f: sum(VAL.get(c.lower(), 0) for c in f.split()[0]))
    m['phase'] = np.where(m.fullmove <= 10, 'opening', np.where(m.npm <= 20, 'endgame', 'middlegame'))
    base = pd.to_numeric(m.tc.astype(str).str.split('+').str[0], errors='coerce')
    m['clk'] = pd.to_numeric(m.clk, errors='coerce'); m['clkfrac'] = m.clk / base
    for c in ['move','best','captured']: m['nx_'+c] = m.groupby('gid')[c].shift(-1)
    m['opp_prev_loss'] = m.groupby('gid').loss.shift(1)

    U = m[m.is_user == 1].copy(); N = U.gid.nunique()
    U['blunder'] = U.loss >= 30
    def motif(r):
        if not r.blunder: return ''
        if pd.notna(r.mate_before) and r.mate_before > 0 and r.ev_after < 100000 and not (pd.notna(r.mate_after) and r.mate_after > 0):
            return 'missed mate'
        if r.ev_after <= -100000 or (pd.notna(r.mate_after) and -3 <= r.mate_after < 0): return 'allowed mate <=3'
        if r.opp_prev_loss >= 30 and r.w0 >= 60: return 'missed punish of opp blunder'
        b0 = chess.Board(r.fen); b = b0.copy(); mv = chess.Move.from_uci(r.move); b.push(mv)
        if isinstance(r.nx_best, str) and r.nx_best:
            om = chess.Move.from_uci(r.nx_best)
            if b.is_capture(om): return 'hung moved piece' if om.to_square == mv.to_square else 'hung other piece'
            if b.gives_check(om): return 'allowed check tactic'
        if isinstance(r.best, str) and r.best and b0.is_capture(chess.Move.from_uci(r.best)) and not b0.is_capture(mv):
            return 'missed free capture'
        return 'other'
    U['motif'] = U.apply(motif, axis=1); U['realized'] = U.nx_move == U.nx_best

    G = m.groupby('gid').agg(score=('score','first'), term=('term','first'), color=('color','first'),
        opening=('opening','first'), tclass=('tclass','first'), date=('date','first'), time=('time','first'),
        user_elo=('user_elo','first'), opp_elo=('opp_elo','first'), wmax=('w1','max'), wlast=('w1','last'))
    G['w20'] = m[m.ply == 19].set_index('gid').w1
    G['c20'] = U[U.fullmove == 20].set_index('gid').clkfrac
    G['exp'] = 1/(1+10**((G.opp_elo - G.user_elo)/400)); G['over'] = G.score - G.exp
    G['opening'] = G.opening.fillna('Unknown').astype(str)
    G['fam'] = G.opening.str.extract(r"^((?:\S+\s){0,3}?(?:Opening|Defense|Game|Gambit|Attack|System))")[0]
    G['fam'] = G.fam.fillna(G.opening.str.split().str[:2].str.join(' '))
    lossmode = G[G.score == 0].term.value_counts(normalize=True).round(3).to_dict()

    B = U[U.blunder]
    mot = B.groupby('motif').agg(n=('loss','size'), avg_loss=('loss','mean'), opp_took=('realized','mean'))
    mot['per_game'] = mot.n/N; mot['winpct_lost_per_game'] = mot.n*mot.avg_loss/N
    after_opp = U[U.opp_prev_loss >= 30]
    won = G[G.wmax >= 90]
    fam = G.groupby(['color','fam']).agg(n=('score','size'), score=('score','mean'), over=('over','mean'), w20=('w20','mean'))
    fam['cost'] = fam.over*fam.n; fam = fam[fam.n >= a.min_n].sort_values('cost')
    st = pd.to_datetime(G.date + ' ' + G.time.fillna('00:00:00'), errors='coerce'); G = G.assign(st=st).sort_values('st')
    G['sess'] = (G.st.diff().dt.total_seconds()/60 > 45).cumsum(); G['k'] = G.groupby('sess').cumcount()+1
    G['prevloss'] = G.groupby('sess').score.shift(1) == 0
    clusters = rank_clusters(B, U, N, a.min_n)

    met = {
      'games': int(N), 'user_moves': int(len(U)), 'date_range': [G.date.min(), G.date.max()],
      'rating_last': G.groupby('tclass').user_elo.last().to_dict(),
      'blunders_per_game': round(len(B)/N, 2),
      'loss_modes': lossmode,
      'motifs': mot.sort_values('winpct_lost_per_game', ascending=False).round(3).reset_index().to_dict('records'),
      'opp_blunders_per_game': round(len(after_opp)/N, 2),
      'punish_rate': round(float((after_opp.loss < 10).mean()), 3),
      'blunder_back_rate': round(float((after_opp.loss >= 30).mean()), 3),
      'punish_best_is_capture': round(float(B[B.motif=='missed punish of opp blunder'].best_san.str.contains('x').mean()), 3),
      'hung_piece_types': B[B.motif.str.startswith('hung')].nx_captured.value_counts().to_dict(),
      'won_positions': {'games': int(len(won)), 'score': round(float(won.score.mean()), 3),
                        'points_lost': float((1-won.score).sum()), 'by_term': (1-won.score).groupby(won.term).sum().to_dict()},
      'timeout_losses_still_winning': int(((G.term=='timeout') & (G.score==0) & (G.wlast>=80)).sum()),
      'clock_at_move20_timeout_losses_vs_rest': [round(float(G[(G.term=='timeout')&(G.score==0)].c20.median()), 2),
                                                round(float(G[~((G.term=='timeout')&(G.score==0))].c20.median()), 2)],
      'stalemates_from_won': int(((G.term=='stalemate') & (G.wmax>=90)).sum()),
      'blunder_rate_by_phase': U.groupby('phase').blunder.mean().round(3).to_dict(),
      'blunder_rate_by_clock': U.groupby(pd.cut(U.clkfrac, [-.01,.1,.25,.5,1.01]).astype(str)).blunder.mean().round(3).to_dict(),
      'opening_families_worst': fam.head(8).round(3).reset_index().to_dict('records'),
      'opening_families_best': fam.tail(4).round(3).reset_index().to_dict('records'),
      'color_over_expected': G.groupby('color').over.mean().round(3).to_dict(),
      'tclass_over_expected': G.groupby('tclass').over.mean().round(3).to_dict(),
      'session_game_index_over': G.groupby(pd.cut(G.k, [0,1,3,6,10,999]).astype(str)).over.mean().round(3).to_dict(),
      'after_loss_in_session_over': G[G.k>1].groupby('prevloss').over.mean().round(3).to_dict(),
      'clusters': clusters,
    }
    with open(os.path.join(a.work, 'metrics.json'), 'w', encoding='utf-8') as f: json.dump(met, f, indent=1, default=str)

    X = U[U.motif.isin(DRILL_MOTIFS)].copy()
    X['game_url'] = X.gid.map(game_url)
    X['lichess_analysis'] = 'https://lichess.org/analysis/standard/' + X.fen.str.replace(' ', '_')
    X = X.sort_values('date', ascending=False)
    X[['date','tclass','motif','fullmove','phase','fen','san','best_san','loss','clkfrac','game_url','lichess_analysis']].rename(
        columns={'fullmove':'move_no','san':'played','best_san':'engine_best','loss':'win_pct_lost','clkfrac':'clock_frac_left'}
    ).round(2).to_csv(os.path.join(a.work, 'delta_positions.csv'), index=False, encoding='utf-8')

    CL = pd.DataFrame(clusters[:8])
    themes = ['- %s: %s' % (c['motif'], ', '.join(LICHESS_URL + t for t in LICHESS_THEMES.get(c['motif'], [])) or '-')
              for c in pd.DataFrame(clusters).drop_duplicates('motif').head(3).to_dict('records')] if clusters else []
    L = ['# Delta metrics - %s' % a.user, '', '%d games, %s to %s; %.2f blunders/game' % (N, *met['date_range'], met['blunders_per_game']), '',
         '## Blunder motifs (win% lost per game)', mot.sort_values('winpct_lost_per_game', ascending=False).round(2).to_markdown(), '',
         '## Opponent blunders: %.2f/game; punished %.0f%%; blunder-back %.0f%%' % (met['opp_blunders_per_game'], 100*met['punish_rate'], 100*met['blunder_back_rate']), '',
         '## Won positions (>=90%%): %d games, score %.2f, points lost %.1f' % (met['won_positions']['games'], met['won_positions']['score'], met['won_positions']['points_lost']),
         str(met['won_positions']['by_term']), '', 'Timeout losses still winning: %d; stalemates from won: %d' % (met['timeout_losses_still_winning'], met['stalemates_from_won']), '',
         '## Openings (worst by rating-adjusted cost)', fam.head(8).round(3).to_markdown(), '',
         '## Top clusters (motif x phase x clock; score = win% lost per game x trainability)',
         CL[['label','n','per_100','avg_loss','clock_lift','score']].to_markdown(index=False) if len(CL) else '(none with n >= %d)' % a.min_n, '',
         '## Lichess puzzle themes for the top motifs', *themes, '']
    with open(os.path.join(a.work, 'report.md'), 'w', encoding='utf-8') as f: f.write('\n'.join(L))
    print('\n'.join(L)); print('\nwrote metrics.json, report.md, delta_positions.csv in', a.work)

# ---------------------------------------------------------------- profile layer
DRILL_MOTIFS = ['missed punish of opp blunder','hung moved piece','hung other piece','missed free capture','missed mate','allowed mate <=3']
# Ease of fixing, per the rubric: a pre-move check (behavioral rule) > drilling one tactical motif > unlabeled.
TRAINABILITY = {'hung moved piece': 1.0, 'hung other piece': 1.0, 'allowed mate <=3': 1.0, 'allowed check tactic': 0.9,
                'missed punish of opp blunder': 0.9, 'missed free capture': 0.9, 'missed mate': 0.8, 'other': 0.4}
LICHESS_URL = 'https://lichess.org/training/'
LICHESS_THEMES = {'hung moved piece': ['hangingPiece'], 'hung other piece': ['hangingPiece', 'fork', 'pin'],
                  'missed punish of opp blunder': ['hangingPiece', 'advantage'], 'missed free capture': ['hangingPiece'],
                  'allowed mate <=3': ['defensiveMove', 'mateIn2'], 'missed mate': ['mateIn1', 'mateIn2', 'mateIn3'],
                  'allowed check tactic': ['fork', 'discoveredAttack']}
CLOCK_BANDS = [(-0.01, 0.10, 'under 10% clock'), (0.10, 0.25, '10-25% clock'), (0.25, 0.50, '25-50% clock'), (0.50, 9.0, 'over 50% clock')]

def clock_band(frac):
    if frac != frac or frac is None: return 'no clock'
    for lo, hi, name in CLOCK_BANDS:
        if lo < frac <= hi: return name
    return 'no clock'

def rank_clusters(B, U, N, min_n):
    if not len(B): return []
    """Blunders grouped by motif x phase x clock band. clock_lift = this motif's rate per move in this clock band
    vs its rate across the whole phase (>1 means time pressure concentrates it)."""
    B = B.assign(band=B.clkfrac.map(clock_band)); U = U.assign(band=U.clkfrac.map(clock_band))
    moves = U.groupby(['phase', 'band']).size(); phase_moves = U.groupby('phase').size()
    out = []
    for (mo, ph, bd), g in B.groupby(['motif', 'phase', 'band']):
        if len(g) < min_n: continue
        rate_here = len(g) / max(int(moves.get((ph, bd), 0)), 1)
        rate_phase = ((B.motif == mo) & (B.phase == ph)).sum() / max(int(phase_moves.get(ph, 0)), 1)
        lift = rate_here / rate_phase if rate_phase else float('nan')
        wl = len(g) * g.loss.mean() / N
        out.append(dict(label='%s, %s, %s' % (mo, ph, bd), motif=mo, phase=ph, clock=bd, n=int(len(g)),
                        per_100=round(100 * len(g) / N, 2), avg_loss=round(float(g.loss.mean()), 1),
                        clock_lift=round(float(lift), 2), trainability=TRAINABILITY.get(mo, 0.5),
                        score=round(wl * TRAINABILITY.get(mo, 0.5), 3)))
    return sorted(out, key=lambda c: -c['score'])

# ---------------------------------------------------------------- export (drills for other tools)
def cmd_export(a):
    import pandas as pd, chess, chess.pgn
    d = pd.read_csv(os.path.join(a.work, 'delta_positions.csv'))
    d = d.groupby('motif', group_keys=False).head(a.per_motif)
    out = os.path.join(a.work, 'drills.pgn'); n = 0
    with open(out, 'w', encoding='utf-8') as f:
        for r in d.itertuples():
            b = chess.Board(r.fen)
            try: sol = b.parse_san(r.engine_best)
            except ValueError: continue
            g = chess.pgn.Game(); g.setup(b)
            g.headers.update(Event='chessdelta: %s' % r.motif, Site=r.game_url, Date=str(r.date).replace('-', '.'),
                             White='?', Black='?', Result='*', Annotator='chessdelta')
            node = g.add_variation(sol); note = 'You played %s (-%s win%%). Theme: %s' % (
                r.played, r.win_pct_lost, ', '.join(LICHESS_THEMES.get(r.motif, [])) or 'none')
            if hasattr(node, 'comments'): node.comments = [note]   # python-chess >= 1.11
            else: node.comment = note
            print(g, file=f, end='\n\n'); n += 1
    print('wrote %d drills -> %s (import into a Lichess Study, En Croissant or Chesskit)' % (n, out))

# ---------------------------------------------------------------- loop (convergence criterion)
def compare(old, new, tol=0.15):
    """Verdict on whether the old top delta was corrected, per the loop's convergence criterion:
    the top cluster changes identity AND the old top's rate drops."""
    oc, nc = old.get('clusters') or [], new.get('clusters') or []
    om = {m['motif']: m['per_game'] for m in old['motifs']}; nm = {m['motif']: m['per_game'] for m in new['motifs']}
    motifs = {k: dict(old=om.get(k, 0.0), new=nm.get(k, 0.0), change=round(nm.get(k, 0.0) - om.get(k, 0.0), 3))
              for k in sorted(set(om) | set(nm))}
    res = dict(motifs=motifs, punish_rate=[old.get('punish_rate'), new.get('punish_rate')], verdict='no clusters')
    if not (oc and nc): return res
    top_old, top_new = oc[0], nc[0]
    old_now = next((c for c in nc if c['label'] == top_old['label']), None)
    dropped = old_now is None or old_now['per_100'] <= top_old['per_100'] * (1 - tol)
    changed = top_new['label'] != top_old['label']
    res.update(top_old=top_old['label'], top_new=top_new['label'],
               old_top_rate=[top_old['per_100'], old_now['per_100'] if old_now else 0.0],
               verdict='corrected' if changed and dropped else 're-described' if changed else
                       'improving' if dropped else 'not moving: split or re-rank this cluster')
    return res

def cmd_compare(a):
    with open(a.old, encoding='utf-8') as f: old = json.load(f)
    with open(a.new, encoding='utf-8') as f: new = json.load(f)
    r = compare(old, new); print(json.dumps(r, indent=1)); return r

def main(argv=None):
    p = argparse.ArgumentParser(prog='chessdelta'); s = p.add_subparsers(dest='cmd', required=True)
    s.add_parser('setup')
    q = s.add_parser('annotate'); q.add_argument('--pgn', required=True); q.add_argument('--user', required=True)
    q.add_argument('--work', default='work'); q.add_argument('--nodes', type=int, default=30000)
    q.add_argument('--since', default=''); q.add_argument('--limit', type=int, default=0); q.add_argument('--procs', type=int, default=0)
    r = s.add_parser('analyze'); r.add_argument('--user', required=True); r.add_argument('--work', default='work')
    r.add_argument('--classes', default='rapid,blitz'); r.add_argument('--min-n', dest='min_n', type=int, default=15)
    e = s.add_parser('export'); e.add_argument('--work', default='work'); e.add_argument('--per-motif', dest='per_motif', type=int, default=25)
    c = s.add_parser('compare'); c.add_argument('old'); c.add_argument('new')
    a = p.parse_args(argv)
    return {'setup': cmd_setup, 'annotate': cmd_annotate, 'analyze': cmd_analyze, 'export': cmd_export, 'compare': cmd_compare}[a.cmd](a)

if __name__ == '__main__':
    main()
