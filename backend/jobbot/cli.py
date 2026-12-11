"""Command-line interface. Run from the project folder:

  python -m jobbot check                 show config status and what is missing
  python -m jobbot parse-resumes         (re)build resumes/index.json
  python -m jobbot discover              search LinkedIn + score, no applying
  python -m jobbot report [N]            show the top N scored jobs
  python -m jobbot rescore               re-check waiting jobs after changing roles or filters
  python -m jobbot run                   the daily run: search and score (Easy Apply runs in the Chrome extension)
"""
import argparse

from jobbot import pipeline
from jobbot.core import config, db


def cmd_report(n: int):
    conn = db.connect()
    print(f"Status counts: {db.counts(conn)}\n")
    for r in db.top(conn, n):
        print(f"{r['score']:>3} {r['status']:11} {r['title'][:45]:45} @ {r['company'][:25]:25} "
              f"{r['resume'] or '':16} {r['url']}")
        print(f"      {r['reason'] or ''}")


def main():
    p = argparse.ArgumentParser(prog="python -m jobbot", description="Job application bot")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("parse-resumes")
    sub.add_parser("discover")
    sub.add_parser("rescore")
    r = sub.add_parser("report")
    r.add_argument("n", nargs="?", type=int, default=20)
    sub.add_parser("run")
    args = p.parse_args()

    if args.cmd == "check":
        config.print_report()
    elif args.cmd == "parse-resumes":
        from jobbot.ai import resume_parser
        resume_parser.print_index()
    elif args.cmd == "discover":
        pipeline.run(True, False, None)
    elif args.cmd == "rescore":
        print(pipeline.rescore(db.connect()))
    elif args.cmd == "report":
        cmd_report(args.n)
    elif args.cmd == "run":
        pipeline.run(True, True)


if __name__ == "__main__":
    main()
