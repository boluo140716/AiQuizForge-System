from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notes", "0021_alter_notebook_options_note_is_pinned_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="note",
            name="kp_content_hash",
            field=models.CharField(
                blank=True,
                default="",
                max_length=32,
                verbose_name="知识点内容哈希",
            ),
        ),
    ]
