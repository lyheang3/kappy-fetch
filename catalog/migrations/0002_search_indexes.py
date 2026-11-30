from django.contrib.postgres.operations import TrigramExtension
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]
    operations = [
        TrigramExtension(),
        migrations.RunSQL(
            [
                "CREATE INDEX catalog_branch_name_trgm ON catalog_branch USING gin (name_key gin_trgm_ops)",
                "CREATE INDEX catalog_alias_name_trgm ON catalog_alias USING gin (name_key gin_trgm_ops)",
            ],
            ["DROP INDEX catalog_branch_name_trgm", "DROP INDEX catalog_alias_name_trgm"],
        ),
    ]
