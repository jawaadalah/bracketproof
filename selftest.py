#!/usr/bin/env python3
"""selftest - built-in test suite for bracketproof.

Runs bracketproof.py as a subprocess against temporary player files
and bracket files, and checks the commit-draw-verify roundtrip,
commitment mismatch refusal, tamper detection (bracket, player list,
seed, commitment field), bye placement for n=5, bracket shapes for
n=2/8/16, byte-level determinism, seed sensitivity, input validation,
and an independent reimplementation of the published derivation spec.
Pure standard library. Exits non-zero on any failure.
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "bracketproof.py")

RESULTS = []

PLAYERS8 = ["Alice", "Bob", "Carol", "Dave", "Erin", "Frank", "Grace", "Heidi"]
PLAYERS5 = ["Alice", "Bob", "Carol", "Dave", "Erin"]
SEED = "organizer-secret-42"


def check(name, condition, extra=""):
    RESULTS.append((name, bool(condition)))
    print("%s %s %s" % ("ok  " if condition else "FAIL", name, extra))


def run(*argv):
    return subprocess.run([sys.executable, TOOL, *argv],
                          capture_output=True, text=True)


def write_players(directory, names, filename="players.txt"):
    path = os.path.join(directory, filename)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(names) + "\n")
    return path


def draw(directory, seed, players_path, *extra):
    out = os.path.join(directory, "bracket.json")
    proc = run("draw", "--seed", seed, "--players", players_path,
               "--out", out, *extra)
    return proc, out


def load_bracket(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main():
    commitment = hashlib.sha256(SEED.encode("utf-8")).hexdigest()

    # 1. commit with a fixed seed prints sha256(seed) as the commitment.
    proc = run("commit", "--seed", SEED)
    check("commit --seed prints the sha256 commitment",
          proc.returncode == 0 and commitment in proc.stdout)

    # 2. commit without a seed generates one whose commitment matches.
    proc = run("commit")
    seed_line = [ln for ln in proc.stdout.splitlines()
                 if ln.strip().startswith("seed:")]
    gen_seed = seed_line[0].split("seed:", 1)[1].strip() if seed_line else ""
    gen_commit = hashlib.sha256(gen_seed.encode("utf-8")).hexdigest()
    check("commit generates a seed and a matching commitment",
          proc.returncode == 0 and bool(gen_seed)
          and gen_commit in proc.stdout)

    with tempfile.TemporaryDirectory() as tmp:
        players = write_players(tmp, PLAYERS8)

        # 3. commit -> draw -> verify roundtrip is FAIR.
        proc, out = draw(tmp, SEED, players)
        ver = run("verify", "--seed", SEED, "--players", players,
                  "--bracket", out)
        check("draw then verify roundtrip is FAIR",
              proc.returncode == 0 and ver.returncode == 0
              and "FAIR" in ver.stdout)

        # 4. draw with the correct --commitment succeeds.
        proc, _ = draw(tmp, SEED, players, "--commitment", commitment)
        check("draw with correct --commitment succeeds",
              proc.returncode == 0)

        # 5. draw with a wrong commitment refuses and writes nothing.
        wrong_out = os.path.join(tmp, "wrong.json")
        proc = run("draw", "--seed", SEED, "--players", players,
                   "--commitment", "0" * 64, "--out", wrong_out)
        check("draw with wrong commitment exits 1, no bracket written",
              proc.returncode == 1 and not os.path.exists(wrong_out)
              and "COMMITMENT MISMATCH" in proc.stdout)

        # 6. A tampered bracket (two players swapped between matches)
        #    fails verification.
        bracket = load_bracket(out)
        m = bracket["rounds"][0]["matches"]
        m[0]["a"], m[1]["a"] = m[1]["a"], m[0]["a"]
        tampered = os.path.join(tmp, "tampered.json")
        with open(tampered, "w", encoding="utf-8") as fh:
            json.dump(bracket, fh)
        ver = run("verify", "--seed", SEED, "--players", players,
                  "--bracket", tampered)
        check("tampered bracket (swapped players) -> MISMATCH",
              ver.returncode == 1 and "MISMATCH" in ver.stdout)

        # 7. Editing the player list after the draw fails verification
        #    via the players hash.
        edited = write_players(tmp, PLAYERS8[:-1] + ["Mallory"],
                               "players-edited.txt")
        ver = run("verify", "--seed", SEED, "--players", edited,
                  "--bracket", out)
        check("edited player list -> MISMATCH (players hash)",
              ver.returncode == 1 and "players_sha256" in ver.stdout)

        # 8. Verifying with a different seed fails.
        ver = run("verify", "--seed", "some-other-seed",
                  "--players", players, "--bracket", out)
        check("different seed -> MISMATCH",
              ver.returncode == 1 and "MISMATCH" in ver.stdout)

        # 13. Determinism: same seed + players -> byte-identical JSON.
        out2 = os.path.join(tmp, "bracket2.json")
        run("draw", "--seed", SEED, "--players", players, "--out", out2)
        with open(out, "rb") as fh:
            first = fh.read()
        with open(out2, "rb") as fh:
            second = fh.read()
        check("same seed + players -> byte-identical bracket JSON",
              first == second)

        # 14. A different seed gives different Round 1 pairings.
        out3 = os.path.join(tmp, "bracket3.json")
        run("draw", "--seed", "another-seed-7", "--players", players,
            "--out", out3)
        pairs_a = [(x["a"], x["b"])
                   for x in load_bracket(out)["rounds"][0]["matches"]]
        pairs_b = [(x["a"], x["b"])
                   for x in load_bracket(out3)["rounds"][0]["matches"]]
        check("different seed -> different Round 1 pairings",
              pairs_a != pairs_b)

        # 18. A tampered commitment field inside the bracket fails.
        bracket = load_bracket(out)
        bracket["commitment"] = "f" * 64
        bad = os.path.join(tmp, "badcommit.json")
        with open(bad, "w", encoding="utf-8") as fh:
            json.dump(bracket, fh)
        ver = run("verify", "--seed", SEED, "--players", players,
                  "--bracket", bad)
        check("tampered commitment field -> MISMATCH",
              ver.returncode == 1 and "commitment" in ver.stdout)

        # 19. Projected rounds end at a Final fed by the semifinals.
        bracket = load_bracket(out)
        final = bracket["rounds"][-1]["matches"][0]
        check("size 8 projects to a Final of Winner of M5 vs Winner of M6",
              len(bracket["rounds"]) == 3
              and bracket["rounds"][-1]["name"] == "Final"
              and final["a"] == "Winner of M5"
              and final["b"] == "Winner of M6")

        # 20. draw --json stdout equals the --out file content.
        proc = run("draw", "--seed", SEED, "--players", players, "--json")
        check("draw --json stdout matches the --out bracket",
              proc.returncode == 0
              and json.loads(proc.stdout) == load_bracket(out))

    # 9. n=5: 8 slots, 3 byes, one real player in each bye match,
    #    and no BYE-vs-BYE match.
    with tempfile.TemporaryDirectory() as tmp:
        players = write_players(tmp, PLAYERS5)
        _, out = draw(tmp, SEED, players)
        bracket = load_bracket(out)
        r1 = bracket["rounds"][0]["matches"]
        bye_matches = [x for x in r1 if "BYE" in (x["a"], x["b"])]
        check("n=5 -> 8 slots, 3 byes, 3 bye matches, no BYE-vs-BYE",
              bracket["bracket_size"] == 8 and bracket["byes"] == 3
              and len(bye_matches) == 3
              and all((x["a"] == "BYE") != (x["b"] == "BYE")
                      for x in bye_matches))

    # 10. n=8: no byes, 4 Round 1 matches.
    with tempfile.TemporaryDirectory() as tmp:
        players = write_players(tmp, PLAYERS8)
        _, out = draw(tmp, SEED, players)
        bracket = load_bracket(out)
        check("n=8 -> 0 byes, 4 Round 1 matches",
              bracket["byes"] == 0
              and len(bracket["rounds"][0]["matches"]) == 4)

    # 11. n=2: a single Final, no byes.
    with tempfile.TemporaryDirectory() as tmp:
        players = write_players(tmp, ["Alice", "Bob"])
        _, out = draw(tmp, SEED, players)
        bracket = load_bracket(out)
        check("n=2 -> 1 match (the Final), 0 byes",
              bracket["byes"] == 0 and len(bracket["rounds"]) == 1
              and len(bracket["rounds"][0]["matches"]) == 1
              and bracket["rounds"][0]["name"] == "Final")

    # 12. n=16: 8 Round 1 matches, 4 rounds, final is M15.
    with tempfile.TemporaryDirectory() as tmp:
        players = write_players(tmp, ["P%02d" % i for i in range(1, 17)])
        _, out = draw(tmp, SEED, players)
        bracket = load_bracket(out)
        check("n=16 -> 8 Round 1 matches, final is M15",
              len(bracket["rounds"][0]["matches"]) == 8
              and len(bracket["rounds"]) == 4
              and bracket["rounds"][-1]["matches"][0]["id"] == "M15")

    # 15. Duplicate player names are a usage error.
    with tempfile.TemporaryDirectory() as tmp:
        players = write_players(tmp, ["Alice", "Bob", "Alice"])
        proc = run("draw", "--seed", SEED, "--players", players)
        check("duplicate player name -> exit 2", proc.returncode == 2)

    # 16. A single player is a usage error.
    with tempfile.TemporaryDirectory() as tmp:
        players = write_players(tmp, ["Alice"])
        proc = run("draw", "--seed", SEED, "--players", players)
        check("1 player -> exit 2", proc.returncode == 2)

    # 17. Blank lines and # comments in the players file are ignored.
    with tempfile.TemporaryDirectory() as tmp:
        messy = os.path.join(tmp, "messy.txt")
        with open(messy, "w", encoding="utf-8") as fh:
            fh.write("# registered players\n\nAlice\nBob\n  \n"
                     "# late entry\nCarol\nDave\n")
        clean = write_players(tmp, ["Alice", "Bob", "Carol", "Dave"],
                              "clean.txt")
        _, out_messy = draw(tmp, SEED, messy)
        out_clean = os.path.join(tmp, "clean.json")
        run("draw", "--seed", SEED, "--players", clean, "--out", out_clean)
        check("comments and blank lines are ignored",
              load_bracket(out_messy) == load_bracket(out_clean))

    # 21. An independent reimplementation of the published spec
    #     reproduces the slots for the n=5 fixture exactly.
    def spec_slots(names, seed):
        blocks = []
        pos = [0]

        def read(count):
            while pos[0] + count > sum(len(b) for b in blocks):
                i = len(blocks)
                blocks.append(hashlib.sha256(
                    ("%s:%d" % (seed, i)).encode("utf-8")).digest())
            blob = b"".join(blocks)
            chunk = blob[pos[0]:pos[0] + count]
            pos[0] += count
            return chunk

        def draw(bound):
            limit = (1 << 64) // bound * bound
            while True:
                v = int.from_bytes(read(8), "big")
                if v < limit:
                    return v % bound

        order = list(names)
        for i in range(len(order) - 1, 0, -1):
            j = draw(i + 1)
            order[i], order[j] = order[j], order[i]
        size = 1
        while size < len(names):
            size *= 2
        byes = size - len(names)
        bye_at = set((2 * k + 1) * size // (2 * byes)
                     for k in range(byes)) if byes else set()
        it = iter(order)
        return ["BYE" if i in bye_at else next(it) for i in range(size)]

    with tempfile.TemporaryDirectory() as tmp:
        players = write_players(tmp, PLAYERS5)
        _, out = draw(tmp, SEED, players)
        bracket = load_bracket(out)
        check("independent spec reimplementation reproduces the slots",
              bracket["slots"] == spec_slots(PLAYERS5, SEED))

    passed = sum(1 for _, ok in RESULTS if ok)
    print("selftest: %d/%d passed" % (passed, len(RESULTS)))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
