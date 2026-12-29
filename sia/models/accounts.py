"""One verified subject owns one learner. Locks last through the unit of work."""

from sqlalchemy import select, text

from .orm import AccountRow, ReceiptRow
from .repository_base import Repository


class Accounts(Repository):
    subject: str | None = None
    learner: str | None = None

    def scope(self, subject: str | None, write: bool):
        self.subject = subject
        dialect = self.session.get_bind().dialect.name
        if write and dialect == "sqlite":
            self.session.execute(text("BEGIN IMMEDIATE"))
        if subject:
            if write and dialect == "postgresql":
                # Also serialize the first request, before an account row exists.
                self.session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:subject,0))"),
                    {"subject": subject},
                )
            self.learner = self.session.scalar(
                select(AccountRow.learner_id).where(AccountRow.subject == subject)
            )

    def require(self, learner_id):
        if self.subject and (not self.learner or learner_id != self.learner):
            raise LookupError("Unknown learner")

    def bind(self, learner_id):
        if self.subject:
            self.session.add(AccountRow(subject=self.subject, learner_id=learner_id))
            self.flush()
            self.learner = learner_id

    def receipt(self, learner_id, key):
        return self.session.get(ReceiptRow, (learner_id, key))

    def record(self, learner_id, key, fingerprint, result):
        self.session.add(
            ReceiptRow(
                learner_id=learner_id,
                request_key=key,
                fingerprint=fingerprint,
                result=result,
            )
        )
