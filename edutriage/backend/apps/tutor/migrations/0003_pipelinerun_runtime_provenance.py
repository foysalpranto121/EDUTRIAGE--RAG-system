from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("tutor", "0002_alter_feedback_flag_reason")]
    operations = [migrations.AddField(
        model_name="pipelinerun", name="runtime_provenance", field=models.JSONField(blank=True, default=dict)
    )]
