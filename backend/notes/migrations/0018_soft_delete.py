"""软删除：笔记本与笔记增加回收站字段。

删除改为标记 is_deleted + deleted_at，数据保留可恢复；
默认管理器过滤已删除记录，回收站与导出通过 all_objects 访问。
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notes", "0017_note_fulltext_index"),
    ]

    operations = [
        migrations.AddField(
            model_name="notebook",
            name="is_deleted",
            field=models.BooleanField(db_index=True, default=False, verbose_name="是否已删除"),
        ),
        migrations.AddField(
            model_name="notebook",
            name="deleted_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="删除时间"),
        ),
        migrations.AddField(
            model_name="note",
            name="is_deleted",
            field=models.BooleanField(db_index=True, default=False, verbose_name="是否已删除"),
        ),
        migrations.AddField(
            model_name="note",
            name="deleted_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="删除时间"),
        ),
    ]
