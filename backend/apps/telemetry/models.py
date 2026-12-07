"""Parsense Telemetry — SensorMetricType, C-11 TenantSafe SensorTelemetry, and MetricHourlyAggregate."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied
from django.db import models
from django.db.models.functions import Now


class UnscopedTelemetryQueryError(PermissionDenied, RuntimeError):
    """Raised when SensorTelemetry is queried/written on default DB without an org_id filter."""


def _where_node_has_org_filter(node) -> bool:
    if getattr(node, "negated", False):
        return False
    children = getattr(node, "children", None)
    if not children:
        return False
    connector = getattr(node, "connector", "AND")
    results = []
    for child in children:
        if hasattr(child, "children"):
            results.append(_where_node_has_org_filter(child))
            continue
        lhs = getattr(child, "lhs", None)
        target = getattr(lhs, "target", None)
        col = getattr(target, "column", None) or getattr(target, "attname", None)
        lookup_name = getattr(child, "lookup_name", None)
        rhs = getattr(child, "rhs", None)
        if col == "org_id" and not getattr(child, "negated", False):
            if (
                lookup_name == "exact"
                and rhs not in (None, "")
                and not hasattr(rhs, "resolve_expression")
            ):
                results.append(True)
                continue
            if (
                lookup_name == "in"
                and rhs
                and not hasattr(rhs, "resolve_expression")
                and all(v not in (None, "") for v in rhs)
            ):
                results.append(True)
                continue
        results.append(False)
    if connector == "OR":
        return bool(results) and all(results)
    return any(results)


class TenantSafeTelemetryQuerySet(models.QuerySet):
    """Fail-closed ORM tenant guard for compressed TimescaleDB table `sensor_telemetry`."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._admin_unscoped = False

    def _clone(self):
        c = super()._clone()
        c._admin_unscoped = self._admin_unscoped
        return c

    def using(self, alias):
        clone = super().using(alias)
        from django.conf import settings
        from django.db import connections

        if alias == "admin" or (
            alias == "default"
            and "admin" not in connections.databases
            and getattr(settings, "DEBUG", False)
        ):
            clone._admin_unscoped = True
        else:
            clone._admin_unscoped = False
        return clone

    def _has_org_filter(self) -> bool:
        return _where_node_has_org_filter(self.query.where)

    def _require_org_scope(self) -> None:
        if self._admin_unscoped or self._db == "admin":
            return
        if not self._has_org_filter():
            raise UnscopedTelemetryQueryError(
                "SensorTelemetry queries on the default connection require an explicit org_id filter."
            )

    def filter(self, *args, **kwargs):
        if not self._admin_unscoped and self._db != "admin" and not self._has_org_filter():
            if ("org_id" in kwargs and kwargs["org_id"] in (None, "")) or (
                "org" in kwargs and kwargs["org"] in (None, "")
            ):
                raise UnscopedTelemetryQueryError(
                    "SensorTelemetry queries require a non-empty org_id filter."
                )
        clone = super().filter(*args, **kwargs)
        clone._require_org_scope()
        return clone

    def exclude(self, *args, **kwargs):
        clone = super().exclude(*args, **kwargs)
        clone._require_org_scope()
        return clone

    def get(self, *args, **kwargs):
        if not args and not kwargs:
            self._require_org_scope()
        return super().get(*args, **kwargs)

    def _fetch_all(self):
        self._require_org_scope()
        return super()._fetch_all()

    def count(self):
        self._require_org_scope()
        return super().count()

    def exists(self):
        self._require_org_scope()
        return super().exists()

    def aggregate(self, *args, **kwargs):
        self._require_org_scope()
        return super().aggregate(*args, **kwargs)

    def _iterator(self, use_chunked_fetch, chunk_size):
        self._require_org_scope()
        return super()._iterator(use_chunked_fetch, chunk_size)

    def update(self, **kwargs):
        self._require_org_scope()
        return super().update(**kwargs)

    def delete(self):
        self._require_org_scope()
        return super().delete()

    def create(self, **kwargs):
        if kwargs.get("org") is None and kwargs.get("org_id") in (None, ""):
            raise UnscopedTelemetryQueryError("SensorTelemetry.create() requires non-null org_id.")
        return super().create(**kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        objs_list = list(objs)
        for obj in objs_list:
            if getattr(obj, "org_id", None) in (None, ""):
                raise UnscopedTelemetryQueryError(
                    "SensorTelemetry.bulk_create() requires every row to carry non-null org_id."
                )
        return super().bulk_create(objs_list, *args, **kwargs)


TenantSafeTelemetryManager = models.Manager.from_queryset(TenantSafeTelemetryQuerySet)


class SensorMetricType(models.Model):
    """Global environmental metric catalog (temp, humidity, pressure)."""

    metric_key = models.CharField(max_length=20, primary_key=True)
    display_name = models.CharField(max_length=100)
    unit = models.CharField(max_length=20)
    value_type = models.CharField(max_length=20, default="numeric", null=True)
    is_tier1 = models.BooleanField(default=False, null=True)
    icon_name = models.CharField(max_length=50, null=True)

    class Meta:
        db_table = "sensor_metric_types"


class SensorTelemetry(models.Model):
    """Unmanaged TimescaleDB hypertable storing 1-minute environmental telemetry."""

    server_received_ts = models.DateTimeField(db_default=Now(), primary_key=True)
    device_ts = models.DateTimeField()
    org = models.ForeignKey(
        "tenants.Organization",
        db_column="org_id",
        on_delete=models.RESTRICT,
        related_name="+",
    )
    slot = models.ForeignKey(
        "devices.SensorSlot",
        db_column="slot_id",
        on_delete=models.RESTRICT,
        related_name="+",
    )
    unit_id = models.CharField(max_length=100, null=True, blank=True)
    metrics = models.JSONField(default=dict)
    sensor_errors = models.JSONField(default=list, null=True, blank=True)
    clock_drift = models.BooleanField(default=False, null=True)

    objects = TenantSafeTelemetryManager()

    class Meta:
        db_table = "sensor_telemetry"
        managed = False


class MetricHourlyAggregate(models.Model):
    """Permanent hourly rollup table (TimescaleDB + FORCE RLS)."""

    id = models.BigAutoField(primary_key=True)
    bucket_hr = models.DateTimeField()
    org_id = models.UUIDField()
    slot_id = models.IntegerField()
    metric = models.ForeignKey(
        SensorMetricType,
        db_column="metric_key",
        on_delete=models.RESTRICT,
        related_name="+",
    )
    avg_val = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    min_val = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    max_val = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    stddev_val = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    sample_count = models.IntegerField(default=0)

    class Meta:
        db_table = "metric_hourly_aggregates"
        managed = False

    @property
    def high_variance(self) -> bool:
        """Compute `GENERATED ALWAYS AS` variance flag cleanly without emitting INSERT NULLs."""
        if self.avg_val is not None and self.stddev_val is not None:
            avg_f = float(self.avg_val)
            if avg_f != 0.0:
                return float(self.stddev_val) > (0.15 * abs(avg_f))
        return False
