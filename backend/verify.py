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
            raise ValueError("验证码刚发过，请 60 秒后再试")
        code = "%06d" % secrets.randbelow(1_000_000)
        conn.execute("UPDATE email_codes SET used=1 WHERE email=? AND purpose=? AND used=0", (email, purpose))
        inserted = conn.execute("INSERT INTO email_codes(email,purpose,code,expires,tries,used,created) VALUES(?,?,?,?,0,0,?)",
                     (email, purpose, code, now + TTL, now))
        return (code, inserted.lastrowid) if receipt else code


def check(email, purpose, code):
    email = email.strip().lower()
    if not isinstance(code, str) or len(code.strip()) != 6 or not code.strip().isascii() or not code.strip().isdigit():
        return False, "验证码是 6 位数字"
    with D.transaction() as conn:
        lock = " FOR UPDATE" if D.IS_PG else ""
        row = conn.execute("SELECT * FROM email_codes WHERE email=? AND purpose=? AND used=0 "
                           "ORDER BY id DESC LIMIT 1" + lock, (email, purpose)).fetchone()
        if not row:
            return False, "请先获取验证码"
        if row["expires"] <= D.now():
            return False, "验证码已过期，请重新获取"
        if row["tries"] >= MAX_TRIES:
            return False, "尝试次数过多，请重新获取"
        if not hmac.compare_digest(row["code"], code.strip()):
            conn.execute("UPDATE email_codes SET tries=tries+1 WHERE id=?", (row["id"],))
            return False, "验证码不正确"
        conn.execute("UPDATE email_codes SET used=1 WHERE id=?", (row["id"],))
        return True, None
