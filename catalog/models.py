from django.db import models


class Brand(models.Model):
    key = models.SlugField(max_length=100, unique=True)
    name = models.CharField(max_length=150)
    name_key = models.CharField(max_length=150)
    source_url = models.URLField(max_length=2048)


class Branch(models.Model):
    key = models.SlugField(max_length=100, unique=True)
    name = models.CharField(max_length=150)
    name_key = models.CharField(max_length=150)
    address = models.CharField(max_length=250)
    address_key = models.CharField(max_length=250)
    district = models.SlugField(max_length=80, db_index=True)
    category = models.CharField(max_length=60)
    brand = models.ForeignKey(Brand, null=True, on_delete=models.PROTECT)
    place_id = models.CharField(max_length=255, unique=True, null=True)
    source_url = models.URLField(max_length=2048)
    checked_on = models.DateField()
    closed = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["district", "name_key", "address_key"], name="catalog_exact_branch"),
        ]


class Alias(models.Model):
    branch = models.ForeignKey(Branch, related_name="aliases", on_delete=models.CASCADE)
    name = models.CharField(max_length=150)
    name_key = models.CharField(max_length=150)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "name_key"], name="catalog_unique_alias")]


class ImportBatch(models.Model):
    key = models.SlugField(max_length=100, unique=True)
    district = models.SlugField(max_length=80)
    source = models.CharField(max_length=150)
    acquired_on = models.DateField()


class Lead(models.Model):
    batch = models.ForeignKey(ImportBatch, related_name="leads", on_delete=models.PROTECT)
    source_id = models.CharField(max_length=250, db_index=True)
    data = models.JSONField()
    branch = models.ForeignKey(Branch, null=True, related_name="leads", on_delete=models.PROTECT)
    review = models.CharField(max_length=10, default="pending")
    decision_note = models.CharField(max_length=400, blank=True)
    reviewed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["batch", "source_id"], name="catalog_batch_source")]


class PhotoReference(models.Model):
    branch = models.ForeignKey(Branch, related_name="photo_refs", on_delete=models.CASCADE)
    source_url = models.URLField(max_length=2048)
    image_url = models.URLField(max_length=2048)
    credit = models.CharField(max_length=200)
    permission_url = models.URLField(max_length=2048)
    license = models.CharField(max_length=60)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "image_url"], name="catalog_photo_source")]
