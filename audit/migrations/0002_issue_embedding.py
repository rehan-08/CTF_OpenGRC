from django.db import migrations
from pgvector.django import VectorExtension, VectorField


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]
    operations = [
        VectorExtension(),
        migrations.AddField(
            model_name="issue",
            name="embedding",
            field=VectorField(blank=True, dimensions=768, null=True),
        ),
    ]
