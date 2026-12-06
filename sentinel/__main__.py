"""Command line: python -m sentinel [serve|run|store-pat]"""
from __future__ import annotations

import argparse
import getpass
import json

from .config import Settings
from .db import Database
from .orchestrator import Orchestrator


def main() -> None:
    p = argparse.ArgumentParser(prog="sentinel", description="QA Sentinel portal")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="start the web portal")
    s.add_argument("--port", type=int, default=5050)
    r = sub.add_parser("run", help="run the agents once (for Windows Task Scheduler)")
    r.add_argument("--agents", nargs="*", help="agent ids; default all")
    sub.add_parser("store-pat", help="save the ADO PAT in Windows Credential Manager")
    args = p.parse_args()

    if args.cmd == "store-pat":
        import keyring
        keyring.set_password("qa-sentinel", "ADO_PAT", getpass.getpass("ADO PAT (read scopes only): "))
        print("Stored in Windows Credential Manager (service 'qa-sentinel', name 'ADO_PAT').")
    elif args.cmd == "run":
        settings = Settings()
        out = Orchestrator(settings, Database(settings.db_path)).run(only=args.agents, trigger="scheduled")
        print(json.dumps(out, indent=2))
    else:
        from .web import create_app
        port = getattr(args, "port", 5050)
        print(f"QA Sentinel on http://127.0.0.1:{port}")
        create_app().run(host="127.0.0.1", port=port, debug=False)


if __name__ == "__main__":
    main()
