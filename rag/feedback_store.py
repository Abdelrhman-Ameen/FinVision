"""Single-host encrypted review queue. The web process only uses submit, withdraw and purge."""

from contextlib import closing, contextmanager
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sqlite3
from tempfile import NamedTemporaryFile
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .feedback import KINDS, MODES, ROUTES, digest, encode, recommend

RETENTION = 30 * 86400
MAX_CASES = 5000
MAX_MINUTE = 20
CAUSES = ("calculation", "retrieval", "freshness", "reasoning", "privacy", "abuse", "unconfirmed")
ACTIONS = {
    "calculation": "Reproduce with synthetic operands and add a deterministic calculation test.",
    "retrieval": "Check the source, index version and ranking. Add a retrieval regression.",
    "freshness": "Verify release date and replace the approved source through normal ingestion.",
    "reasoning": "Test a synthetic equivalent. Review the corrected tool plan before export.",
    "privacy": "Discard the report and investigate the data boundary.",
    "abuse": "Reject. Never copy submitted content into examples.",
    "unconfirmed": "Close without training if the problem cannot be reproduced.",
}


class QueueFull(Exception):
    pass


class IntegrityError(ValueError):
    pass


def load_key(folder):
    """Create a per-installation key exclusively. Losing it must never silently re-key a queue."""
    path = folder / "key"
    if not path.exists() and not (folder / "queue.sqlite").exists():
        key = AESGCM.generate_key(bit_length=256)
        if os.name == "nt":
            import win32crypt

            key = win32crypt.CryptProtectData(key, None, None, None, None, 1)
        # Publish a fully written key atomically without replacing another worker's key.
        with NamedTemporaryFile(dir=folder, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(key)
                f.close()
                os.link(tmp, path)
            except FileExistsError:
                pass
            finally:
                f.close()
                tmp.unlink(missing_ok=True)
    if path.is_symlink() or (os.name != "nt" and path.stat().st_mode & 0o077):
        raise IntegrityError("Unsafe key permissions")
    key = path.read_bytes()
    if os.name == "nt":
        import win32crypt

        try:
            key = win32crypt.CryptUnprotectData(key, None, None, None, 1)[1]
        except Exception as exc:
            raise IntegrityError("Cannot unlock feedback key for this user") from exc
    if len(key) != 32:
        raise IntegrityError("Invalid feedback key")
    return key


class Store:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.database = self.folder / "queue.sqlite"
        self.bundle = self.folder / "stage3.jsonl"

    @contextmanager
    def transaction(self):
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.folder.is_symlink() or self.database.is_symlink() or self.bundle.is_symlink():
            raise IntegrityError("Unsafe feedback directory")
        if os.name != "nt" and self.folder.stat().st_mode & 0o077:
            raise IntegrityError("Use a private feedback directory")
        cipher = AESGCM(load_key(self.folder))
        with closing(sqlite3.connect(self.database, timeout=4)) as db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY,created INTEGER NOT NULL, payload BLOB NOT NULL)"
            )
            db.execute("CREATE INDEX IF NOT EXISTS by_time ON reports(created)")
            db.execute("CREATE TABLE IF NOT EXISTS limits(bucket INTEGER PRIMARY KEY, used INTEGER NOT NULL)")
            now = int(time.time())
            db.execute("DELETE FROM limits WHERE bucket<?", (now // 60 - 1,))
            expired = db.execute("DELETE FROM reports WHERE created<=?", (now - RETENTION,)).rowcount
            if expired:
                self.invalidate()
                db.commit()
                db.execute("BEGIN IMMEDIATE")
            yield db, cipher, now
            db.commit()

    def invalidate(self):
        self.bundle.unlink(missing_ok=True)

    def purge(self):
        if self.database.exists():
            with self.transaction():
                pass

    @staticmethod
    def seal(cipher, case):
        nonce = secrets.token_bytes(12)
        aad = encode(["finchat.feedback.v1", case["id"], case["created"]])
        return nonce + cipher.encrypt(nonce, encode(case), aad)

    @staticmethod
    def read(cipher, row):
        if not row:
            raise ValueError("Unknown or expired report")
        key, created, blob = row
        try:
            raw = cipher.decrypt(blob[:12], blob[12:], encode(["finchat.feedback.v1", key, created]))
            case = json.loads(raw)
        except (InvalidTag, ValueError, TypeError) as exc:
            raise IntegrityError("Invalid authenticated feedback") from exc
        if case["created"] != created or case["id"] != key:
            raise IntegrityError("Feedback identity mismatch")
        return case

    def submit(self, key, route, info, kind, mode):
        if kind not in KINDS or mode not in MODES or route not in ROUTES | {"other"}:
            raise ValueError("Invalid feedback")
        if mode == "category":
            info = None
        elif not info:
            raise ValueError("No approved diagnostics")
        with self.transaction() as (db, cipher, now):
            bucket = now // 60
            if db.execute("SELECT count(*) FROM reports").fetchone()[0] >= MAX_CASES:
                raise QueueFull
            db.execute(
                "INSERT INTO limits VALUES(?,1) ON CONFLICT(bucket) DO UPDATE SET used=used+1", (bucket,)
            )
            if db.execute("SELECT used FROM limits WHERE bucket=?", (bucket,)).fetchone()[0] > MAX_MINUTE:
                raise QueueFull
            case = dict(
                id=key,
                created=now,
                kind=kind,
                route=route,
                consent=mode,
                policy=1,
                suggestion=recommend(kind, route, info),
                details=info,
                state="pending",
                history=[],
            )
            db.execute("INSERT INTO reports VALUES(?,?,?)", (key, now, self.seal(cipher, case)))
        return now + RETENTION

    def remove(self, key):
        if not self.database.exists():
            raise ValueError("Unknown report")
        with self.transaction() as (db, _, _):
            if not db.execute("DELETE FROM reports WHERE id=?", (key,)).rowcount:
                raise ValueError("Unknown report")
            self.invalidate()

    def cases(self):
        with self.transaction() as (db, cipher, _):
            return [self.read(cipher, row) for row in db.execute("SELECT * FROM reports ORDER BY created,id")]

    def summary(self):
        counts = Counter()
        for case in self.cases():
            cause = case.get("cause", case["suggestion"])
            counts[case["state"], cause, case["route"], case["kind"]] += 1
        return [
            dict(state=s, cause=c, route=r, kind=k, count=n, next_step=ACTIONS[c])
            for (s, c, r, k), n in counts.most_common()
        ]

    def review(self, key, action, *, cause=None, example=None, proof=None):
        """Only the offline CLI can classify, propose and approve. No free-form label or answer."""
        from .stage3 import candidate

        with self.transaction() as (db, cipher, now):
            case = self.read(cipher, db.execute("SELECT * FROM reports WHERE id=?", (key,)).fetchone())
            state = case["state"]
            if action == "classify" and state == "pending" and cause in CAUSES:
                case["cause"] = cause
                case["state"] = "classified"
                if cause in {"privacy", "abuse"}:
                    case["details"] = None
            elif action == "reject" and state in ("pending", "classified", "proposed", "approved"):
                case["state"] = "rejected"
                case["details"] = None
                case.pop("example", None)
                case.pop("proof", None)
                self.invalidate()
            elif action == "resolve" and state == "classified":
                case["state"] = "resolved"
            elif (
                action == "propose"
                and state == "classified"
                and case["cause"] == "reasoning"
                and case["consent"] == "training"
            ):
                plan = candidate(case, example)
                case.update(state="proposed", example=example, proof=digest(plan))
            elif action == "approve" and state == "proposed":
                plan = candidate(case, case["example"])
                if not proof or proof != case["proof"] or proof != digest(plan):
                    raise ValueError("Review the exact current candidate first")
                case["state"] = "approved"
                self.invalidate()
            else:
                raise ValueError("Invalid review transition or missing consent")
            case["history"].append([now, action])
            db.execute("UPDATE reports SET payload=? WHERE id=?", (self.seal(cipher, case), key))
            return case

    def _snapshot(self, db, cipher):
        from .stage3 import candidate

        unique = {}
        approvals = []
        for row in db.execute("SELECT * FROM reports ORDER BY id"):
            case = self.read(cipher, row)
            if case["state"] != "approved":
                continue
            sample = candidate(case, case["example"])
            if digest(sample) != case["proof"]:
                raise IntegrityError("Candidate has changed since review")
            approvals.append(digest(case))
            unique[case["example"]] = sample
        if not unique:
            raise ValueError("No active human approvals")
        # A single immutable example per reviewed template. Votes never affect sampling weight.
        lines = b"".join(encode(unique[k]) + b"\n" for k in sorted(unique))
        return lines, dict(
            schema="finchat.stage3.v1",
            sha256=sha256(lines).hexdigest(),
            approvals=digest(approvals),
            examples=len(unique),
            templates=sorted(unique),
        )

    def export(self):
        """Publish one atomic JSONL snapshot derived only from trusted synthetic templates."""
        with self.transaction() as (db, cipher, _):
            payload, manifest = self._snapshot(db, cipher)
            with NamedTemporaryFile(dir=self.folder, delete=False) as f:
                tmp = Path(f.name)
                try:
                    f.write(payload)
                    f.close()
                    tmp.replace(self.bundle)
                finally:
                    f.close()
                    tmp.unlink(missing_ok=True)
            return manifest

    def load_stage3(self, expected_sha256):
        """Rebuild from live approvals at use time. Never train by globbing a directory."""
        with self.transaction() as (db, cipher, _):
            expected, manifest = self._snapshot(db, cipher)
            if (
                self.bundle.is_symlink()
                or self.bundle.stat().st_size != len(expected)
                or expected_sha256 != manifest["sha256"]
                or self.bundle.read_bytes() != expected
            ):
                raise IntegrityError("Unapproved or altered Stage 3 export")
            return [json.loads(line) for line in expected.splitlines()]
