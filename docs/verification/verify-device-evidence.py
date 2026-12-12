"""Match published Git objects to the offline test records in this checkout."""
import argparse
import json
from pathlib import Path
import subprocess


HERE = Path(__file__).resolve().parent


def git(*args):
    return subprocess.check_output(["git", *args], cwd=HERE.parents[1], text=True).strip()


def verify(ref, expected):
    tree = git("rev-parse", "--verify", "--end-of-options", ref + "^{tree}")
    listing = git("ls-tree", "-r", tree, "--", *sorted(expected))
    actual = {}
    for line in listing.splitlines():
        attrs, name = line.split("\t", 1)
        mode, kind, oid = attrs.split()
        if kind == "blob" and mode in {"100644", "100755"}:
            actual[name] = oid
    mismatch = [p for p, oid in expected.items() if actual.get(p) != oid]
    if mismatch:
        raise SystemExit(f"{ref} differs from tested inputs at " + ", ".join(sorted(mismatch)))
    print(ref, tree, len(expected), "matching source blobs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", default="HEAD", help="Published commit or staged tree")
    args = parser.parse_args()
    record = json.loads((HERE / "device-postgres-evidence.json").read_text(encoding="utf-8"))
    sources = record["combined_sources"]
    linux = sources["linux"]["source_blobs"]
    candidate = {name: linux[name] for name in sources["candidate_paths"]}
    primary = {name: oid for name, oid in linux.items() if name not in candidate}
    for name, oid in sources["windows"]["source_blobs"].items():
        if primary.setdefault(name, oid) != oid:
            raise SystemExit("Windows and Linux inputs disagree at " + name)
    verify(sources["main_commit"], primary)
    verify(sources["candidate_input_commit"], candidate)
    # Also verify the two original candidate dependencies that main replaces.
    log = (HERE / "device-queue-tests.txt").read_text(encoding="utf-8").splitlines()
    original = json.loads(next(l.removeprefix("Source blobs ") for l in log if l.startswith("Source blobs ")))
    if any(original.get(p) != oid for p, oid in candidate.items()):
        raise SystemExit("Candidate and overlay test inputs disagree")
    display = json.loads((HERE / "tfx1-display-evidence.json").read_text(encoding="utf-8"))
    main = display["main_commit"]
    if (main != sources["main_commit"] or git("rev-parse", main + ":backend") != display["backend_tree"]
            or primary["tools/test_accounts.py"] != display["account_tests_blob"]):
        raise SystemExit("TF-X1 backend or account tests differ from the tested checkout")
    web = json.loads((HERE / "tfx1-web-evidence.json").read_text(encoding="utf-8"))
    if web["main_commit"] != main or web["backend_tree"] != display["backend_tree"]:
        raise SystemExit("TF-X1 web and backend inputs disagree")
    # The new runner shares setup with the browser tests. Keep the original
    # 31-test record checkable against its own commit as well.
    verify(web["previous_display_commit"], display["candidate_blobs"])
    verify(args.candidate, original | record["native_postgresql"]["source_blobs"]
           | display["candidate_blobs"] | web["candidate_blobs"])


if __name__ == "__main__":
    main()
