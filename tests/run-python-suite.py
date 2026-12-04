"""Run the application suite or a complete partition of motion geometry tests."""

import argparse
from pathlib import Path
import sys
import unittest


TESTS = Path(__file__).resolve().parent
MOTION_FILE = "test_detailed_motion.py"


def cases(suite):
    for member in suite:
        if isinstance(member, unittest.TestSuite):
            yield from cases(member)
        else:
            yield member


def select_tests(suite, shard, shards):
    loader = unittest.TestLoader()
    if suite == "motion":
        discovered = loader.discover(str(TESTS), pattern=MOTION_FILE)
        motion_cases = sorted(cases(discovered), key=lambda test: test.id())
        return motion_cases[shard::shards]
    discovered = loader.discover(str(TESTS), pattern="test_*.py")
    motion_prefix = f"{Path(MOTION_FILE).stem}."
    return [test for test in cases(discovered) if not test.id().startswith(motion_prefix)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("application", "motion"))
    parser.add_argument("--shard", type=int, default=0, help="Zero-based motion shard number")
    parser.add_argument("--shards", type=int, default=1, help="Total number of motion shards")
    args = parser.parse_args()
    if not 0 <= args.shard < args.shards:
        parser.error("--shard must be between zero and --shards minus one")
    if args.suite == "application" and args.shards != 1:
        parser.error("Sharding is only supported for the motion suite")

    sys.path.insert(0, str(TESTS.parent))
    selected = select_tests(args.suite, args.shard, args.shards)
    if not selected:
        parser.error("The suite or shard has no tests")
    if args.shards > 1:
        print(f"Motion geometry shard {args.shard + 1}/{args.shards}", flush=True)
    result = unittest.TextTestRunner().run(unittest.TestSuite(selected))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
