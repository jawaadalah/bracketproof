#!/usr/bin/env python3
"""bracketproof - verifiably fair tournament brackets.

Tournament organizers can quietly rig who plays whom. bracketproof
makes the draw provably fair with a commit-reveal protocol:

  1. commit  - before the participant list is final, the organizer
               picks a secret seed and publishes its SHA-256 (the
               commitment).
  2. draw    - after registration closes, the organizer reveals the
               seed and derives the bracket deterministically from
               (seed, player list).
  3. verify  - anyone re-derives the bracket from the revealed seed
               and the published player list, and checks it matches
               the published bracket and the commitment exactly.

A rigged draw cannot match both the commitment and the bracket, so a
FAIR verdict proves the matchups are exactly the ones the committed
seed produces for that list - no trust in the organizer required.

The derivation is fully specified (see README) so an independent
implementation reproduces it byte for byte:

  byte stream  block_i = sha256("<seed>:<i>") for i = 0,1,2,...,
               concatenated in order
  draw(bound)  read 8 bytes as an unsigned big-endian uint64 v;
               reject v >= floor(2^64 / bound) * bound and read the
               next 8 bytes; otherwise return v mod bound
               (rejection sampling - no modulo bias)
  shuffle      Fisher-Yates over the player list in file order
  byes         bracket size = next power of two >= n; BYE slots are
               placed at floor((2k+1)*size / (2*byes)) for
               k = 0..byes-1, so BYEs are never adjacent and no
               BYE-vs-BYE match can occur

Exit codes: draw 0 = bracket produced, 1 = commitment mismatch,
2 = usage error; verify 0 = FAIR, 1 = MISMATCH, 2 = usage error.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys

VERSION = "1.0.0"
BYE = "BYE"


class UsageError(Exception):
    """A usage error (exit 2)."""


# ------------------------------------------------------------ derivation

def commitment_of(seed):
    """The commitment published before the draw: sha256 of the seed."""
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def players_hash(names):
    """sha256 over the canonical player list (file order, LF endings)."""
    blob = "".join(name + "\n" for name in names)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class ByteStream:
    """Deterministic byte stream: sha256("<seed>:<i>") blocks."""

    def __init__(self, seed):
        self._seed = seed
        self._block = 0
        self._buf = b""
        self._pos = 0

    def _fill(self):
        block = hashlib.sha256(
            ("%s:%d" % (self._seed, self._block)).encode("utf-8")).digest()
        self._block += 1
        self._buf += block

    def read(self, count):
        while len(self._buf) - self._pos < count:
            self._fill()
        chunk = self._buf[self._pos:self._pos + count]
        self._pos += count
        if self._pos > 4096:  # keep the buffer small
            self._buf = self._buf[self._pos:]
            self._pos = 0
        return chunk

    def draw(self, bound):
        """Uniform integer in [0, bound) via rejection sampling."""
        limit = (1 << 64) // bound * bound
        while True:
            value = int.from_bytes(self.read(8), "big")
            if value < limit:
                return value % bound


def shuffled(names, seed):
    """Fisher-Yates over the list in file order, driven by the stream."""
    order = list(names)
    stream = ByteStream(seed)
    for i in range(len(order) - 1, 0, -1):
        j = stream.draw(i + 1)
        order[i], order[j] = order[j], order[i]
    return order


def next_pow2(n):
    size = 1
    while size < n:
        size *= 2
    return size


def bye_positions(size, byes):
    """Evenly spread BYE slot indices; spacing >= 2, never adjacent."""
    if byes == 0:
        return set()
    return set((2 * k + 1) * size // (2 * byes) for k in range(byes))


def build_slots(names, seed):
    """Shuffled players with BYEs inserted at the spread positions."""
    size = next_pow2(len(names))
    byes = size - len(names)
    positions = bye_positions(size, byes)
    players = iter(shuffled(names, seed))
    return [BYE if i in positions else next(players) for i in range(size)]


def round_name(matches):
    if matches == 1:
        return "Final"
    if matches == 2:
        return "Semifinal"
    if matches == 4:
        return "Quarterfinal"
    return "Round of %d" % (matches * 2)


def build_bracket(names, seed):
    """The full bracket record for (seed, player list)."""
    slots = build_slots(names, seed)
    size = len(slots)
    rounds = []
    match_no = 0
    current = slots
    round_no = 1
    while len(current) >= 2:
        matches = []
        winners = []
        for k in range(0, len(current), 2):
            match_no += 1
            matches.append({"id": "M%d" % match_no,
                            "a": current[k], "b": current[k + 1]})
            winners.append("Winner of M%d" % match_no)
        rounds.append({"round": round_no,
                       "name": round_name(len(matches)),
                       "matches": matches})
        current = winners
        round_no += 1
    return {
        "tool": "bracketproof",
        "version": VERSION,
        "commitment": commitment_of(seed),
        "players_sha256": players_hash(names),
        "player_count": len(names),
        "bracket_size": size,
        "byes": size - len(names),
        "players": list(names),
        "slots": slots,
        "rounds": rounds,
    }


def bracket_json(bracket):
    """Canonical bracket JSON bytes (stable key order, LF ending)."""
    return json.dumps(bracket, indent=2, ensure_ascii=False) + "\n"


# ------------------------------------------------------------ players file

def read_players(path):
    """One name per line; blank lines and # comments are ignored."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError as exc:
        raise UsageError("cannot read players file %s: %s" % (path, exc))
    names = []
    for line in lines:
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        names.append(name)
    if len(names) < 2:
        raise UsageError(
            "need at least 2 players, found %d in %s" % (len(names), path))
    seen = set()
    for name in names:
        if name in seen:
            raise UsageError("duplicate player name: %r" % name)
        seen.add(name)
    return names


