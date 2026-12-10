"""Sends account emails (sign-up and password-reset codes) to the address the person entered.

Order: Resend (RESEND_API_KEY + RESEND_FROM, needs a domain verified in Resend) -> the owner's connected
Gmail (works without a domain) -> printed to the server console (development, or the owner's own first sign-up
on a new server before Gmail is connected).
"""
import os

import requests

from jobbot.core import accounts, config

APP_NAME = os.getenv("APP_NAME", "AutoApply")


class NotConfigured(RuntimeError):
    """This server cannot send email yet (shown to visitors as a plain message)."""


def _content(code: str, purpose: str) -> tuple[str, str, str]:
    """Subject, plain text and designed (HTML) versions of a code email. Written like a bank's security email:
    no links (a link to a new or IP-like domain is a strong spam signal), no marketing line, the same words in both
    versions, and the code as one unbroken number so it copies cleanly on a phone."""
    signup = purpose == "signup"
    action = "finish creating your account" if signup else "reset your password"
    heading = "Confirm your email address" if signup else "Reset your password"
    subject = f"{code} is your {APP_NAME} verification code"
    text = (f"{heading}\n\n"
            f"Your {APP_NAME} verification code is:\n\n{code}\n\n"
            f"Enter it on the {APP_NAME} page to {action}. The code expires in 10 minutes and works only once.\n\n"
            f"If you did not request this code, you can ignore this email. Nobody can use your email address without it.\n\n"
            f"{APP_NAME}")
    preview = f"Your code is {code}. It expires in 10 minutes."
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light"><title>{subject}</title></head>
<body style="margin:0;padding:0;background:#f6f7f9;-webkit-text-size-adjust:100%">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent">{preview}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f6f7f9">
<tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:460px;background:#ffffff;border:1px solid #e4e7ec;border-radius:12px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif">
<tr><td style="padding:28px 28px 0">
  <table role="presentation" cellpadding="0" cellspacing="0"><tr>
    <td style="width:28px;height:28px;background:#2952cc;border-radius:7px;color:#ffffff;font-size:14px;font-weight:700;text-align:center;line-height:28px">J</td>
    <td style="padding-left:10px;font-size:15px;font-weight:600;color:#101828">{APP_NAME}</td>
  </tr></table>
</td></tr>
<tr><td style="padding:24px 28px 0">
  <h1 style="margin:0 0 8px;font-size:20px;line-height:1.35;font-weight:600;color:#101828">{heading}</h1>
  <p style="margin:0;font-size:15px;line-height:1.6;color:#475467">Use this code to {action}.</p>
</td></tr>
<tr><td style="padding:20px 28px 0">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
    <td align="center" style="background:#f2f4f7;border:1px solid #e4e7ec;border-radius:10px;padding:16px 8px;font-family:'SF Mono',Menlo,Consolas,'Courier New',monospace;font-size:30px;line-height:1.2;font-weight:700;letter-spacing:6px;color:#101828">{code}</td>
  </tr></table>
  <p style="margin:10px 0 0;font-size:13px;line-height:1.5;color:#667085;text-align:center">Expires in 10 minutes &middot; works only once</p>
</td></tr>
<tr><td style="padding:24px 28px 28px">
  <p style="margin:0;padding-top:20px;border-top:1px solid #e4e7ec;font-size:13px;line-height:1.6;color:#667085">If you did not request this code, you can ignore this email. Nobody can use your email address without it.</p>
</td></tr>
</table>
<p style="margin:16px 0 0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;font-size:12px;line-height:1.5;color:#98a2b3">Sent by {APP_NAME} because this address was entered to {"sign up" if signup else "reset a password"}.</p>
</td></tr></table>
</body></html>"""
    return subject, text, html


def _resend(to: str, subject: str, text: str, html: str = "") -> bool:
    key, sender = os.getenv("RESEND_API_KEY"), os.getenv("RESEND_FROM")
    if not (key and sender):
        return False
    r = requests.post("https://api.resend.com/emails", timeout=20, headers={"Authorization": f"Bearer {key}"},
                      json={"from": sender, "to": [to], "subject": subject, "text": text, **({"html": html} if html else {}),
                            "headers": {"Auto-Submitted": "auto-generated"}})
    if r.status_code >= 300:
        raise RuntimeError(f"Resend could not send the email: {r.text[:200]}")
    return True


def _owner_gmail(to: str, subject: str, text: str, html: str = "") -> bool:
    from jobbot.integrations import gmail
    with config.using_workspace(config.ROOT):  # the owner's connected Gmail
        if not gmail.can_send():
            return False
        gmail.send_email(to, subject, text, html=html or None, sender_name=APP_NAME)
        return True


def send_code(to: str, code: str, purpose: str):
    to = accounts.normalize_email(to)
    subject, text, html = _content(code, purpose)
    if _resend(to, subject, text, html):
        return
    if _owner_gmail(to, subject, text, html):
        return
    if os.getenv("DEV_PRINT_CODES") == "1":
        print(f"[dev] {purpose} code for {to}: {code}")
        return
    if to == accounts.owner_email():
        # A new server has no email sender until the owner connects Gmail; the owner reads their own code in the
        # server log ("docker compose logs app"). Nobody else's code is ever printed.
        print(f"[owner] {purpose} code for {to}: {code}")
        return
    print("Sign-up code not sent: no email sender. Connect Gmail on the owner account (Setup -> Gmail) "
          "or set RESEND_API_KEY and RESEND_FROM.")
    raise NotConfigured("Sign-up by email is not open yet. Please try again later or contact the site owner.")
