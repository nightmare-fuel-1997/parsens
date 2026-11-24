"""Shared Django-admin base — break-glass superuser access via admin alias."""

from django.contrib import admin
from django.db import connections
from django.db.models import BooleanField, CharField, ForeignKey, TextField

USING = "admin" if "admin" in connections else "default"


class BypassRLSModelAdmin(admin.ModelAdmin):
    """ModelAdmin that routes admin queries through the BYPASSRLS alias."""

    using = USING
    list_per_page = 100

    def get_queryset(self, request):
        return super().get_queryset(request).using(self.using)

    def save_model(self, request, obj, form, change):
        obj.save(using=self.using)

    def delete_model(self, request, obj):
        obj.delete(using=self.using)

    def delete_queryset(self, request, queryset):
        pks = list(queryset.values_list("pk", flat=True))
        queryset.model._default_manager.using(self.using).filter(pk__in=pks).delete()

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        kwargs["queryset"] = db_field.remote_field.model._default_manager.using(self.using).all()
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        kwargs["queryset"] = db_field.remote_field.model._default_manager.using(self.using).all()
        return super().formfield_for_manytomany(db_field, request, **kwargs)


def register_app_models(app_label, skip=()):
    """Auto-register concrete models of an app with BypassRLSModelAdmin."""
    from django.apps import apps as dj_apps

    skip_ids = {m._meta.label_lower for m in skip}
    for model in dj_apps.get_app_config(app_label).get_models():
        meta = model._meta
        if meta.proxy or meta.auto_created or meta.label_lower in skip_ids:
            continue
        if model in admin.site._registry:
            continue
        concrete = [f for f in meta.concrete_fields if not f.primary_key]
        attrs = {
            "list_display": [meta.pk.name] + [f.name for f in concrete[:5]],
            "search_fields": [
                f.name for f in concrete if isinstance(f, (CharField, TextField))
            ][:4],
            "raw_id_fields": [f.name for f in concrete if isinstance(f, ForeignKey)],
            "list_filter": [f.name for f in concrete if isinstance(f, BooleanField)][:3],
        }
        admin_class = type(f"{model.__name__}AutoAdmin", (BypassRLSModelAdmin,), attrs)
        admin.site.register(model, admin_class)
