from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("research", "0004_dataset_content_sha256_source_filename")]
    operations = [migrations.AddField(
        model_name="gatecalibration", name="provenance", field=models.JSONField(blank=True, default=dict)
    )]
