"""笔记全文索引：为 title 与 content_plain 建 MySQL FULLTEXT（ngram 解析器，支持中文）。

替代原先由 DRF SearchFilter 生成的 LIKE '%kw%' 查询；ngram 解析器按 2 字切分，
适配中文无空格分词的情况。
"""

from django.db import migrations

FORWARD = (
    "ALTER TABLE notes ADD FULLTEXT INDEX ft_notes_title_content "
    "(title, content_plain) WITH PARSER ngram;"
)
BACKWARD = "ALTER TABLE notes DROP INDEX ft_notes_title_content;"


class Migration(migrations.Migration):

    dependencies = [
        ("notes", "0016_review_schedule"),
    ]

    operations = [
        migrations.RunSQL(FORWARD, BACKWARD),
    ]
