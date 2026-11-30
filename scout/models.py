import uuid

from django.conf import settings
from django.db import models


class Access(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    generation = models.UUIDField(default=uuid.uuid4)
    state = models.CharField(max_length=12, default="pending")

    @classmethod
    def active_generation(cls, user):
        return cls.objects.filter(user=user, user__is_active=True, state="active").values_list("generation", flat=True).first()


class Invite(models.Model):
    digest = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    expires = models.DateTimeField()
    used = models.BooleanField(default=False)


class Audit(models.Model):
    created = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=40)
    target = models.PositiveBigIntegerField(null=True)


class Rate(models.Model):
    key = models.CharField(max_length=100, unique=True)
    count = models.PositiveIntegerField(default=0)
    expires = models.DateTimeField()


class Batch(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created = models.DateTimeField(auto_now_add=True)
    mode = models.CharField(max_length=8)
    count = models.PositiveIntegerField()
    result = models.JSONField(null=True)
