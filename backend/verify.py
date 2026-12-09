"""Email verification with one-use codes and a shared, durable attempt limit."""
import hmac
import secrets

import app_db as D

TTL = 600
MAX_TRIES = 5


def issue(email, purpose, *, receipt=False):
    email = email.strip().lower()
    with D.transaction() as conn:
        # Serialize first issuance too, when there is no (email,purpose) row yet.
        if D.IS_PG:
            conn.execute("LOCK TABLE email_codes IN SHARE ROW EXCLUSIVE MODE")
        row = conn.execute("SELECT created FROM email_codes WHERE email=? AND purpose=? ORDER BY id DESC LIMIT 1",
                           (email, purpose)).fetchone()
        now = D.now()
        if row and now - row["created"] < 60:
            raise ValueError("A code was just sent. Wait 60 seconds before trying again.")
        code = "%06d" % secrets.randbelow(1_000_000)
        conn.execute("UPDATE email_codes SET used=1 WHERE email=? AND purpose=? AND used=0", (email, purpose))
        inserted = conn.execute("INSERT INTO email_codes(email,purpose,code,expires,tries,used,created) VALUES(?,?,?,?,0,0,?)",
                     (email, purpose, code, now + TTL, now))
        return (code, inserted.lastrowid) if receipt else code


def check(email, purpose, code):
    email = email.strip().lower()
    if not isinstance(code, str) or len(code.strip()) != 6 or not code.strip().isascii() or not code.strip().isdigit():
        return False, "Enter the six-digit verification code."
    with D.transaction() as conn:
        lock = " FOR UPDATE" if D.IS_PG else ""
        row = conn.execute("SELECT * FROM email_codes WHERE email=? AND purpose=? AND used=0 "
                           "ORDER BY id DESC LIMIT 1" + lock, (email, purpose)).fetchone()
        if not row:
            return False, "Request a verification code first."
        if row["expires"] <= D.now():
            return False, "The code expired. Request a new one."
        if row["tries"] >= MAX_TRIES:
            return False, "Too many attempts. Request a new code."
        if not hmac.compare_digest(row["code"], code.strip()):
            conn.execute("UPDATE email_codes SET tries=tries+1 WHERE id=?", (row["id"],))
            return False, "The verification code is incorrect."
        conn.execute("UPDATE email_codes SET used=1 WHERE id=?", (row["id"],))
        return True, None
