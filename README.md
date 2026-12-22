# chessdelta

Finds the few mistakes that cost you the most games, using your own chess.com or Lichess games, and turns them into drills.

Stockfish says how good each position is and what the best move was. That alone gives you a blunder count. chessdelta answers a different question: *which of my habits, if fixed, would win me the most points, and how easily could I fix it?*

## What it adds on top of Stockfish

| Layer | What it does |
|---|---|
| Engine pass | Stockfish eval + best move for every position of every game (the only part Stockfish does). |
| Win-chance scale | Converts evals to win % (Lichess formula), so losing a pawn at +8 and at 0.0 are not counted the same. |
| Motif classifier | Tags each of your blunders: hung the piece just moved, hung another piece, missed the opponent's blunder, allowed mate in 3 or fewer, missed mate, missed a free capture, allowed a check tactic. |
| Game-level leaks | Points lost from winning positions, broken down by how the game ended (time, mate, resignation, stalemate); clock left at move 20 in timeout losses vs other games. |
| Opening cost | Score per opening family *minus the score your and your opponents' ratings predict*, so you see which openings actually cost points. |
| Clusters | Blunders grouped by motif x game phase x clock band, ranked by points lost x how easy the fix is. The clock lift column says whether time pressure causes the cluster. |
| Drills | Your own blunder positions as a PGN puzzle file (Lichess Study, En Croissant, Chesskit), plus links to the matching Lichess puzzle themes. |
| Loop | `compare` checks two runs and says whether your top weakness was actually fixed or just re-described. |
| Controls | Color, time control, games-into-session and after-a-loss effects, so noise isn't reported as a weakness. |

Not yet: separating habits from one-off slips with a human-move model (Maia). See `docs/chess_profile_loop.md`.

## Install

```
pip install .            # or: pip install chess pandas numpy tabulate, and run chessdelta.py directly
chessdelta setup         # downloads Stockfish 17.1 into ./vendor (or set STOCKFISH=/path/to/stockfish)
```

## Run

```
chessdelta annotate --pgn games.pgn --user YOUR_NAME   # about 3 s per game per core; resumable
chessdelta analyze  --user YOUR_NAME                   # -> work/metrics.json, report.md, delta_positions.csv
chessdelta export                                      # -> work/drills.pgn
chessdelta compare  old/metrics.json work/metrics.json # after 100-200 new games
```

**Getting your games:** chess.com archive download, or `https://api.chess.com/pub/player/NAME/games/archives` (append `/pgn` to each month's URL). Lichess: `https://lichess.org/api/games/user/NAME?clocks=true&opening=true`.

**Updating:** export again and rerun `annotate` with the same `--work` folder. Only new games are evaluated.

Daily (correspondence) games are skipped.

## Options

| Command | Flag | Default | Meaning |
|---|---|---|---|
| annotate | `--nodes` | 30000 | Engine nodes per position. 30k reliably catches tactical errors below about 1500 rating. |
| annotate | `--since` | — | Only games on or after this date (YYYY-MM-DD). |
| annotate | `--limit` / `--procs` | — / all cores | Cap games per run / worker processes. |
| analyze | `--classes` | rapid,blitz | Time classes included. |
| analyze | `--min-n` | 15 | Minimum games for an opening family, or blunders for a cluster, to be ranked. |
| export | `--per-motif` | 25 | Most recent positions per motif. |

## Outputs

- `moves.csv`: one row per ply, with evals from your side, clock, best move, and FEN.
- `metrics.json`: everything in the table above.
- `delta_positions.csv`: drill positions with game links and Lichess analysis links.
- `drills.pgn`: one puzzle per drill position; the solution is the engine move, the comment is what you played.

**Motif rules:** a move is a blunder when it loses at least 30 win-percentage points. Tags are checked in order: missed mate → allowed mate in 3 or fewer → missed punishment of an opponent blunder → hung the piece just moved / hung another piece → allowed a check tactic → missed a free capture → other.

## Use with Claude

`SKILL.md` is a Claude skill: it runs the tool and turns `metrics.json` into a short ranked report. `python tools/build_skill.py` writes the uploadable bundle to `dist/`.

## Tests

```
pip install .[test] && pytest
```

The end-to-end test needs Stockfish; the rest run without it.

## License

GPL-3.0-or-later (required by python-chess). Stockfish is downloaded at setup time, not bundled.
