from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0003_remove_annotationtask_blind_mode_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="annotationtask", name="type",
            field=models.CharField(max_length=30, choices=[
                ("premise_validation", "Premise validation"),
                ("oos_verification", "Out-of-syllabus verification"),
                ("claim_support", "Claim support"),
                ("response_rating", "Response rating"),
                ("judge_validation", "Judge validation"),
                ("dataset_review", "Dataset review"),
            ]),
        ),
        migrations.CreateModel(
            name="DatasetReviewDecision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("labels", models.JSONField()),
                ("source_sha256", models.CharField(max_length=64)),
                ("review_sha256", models.CharField(max_length=64)),
                ("supporting_annotations", models.JSONField(default=list)),
                ("rationale", models.TextField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("adjudicated_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                    related_name="+", to=settings.AUTH_USER_MODEL)),
                ("item", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT,
                    related_name="review_decision", to="annotation.annotationitem")),
            ],
            options={"ordering": ["item_id"]},
        ),
    ]
