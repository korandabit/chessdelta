---
name: chess-delta-profiler
description: Rank a chess player's most correctable weaknesses from their own chess.com or Lichess games, using a Stockfish pass over a PGN export. Use for "analyze my chess games", "what should I fix in my chess", or rerunning the delta loop on a new export.
---

# Chess Delta Profiler

Turns a PGN export into a ranked list of correctable deltas (recoverable score × ease of fixing), plus a set of the player's own positions to drill. The work is done by `chessdelta.py`, bundled next to this file.

## Inputs
- **PGN export (required).** chess.com: the archive download, or `https://api.chess.com/pub/player/NAME/games/archives` with `/pgn` appended to each month's URL. Lichess: `https://lichess.org/api/games/user/NAME?clocks=true&opening=true`. Cloud sandboxes usually cannot reach these sites, so ask the user to attach the export there.
- **Username (required).** It must match the White/Black headers.

## Procedure
1. Copy the bundled `chessdelta.py` into the working directory. If a work folder from an earlier run exists, reuse it.
2. Run `python chessdelta.py setup`. It uses an installed python-chess or vendors it from GitHub (in the Claude cloud sandbox pip does not serve `chess`, but GitHub downloads work), and downloads the Stockfish 17.1 release binary. Install pandas, numpy, and tabulate with pip if they are missing.
3. Run `python chessdelta.py annotate --pgn FILE --user NAME --work work`. It takes about 3 s per game per core at the default 30k nodes, so roughly 40 min for 1,600 games on 2 cores.
   - Run it in the background (nohup) and poll for the exact line `annotated ->`. The startup line also contains the word "annotated".
   - The run is resumable: a newer export only evaluates new games.
4. Run `python chessdelta.py analyze --user NAME --work work`. It writes `metrics.json`, `report.md`, and `delta_positions.csv`.
5. Run `python chessdelta.py export --work work` for `drills.pgn`.
6. Interpret the results with the rubric below and write the ranked report.

## Interpretation rubric
- **Rank** by (a) recoverable points per 100 games and (b) trainability. Trainability order: a behavioral rule (clock rule, pre-move check) > drilling one tactical motif > opening preparation > endgame or planning technique.
- **Recoverable points:**
  - Won-position leakage: `won_positions.by_term`.
  - Timeout losses while still winning.
  - Stalemates from won positions (0.5 points each).
  - Openings: |over| × n.
  - Motifs: win% lost per game ÷ 100 is an upper bound, because swings overlap.
- **Standard deltas to check:**
  1. Flagging in won positions: compare clock at move 20 between timeout losses and other games.
  2. Opponent-blunder blindness: punish rate, blunder-back rate, and the capture/check share of the missed punishments.
  3. Hung pieces: rate, how often the opponent took them, which pieces.
  4. Collapse after winning: mates allowed, resignations from ≥90% positions.
  5. Opening families: rating-adjusted (score minus Elo-expected score), plus win% after move 10. Rank a family only if n ≥ 15 and |over| ≥ 0.08.
  6. Stalemates from won positions: check the final FENs before claiming a pattern.
- **Controls (color, time class, session index, after-loss):** chess.com pairs players by rating, so these residuals are usually under ±0.03 and should be called noise. Do not list them as deltas unless they exceed about 0.05 with n ≥ 100.
- **Verify before reporting:** spot-check one position per motif against its FEN and engine-best move. The motif rules have known edge cases; for example, a hung queen can surface as a missed capture if the priority order is changed.

- **Clusters:** `clusters` in `metrics.json` splits each motif by game phase and clock band. Use the top cluster to make a fix concrete. Its `clock_lift` decides the kind of fix: well above 1 means time pressure, so a clock rule; around 1 means the error happens with time to spare, so a pre-move check.

## Output
- **Report:** at most 300 words, a table of delta | evidence | fix, ranked. End with a "not deltas" line for the controls.
- **Drill set:** `drills.pgn` (import into a Lichess Study, En Croissant or Chesskit) and `delta_positions.csv` (Lichess analysis links). Drill the top-ranked cluster first. The report's Lichess theme links give matching puzzles from other players' games.

## Loop
After 100–200 new games, have the user export again and rerun annotate + analyze into a new work folder seeded with a copy of the old one. Then run `python chessdelta.py compare OLD/metrics.json NEW/metrics.json`. Its verdict applies the convergence criterion: `corrected` (the top cluster changed and the old one's rate dropped), `re-described` (top changed but the old rate did not drop), `improving`, or `not moving`. If it is not moving, the fix was mislabeled or untrainable: split or re-rank the cluster.

## Not covered
Separating habits from slips with Maia (a human-move-prediction model). Generic Maia runs on a CPU through lc0; personalized Maia (fine-tuned on the user's games) needs a GPU. Neither is in the cloud sandbox.
