from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("research", "0005_gatecalibration_provenance")]
    operations = [migrations.AddField(model_name="experiment", name="run_config",
                                    field=models.JSONField(default=dict, blank=True))]
