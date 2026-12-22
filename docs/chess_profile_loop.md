# Profile-Calibrated Chess Improvement Loop

## 1. Profile layer (replace the cookie-cutter diagnosis)

The research precedent already exists:
- **Behavioral stylometry** (McIlroy-Young et al., NeurIPS 2021) embeds a player from ~100 games into a vector that identifies them among thousands.
- **Personalized Maia** fine-tunes a human-move-prediction net on one player's games, so it predicts *your* move, not the best move.

**The delta set** = positions where P(your move) is high and the engine loss is large. Cluster them by motif, phase, clock state, and structure.

**Rank each cluster** by frequency × avg eval loss × clock-conditional rate ÷ estimated trainability.

The LLM layer then turns the vector and clusters into a readable, structured profile, such as "misses back-rank threats under 30s in opposite-side castling." It does not reinvent the embedding.

## 2. Tool calibration (exploit the profile, not the tool's defaults)

| Tool | Default use | Profile-calibrated use |
|---|---|---|
| Lichess puzzles | Rating-matched random | Filter to the theme tags that match the top cluster |
| OpeningTree | Browse win rates | Audit only the lines where the clusters originate |
| Personal Maia / Maia bot | Sparring | Replay your own delta positions against a clone of you |
| Chesskit / En Croissant | Review one game | Batch-extract the delta positions as a custom puzzle set |
| Aimchess | Generic plan | Treat its six axes as a sanity check on the clusters |

## 3. Feedback loop (the bidirectional part)

1. Games (chess.com API/PGN, with clocks) → Stockfish + Maia per-move table
2. Table → clusters → ranked deltas → LLM profile
3. Profile → tool configuration → training
4. New games → re-cluster; check whether the targeted cluster's frequency and loss dropped
5. If not, the cluster was mislabeled or untrainable; split or re-rank it

**Convergence criterion:** the top cluster changes identity, meaning the delta was corrected and not just re-described.
