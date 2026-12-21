import argparse
import json
from . import run


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("campaign")
    parser.add_argument("--db", required=True)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    print(json.dumps(run(args.campaign, args.db, limit=args.limit), indent=2))


if __name__ == "__main__":
    main()
