"""The payment check's saved flags. Every query filters on the organization."""

from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert

from app.domain.payment_check import Flag
from app.models import Match, PaymentFlag, Receipt
from app.repositories.tenant import TenantRepository

CONFIRMED = "confirmed"


class PaymentFlagRepository(TenantRepository[PaymentFlag]):
    model = PaymentFlag

    def save(self, flags: Sequence[Flag]) -> None:
        """Adds new flags. One already saved, under any state, is left as it is."""
        if not flags:
            return
        self._session.execute(
            insert(PaymentFlag)
            .values(
                [
                    {
                        "org_id": self._org_id,
                        "key": flag.key,
                        "rule": flag.rule,
                        "charge_id": flag.charge_id,
                        "charge_ids": flag.charge_ids or [flag.charge_id],
                        "words": flag.words,
                    }
                    for flag in flags
                ]
            )
            .on_conflict_do_nothing(constraint="uq_payment_flags_org_id_key")
        )

    def all(self) -> list[PaymentFlag]:
        return list(
            self._session.scalars(
                self._rows().order_by(PaymentFlag.created_at, PaymentFlag.key)
            ).all()
        )

    def one(self, flag_id: UUID) -> PaymentFlag | None:
        return self._session.scalar(self._rows().where(PaymentFlag.id == flag_id).with_for_update())

    def not_ours(self) -> set[UUID]:
        """Charges a person said were not the company's. They stay off client bills."""
        rows = self._session.scalars(
            select(PaymentFlag.charge_ids).where(
                PaymentFlag.org_id == self._org_id, PaymentFlag.state == "not_ours"
            )
        )
        return {charge_id for ids in rows for charge_id in ids}

    def receipt_totals(self, charge_ids: Collection[UUID]) -> dict[UUID, tuple[int, str]]:
        """The confirmed receipt's total and currency for each of these charges."""
        if not charge_ids:
            return {}
        rows = self._session.execute(
            select(Match.charge_id, Receipt.total_minor, Receipt.currency)
            .join(Receipt, and_(Receipt.org_id == Match.org_id, Receipt.id == Match.receipt_id))
            .where(
                Match.org_id == self._org_id,
                Match.charge_id.in_(charge_ids),
                Match.state == CONFIRMED,
                Receipt.total_minor.is_not(None),
            )
        )
        return {
            charge_id: (total, currency) for charge_id, total, currency in rows if total is not None
        }
