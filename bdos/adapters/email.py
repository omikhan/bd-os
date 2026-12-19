"""Email adapter (Phase 4: Gmail).

The MVP never sends email. `send_approved` is the single choke point future
integrations must use: it refuses anything without a matching approval hash.
"""
from __future__ import annotations

from bdos.db.connection import Database
from bdos.services.normalize import text_hash


class EmailProvider:
    name = "manual"

    def create_draft(self, to: str, subject: str, body: str) -> str:
        raise NotImplementedError("Gmail integration arrives in Phase 4")

    def send(self, to: str, subject: str, body: str) -> str:
        raise NotImplementedError("Gmail integration arrives in Phase 4")


def send_approved(db: Database, outreach_id: int, provider: EmailProvider) -> str:
    o = db.get("outreach", outreach_id)
    if o is None or o["channel"] != "email":
        raise ValueError("Not an email outreach")
    if o["status"] != "approved" or text_hash(o["subject"], o["body"]) != o["approved_text_hash"]:
        raise PermissionError("Email is not approved in its current form")
    ex = db.get("executives", o["executive_id"])
    if not ex["email"]:
        raise ValueError("No email address on file")
    message_id = provider.send(ex["email"], o["subject"], o["body"])
    db.log("email_sent", "outreach", outreach_id, {"provider": provider.name, "message_id": message_id})
    return message_id
