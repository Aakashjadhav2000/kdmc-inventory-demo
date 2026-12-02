import uuid
from django.db import models
from django.conf import settings
from django.db.models import Q
class Location(models.Model):
    class Kind(models.TextChoices):
        CDS='CDS','Central Drug Store'
        DS='DS','Regional Drug Store'
        UPHC='UPHC','Urban Primary Health Center'
        RPHC='RPHC','Rural Primary Health Center'
        HWC='HWC','Health Wellness Center'
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    code=models.CharField(max_length=40,unique=True)
    name=models.CharField(max_length=200)
    kind=models.CharField(max_length=4,choices=Kind.choices)
    parent=models.ForeignKey('self',null=True,blank=True,on_delete=models.PROTECT,related_name='children')
    active=models.BooleanField(default=True)
    class Meta:
        constraints=[models.CheckConstraint(condition=(Q(kind='CDS',parent__isnull=True)|Q(kind__in=['DS','UPHC','RPHC','HWC'],parent__isnull=False)),name='valid_location_root'),models.UniqueConstraint(fields=['kind'],condition=Q(kind='CDS'),name='single_cds')]


class LocationGrant(models.Model):
    """AUTH-002: an explicit, revocable grant to read the location directory."""

    employee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='location_grants'
    )
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['employee', 'location'], name='unique_employee_location_grant'
            )
        ]
