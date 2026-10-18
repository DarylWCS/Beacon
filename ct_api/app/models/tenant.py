"""Tenants, their companies, and which tenant each user belongs to.

A tenant is one customer: one DB2, one capture deployment (cdc-service, replica writers,
ct-batch, all with the same TENANT_ID), one time zone. A company is a CSnx `cpy_cd`
inside one tenant. Two tenants may both have a company '01', so a company is identified
by (tenant_id, company_code). A company never moves between tenants.

Users see every company of their tenant; company is a dimension, not an access rule.
Design: docs/superpowers/specs/2026-10-11-tenant-and-company-in-measure-views-design.md
"""
from sqlalchemy import Boolean, ForeignKey, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Tenant(Base, TimestampMixin):
    __tablename__ = "tenants"

    # Matches tenant_id (UInt16) on every ClickHouse row, so it is chosen, not generated.
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Model tokens (input + output) the tenant's AI question cards may use per local day;
    # NULL = no cap. Over it, a refresh serves the cached answer and planning is refused.
    insight_daily_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)


class TenantCompany(Base, TimestampMixin):
    __tablename__ = "tenant_companies"

    tenant_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    company_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class UserTenant(Base, TimestampMixin):
    __tablename__ = "user_tenants"

    user: Mapped[str] = mapped_column(String(100), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)


class TenantReader(Base, TimestampMixin):
    """A ClickHouse account that reads ct_reporting directly (Power BI, an analyst) and the
    tenant it may see. ct-api copies these to ct_admin.tenant_users, which the tenant row
    policies look up by currentUser() (tenancy phase 4). App users are in user_tenants."""
    __tablename__ = "tenant_readers"

    clickhouse_user: Mapped[str] = mapped_column(String(100), primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
