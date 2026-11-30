from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("catalog", "0002_search_indexes")]
    operations = [
        migrations.AddField(model_name="photoreference", name="active", field=models.BooleanField(default=True)),
    ]