# ------------------------------------------------------------ subcommands

def cmd_commit(args):
    seed = args.seed
    if seed is None:
        seed = os.urandom(16).hex()
    print("bracketproof %s - commit" % VERSION)
    print("  seed:       %s" % seed)
    print("              (keep the seed secret until the draw)")
    print("  commitment: %s" % commitment_of(seed))
    print("Publish the commitment now, before the player list is final.")
    return 0


def format_bracket(bracket):
    lines = ["bracketproof %s - draw" % VERSION,
             "  commitment:   %s" % bracket["commitment"],
             "  players:      %d (sha256 %s...)"
             % (bracket["player_count"], bracket["players_sha256"][:12]),
             "  bracket size: %d (%d bye%s)"
             % (bracket["bracket_size"], bracket["byes"],
                "" if bracket["byes"] == 1 else "s"),
             ""]
    for rnd in bracket["rounds"]:
        lines.append("Round %d - %s" % (rnd["round"], rnd["name"]))
        for match in rnd["matches"]:
            lines.append("  %s  %s vs %s"
                         % (match["id"], match["a"], match["b"]))
        lines.append("")
    return "\n".join(lines).rstrip("\n")


def cmd_draw(args):
    names = read_players(args.players)
    if args.commitment is not None:
        if commitment_of(args.seed) != args.commitment.lower():
            print("bracketproof %s - draw" % VERSION)
            print("  ERROR: seed does not match the published commitment")
            print("  commitment given: %s" % args.commitment.lower())
            print("  sha256(seed):     %s" % commitment_of(args.seed))
            print("  verdict: COMMITMENT MISMATCH - no bracket produced")
            return 1
    bracket = build_bracket(names, args.seed)
    if args.out:
        try:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(bracket_json(bracket))
        except OSError as exc:
            raise UsageError("cannot write %s: %s" % (args.out, exc))
    if args.json:
        sys.stdout.write(bracket_json(bracket))
    else:
        print(format_bracket(bracket))
        if args.out:
            print("bracket written to %s" % args.out)
    return 0


def first_difference(expected, actual, path="$"):
    """Path of the first difference between two JSON values, or None."""
    if type(expected) is not type(actual):
        return "%s: expected %r, bracket has %r" % (path, expected, actual)
    if isinstance(expected, dict):
        for key in expected:
            if key not in actual:
                return "%s.%s: missing from bracket" % (path, key)
            diff = first_difference(expected[key], actual[key],
                                    "%s.%s" % (path, key))
            if diff:
                return diff
        for key in actual:
            if key not in expected:
                return "%s.%s: unexpected in bracket" % (path, key)
        return None
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return "%s: expected %d entries, bracket has %d" % (
                path, len(expected), len(actual))
        for i, (exp, act) in enumerate(zip(expected, actual)):
            diff = first_difference(exp, act, "%s[%d]" % (path, i))
            if diff:
                return diff
        return None
    if expected != actual:
        return "%s: expected %r, bracket has %r" % (path, expected, actual)
    return None


def cmd_verify(args):
    names = read_players(args.players)
    try:
        with open(args.bracket, encoding="utf-8") as fh:
            actual = json.load(fh)
    except OSError as exc:
        raise UsageError("cannot read bracket file %s: %s"
                         % (args.bracket, exc))
    except ValueError as exc:
        raise UsageError("bracket file %s is not valid JSON: %s"
                         % (args.bracket, exc))
    expected = build_bracket(names, args.seed)
    print("bracketproof %s - verify" % VERSION)
    print("  commitment:   %s" % expected["commitment"])
    print("  players:      %d (sha256 %s...)"
          % (expected["player_count"], expected["players_sha256"][:12]))
    diff = first_difference(expected, actual)
    if diff is None:
        print("  verdict: FAIR (bracket matches the seed and the "
              "player list exactly)")
        return 0
    print("  verdict: MISMATCH - first difference: %s" % diff)
    return 1


# ------------------------------------------------------------ entry point

def build_parser():
    parser = argparse.ArgumentParser(
        prog="bracketproof",
        description="Verifiably fair tournament brackets - commit-reveal "
                    "seeding so anyone can re-derive the draw and prove "
                    "the matchups were not rigged.")
    sub = parser.add_subparsers(dest="command", required=True)

    cm = sub.add_parser("commit", help="create a seed and print its "
                                       "commitment to publish")
    cm.add_argument("--seed", default=None,
                    help="use this seed instead of generating one")
    cm.set_defaults(func=cmd_commit)

    dr = sub.add_parser("draw", help="derive the bracket from the "
                                     "revealed seed and the player list")
    dr.add_argument("--seed", required=True, help="the revealed seed")
    dr.add_argument("--players", required=True,
                    help="players file (one name per line)")
    dr.add_argument("--commitment", default=None,
                    help="check the seed against this published "
                         "commitment before drawing")
    dr.add_argument("--out", default=None,
                    help="also write the bracket JSON to this file")
    dr.add_argument("--json", action="store_true",
                    help="print the bracket as JSON instead of text")
    dr.set_defaults(func=cmd_draw)

    vf = sub.add_parser("verify", help="re-derive the bracket and "
                                       "compare it with a published one")
    vf.add_argument("--seed", required=True, help="the revealed seed")
    vf.add_argument("--players", required=True,
                    help="players file (one name per line)")
    vf.add_argument("--bracket", required=True,
                    help="bracket JSON file produced by draw --out")
    vf.set_defaults(func=cmd_verify)

    sub.add_parser("selftest", help="run the built-in test suite")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "selftest":
        here = os.path.dirname(os.path.abspath(__file__))
        return subprocess.run(
            [sys.executable, os.path.join(here, "selftest.py")]).returncode
    try:
        return args.func(args)
    except UsageError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
