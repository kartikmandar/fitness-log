"""Issue, list and revoke Fitness Log API credentials from the server console."""

import argparse
from contextlib import closing
from datetime import UTC, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time
import uuid

from shared_server import LogStore


WORKOUT_TIMER_SCOPE = "workout-timer:write"
SCOPES = ("catalog:read", "equipment:read", "routines:read", "routines:draft", "workouts:read", "workouts:write",
          "workouts:delete", WORKOUT_TIMER_SCOPE,
          "food:read", "food:write", "supplemental:read", "supplemental:write",
          "measurements:read", "measurements:write", "targets:read")
TOKEN_PATTERN = re.compile(r"fl_[A-Za-z0-9_-]{43}")
TOKEN_ID_PATTERN = re.compile(r"[a-f0-9]{32}")


def _digest(token):
    return hashlib.sha256(token.encode("ascii")).digest()


def _timestamp(seconds):
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="seconds")

def _details(row):
    token_id, label, scopes, issued, expires, revoked = row
    return {"id": token_id, "label": label, "scopes": scopes.split(),
            "issuedAt": _timestamp(issued), "expiresAt": _timestamp(expires),
            "revokedAt": _timestamp(revoked) if revoked is not None else None}


class AgentTokenStore:
    def __init__(self, store):
        self.store = store
        with closing(self.store.connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS agent_tokens (
                    id TEXT PRIMARY KEY NOT NULL,
                    digest BLOB UNIQUE NOT NULL,
                    label TEXT NOT NULL,
                    scopes TEXT NOT NULL,
                    issued_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    revoked_at INTEGER
                )
            """)

    @staticmethod
    def new_credential(label, scopes, days, token_id):
        if not isinstance(label, str):
            raise ValueError("Token labels must contain 1–80 printable characters.")
        label = label.strip()
        if not label or len(label) > 80 or not label.isprintable():
            raise ValueError("Token labels must contain 1–80 printable characters.")
        if not isinstance(scopes, (tuple, list)) or not scopes or any(scope not in SCOPES for scope in scopes):
            raise ValueError("At least one known scope is required.")
        if type(days) is not int or not 1 <= days <= 365:
            raise ValueError("Token lifetime must be 1–365 days.")
        if not isinstance(token_id, str) or not TOKEN_ID_PATTERN.fullmatch(token_id):
            raise ValueError("Use a new UUID for this credential request.")
        ordered_scopes = " ".join(scope for scope in SCOPES if scope in scopes)
        token = f"fl_{secrets.token_urlsafe(32)}"
        issued = datetime.now(UTC)
        expires = issued + timedelta(days=days)
        return token, (token_id, label, ordered_scopes, int(issued.timestamp()), int(expires.timestamp()), None)

    @staticmethod
    def insert_credential(connection, token, row):
        token_id, label, scopes, issued, expires, _ = row
        cursor = connection.execute("""
            INSERT INTO agent_tokens
                (id, digest, label, scopes, issued_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
        """, (token_id, _digest(token), label, scopes, issued, expires))
        return _details(row) if cursor.rowcount == 1 else None

    def issue(self, label, scopes, days, destination):
        token, row = self.new_credential(label, scopes, days, uuid.uuid4().hex)
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        details = None
        try:
            with os.fdopen(descriptor, "w", encoding="ascii") as output:
                details = os.fstat(output.fileno())
                if not stat.S_ISREG(details.st_mode) or stat.S_IMODE(details.st_mode) != 0o600:
                    raise OSError("Credential file must be a regular file with mode 0600.")
                # The caller receives the credential only in this private file.
                output.write(token + "\n")
                output.flush()
                os.fsync(output.fileno())
                with closing(self.store.connect()) as connection, connection:
                    if self.insert_credential(connection, token, row) is None:
                        raise sqlite3.IntegrityError("Agent credential ID already exists.")
        except (OSError, sqlite3.Error):
            # Only remove the file this command exclusively created.
            try:
                current = destination.lstat()
                if details and (current.st_dev, current.st_ino) == (details.st_dev, details.st_ino):
                    destination.unlink()
            except FileNotFoundError:
                pass
            raise
        token_id, label, scopes, _, expires, _ = row
        return {"id": token_id, "label": label, "scopes": tuple(scopes.split()), "expiresAt": _timestamp(expires)}

    def authenticate(self, authorization):
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not TOKEN_PATTERN.fullmatch(token):
            return None
        with closing(self.store.connect()) as connection:
            row = connection.execute("""
                SELECT id, scopes FROM agent_tokens
                WHERE digest = ? AND revoked_at IS NULL AND expires_at > ?
            """, (_digest(token), int(time.time()))).fetchone()
        return (row[0], row[1].split()) if row else None

    @staticmethod
    def active(connection, token_id):
        return connection.execute("""
            SELECT 1 FROM agent_tokens WHERE id = ? AND revoked_at IS NULL AND expires_at > ?
        """, (token_id, int(time.time()))).fetchone() is not None

    def list(self):
        with closing(self.store.connect()) as connection:
            rows = connection.execute("""
                SELECT id, label, scopes, issued_at, expires_at, revoked_at
                FROM agent_tokens ORDER BY issued_at DESC, id
            """).fetchall()
        return [_details(row) for row in rows]

    def revoke(self, token_id):
        with closing(self.store.connect()) as connection, connection:
            return self.revoke_in_transaction(connection, token_id)

    @staticmethod
    def revoke_in_transaction(connection, token_id):
        cursor = connection.execute("""
            UPDATE agent_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE id = ?
        """, (int(time.time()), token_id))
        return cursor.rowcount == 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    issuer = commands.add_parser("create", help="Issue a credential into a new owner-only file.")
    issuer.add_argument("--label", required=True)
    issuer.add_argument("--scope", action="append", required=True, choices=SCOPES)
    issuer.add_argument("--expires-days", type=int, default=30)
    issuer.add_argument("--out-file", type=Path, required=True)
    commands.add_parser("list", help="List credentials without their secrets.")
    revoker = commands.add_parser("revoke", help="Revoke an issued credential.")
    revoker.add_argument("id")
    args = parser.parse_args()
    try:
        path = Path(os.environ.get("FITNESSLOG_DB", "/data/fitness.sqlite3"))
        tokens = AgentTokenStore(LogStore(path))
        if args.command == "create":
            result = tokens.issue(args.label, args.scope, args.expires_days, args.out_file)
        elif args.command == "list":
            result = tokens.list()
        elif tokens.revoke(args.id):
            result = {"id": args.id, "revoked": True}
        else:
            parser.exit(1, "Unknown credential ID.\n")
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"Could not manage the credential. {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
