<p align="center">
  <img src="assets/logo.png" alt="bracketproof logo" width="160">
</p>

<h1 align="center">bracketproof</h1>

<p align="center">
  <strong>Verifiably fair tournament brackets. Prove the draw was not rigged.</strong><br>
  The organizer commits to a secret seed before registration closes.<br>
  Afterwards, anyone can re-derive the bracket and check the commitment — <em>deterministically, without an LLM</em>.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-stdlib%20only-blue" alt="stdlib only">
  <img src="https://img.shields.io/badge/dependencies-0-brightgreen" alt="zero dependencies">
  <img src="https://img.shields.io/badge/LLM-not%20required-brightgreen" alt="no LLM">
  <img src="https://img.shields.io/badge/API%20key-none-brightgreen" alt="no API key">
  <img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="Apache-2.0">
  <img src="https://img.shields.io/badge/version-1.0.0-orange" alt="v1.0.0">
  <img src="https://img.shields.io/badge/selftest-21%2F21%20passing-brightgreen" alt="selftest">
</p>

---

## What is bracketproof?

Every tournament draw asks the players to trust one person: the
organizer, who decides who plays whom. A quiet organizer can hand a
favorite an easy path, keep two rivals apart until the final, or park
a threat in someone else's half — and nobody can tell afterwards,
because a shuffled list looks like a shuffled list.

bracketproof removes the trust with a commit-reveal protocol. The
organizer commits to a secret seed *before* the participant list is
final, by publishing its hash. The bracket is then a pure function of
the seed and the final player list, specified exactly below. When the
seed is revealed, anyone can re-derive the bracket and check that it
matches both the published bracket and the earlier commitment. A
rigged draw cannot satisfy both — so a FAIR verdict is a proof, not
an assurance.

## The protocol

**1. Commit.** Before registration closes, the organizer creates a
seed and publishes its commitment:

```bash
bracketproof commit
# seed:       9f2c…            (kept secret)
# commitment: 236c…            (published immediately)
```

**2. Draw.** After the player list is final, the organizer reveals
the seed and derives the bracket. If the published commitment is
passed with `--commitment`, the draw refuses to proceed when the
seed does not match it:

```bash
bracketproof draw --seed <seed> --players players.txt \
    --commitment <commitment> --out bracket.json
```

**3. Verify.** Anyone — a player, a spectator, a rival organizer —
re-derives the bracket from the revealed seed and the published
player list, and compares it with the published bracket file,
including its commitment and player-list hash:

```bash
bracketproof verify --seed <seed> --players players.txt \
    --bracket bracket.json
# verdict: FAIR        (exit 0)
# verdict: MISMATCH    (exit 1, first difference named)
```

## The derivation, exactly

So that an independent implementation reproduces the bracket byte
for byte:

- **Commitment** = `sha256(seed)` over the seed's UTF-8 bytes, hex.
- **Player-list hash** = `sha256` of the UTF-8 bytes of the canonical
  list: each name in file order followed by `\n`.
- **Byte stream**: block *i* = `sha256("<seed>:<i>")` for
  *i* = 0, 1, 2, …, concatenated in order.
- **draw(bound)**: read the next 8 stream bytes as an unsigned
  big-endian uint64 *v*. Let `limit = floor(2^64 / bound) * bound`.
  If `v >= limit`, discard it and read the next 8 bytes; otherwise
  return `v mod bound`. (Rejection sampling — no modulo bias.)
- **Shuffle**: Fisher–Yates over the player list in file order: for
  *i* from *n−1* down to 1, swap positions *i* and *draw(i+1)*.
- **Slots**: bracket size = the next power of two ≥ *n* (*n* ≥ 2).
  Byes = size − *n*. BYE slots are placed at positions
  `floor((2k+1) * size / (2 * byes))` for *k* = 0..byes−1; because
  byes < *n* ≤ size, consecutive BYE positions are always at least
  2 apart, so BYEs are never adjacent and a BYE-vs-BYE match is
  impossible. The remaining slots are filled left to right with the
  shuffled players.
- **Matches**: consecutive slots are paired (1v2, 3v4, …) as Round 1.
  Matches are numbered M1, M2, … round by round; later rounds pair
  `Winner of M…` placeholders up to the Final.

The player file holds one name per line; blank lines and lines
starting with `#` are ignored. Duplicate names and fewer than two
players are usage errors (exit 2). The file order of the names is
part of the record — it feeds both the shuffle and the hash.

## Quickstart

No installation, no dependencies — just Python 3.10+:

```bash
git clone https://github.com/jawaadalah/bracketproof
cd bracketproof
python3 bracketproof.py selftest        # 21/21 checks, runs in seconds
```

Or install the `bracketproof` command with pip:

```bash
pip install git+https://github.com/jawaadalah/bracketproof
bracketproof commit --seed my-tournament-secret
printf 'Alice\nBob\nCarol\nDave\nErin\nFrank\nGrace\nHeidi\n' > players.txt
bracketproof draw --seed my-tournament-secret --players players.txt --out bracket.json
bracketproof verify --seed my-tournament-secret --players players.txt --bracket bracket.json
```

Exit codes: `draw` 0 = bracket produced, 1 = commitment mismatch
(no bracket written), 2 = usage error; `verify` 0 = FAIR,
1 = MISMATCH, 2 = usage error.

The full selftest suite runs from a repo checkout — after cloning,
run `python3 selftest.py`.

## Demo (real output)

Committing to a seed before the draw (a fixed seed is used here so
the demo is reproducible; `commit` without `--seed` generates a
random one):

```text
$ python3 bracketproof.py commit --seed organizer-secret-42
bracketproof 1.0.0 - commit
  seed:       organizer-secret-42
              (keep the seed secret until the draw)
  commitment: 236cca4bfc0505029c93a108c4af29fc57cf7f772c86080979b96fbc1db4440e
Publish the commitment now, before the player list is final.
```

An 8-player draw, checked against the published commitment:

```text
$ python3 bracketproof.py draw --seed organizer-secret-42 --players players8.txt --commitment 236cca… --out bracket8.json
bracketproof 1.0.0 - draw
  commitment:   236cca4bfc0505029c93a108c4af29fc57cf7f772c86080979b96fbc1db4440e
  players:      8 (sha256 cd158cf24bdb...)
  bracket size: 8 (0 byes)

Round 1 - Quarterfinal
  M1  Bob vs Dave
  M2  Erin vs Frank
  M3  Grace vs Heidi
  M4  Alice vs Carol

Round 2 - Semifinal
  M5  Winner of M1 vs Winner of M2
  M6  Winner of M3 vs Winner of M4

Round 3 - Final
  M7  Winner of M5 vs Winner of M6
bracket written to bracket8.json
```

Anyone can verify it afterwards:

```text
$ python3 bracketproof.py verify --seed organizer-secret-42 --players players8.txt --bracket bracket8.json
bracketproof 1.0.0 - verify
  commitment:   236cca4bfc0505029c93a108c4af29fc57cf7f772c86080979b96fbc1db4440e
  players:      8 (sha256 cd158cf24bdb...)
  verdict: FAIR (bracket matches the seed and the player list exactly)
```

Five players means three byes, spread so that every bye match holds
exactly one real player and no two BYEs ever meet:

```text
$ python3 bracketproof.py draw --seed organizer-secret-42 --players players5.txt --out bracket5.json
bracketproof 1.0.0 - draw
  commitment:   236cca4bfc0505029c93a108c4af29fc57cf7f772c86080979b96fbc1db4440e
  players:      5 (sha256 696743317f5e...)
  bracket size: 8 (3 byes)

Round 1 - Quarterfinal
  M1  Bob vs BYE
  M2  Alice vs Dave
  M3  BYE vs Erin
  M4  BYE vs Carol
```

And a tamper attempt — two players swapped inside the published
bracket — is caught, with the first difference named:

```text
$ python3 bracketproof.py verify --seed organizer-secret-42 --players players8.txt --bracket tampered.json
bracketproof 1.0.0 - verify
  commitment:   236cca4bfc0505029c93a108c4af29fc57cf7f772c86080979b96fbc1db4440e
  players:      8 (sha256 cd158cf24bdb...)
  verdict: MISMATCH - first difference: $.rounds[0].matches[0].a: expected 'Bob', bracket has 'Erin'
(exit 1)
```

(Hashes and paths trimmed for display in the draw command line only;
every other value above is the real one from these runs.)

## Honest limits

- **Timing is process, not math.** The proof only bites if the
  commitment was genuinely published *before* the player list was
  final. An organizer who already knows the final list can grind
  seeds privately — try seeds until one yields a favorable bracket —
  and only then commit. bracketproof proves consistency of the
  triple (commitment, player list, bracket); it cannot prove *when*
  the commitment was made. Publish the commitment somewhere with a
  trustworthy timestamp (a public post, a signed message) before
  registration closes.
- **The player list order is part of the record.** The shuffle input
  and the hash both use file order, so reordering the same names
  produces a different bracket and fails verification against a
  bracket drawn from another order. Publish the exact player file
  alongside the bracket.
- **Names are compared exactly.** Duplicate detection is an exact,
  case-sensitive match after trimming whitespace; "alice" and
  "Alice" are two different players as far as v1 is concerned.
- **Single-elimination only in v1.** No double-elimination, Swiss,
  round-robin, or group stages, and no reseeding between rounds —
  later rounds are fixed `Winner of M…` projections.
- **The proof covers the draw, not the tournament.** It says nothing
  about whether matches were played fairly, refereed honestly, or
  reported truthfully — only that the matchups are the ones the
  committed seed produces for the published list.

## License

Apache-2.0 — see [LICENSE](LICENSE).
