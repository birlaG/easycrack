from django.db import migrations

SQL = [
    "CREATE VIRTUAL TABLE chunk_fts USING fts5(text, content='core_chunk', content_rowid='id', "
    "tokenize=\"unicode61 categories 'L* M* N* Co'\")",
    "CREATE TRIGGER chunk_ai AFTER INSERT ON core_chunk BEGIN "
    "INSERT INTO chunk_fts(rowid, text) VALUES (new.id, new.text); END",
    "CREATE TRIGGER chunk_ad AFTER DELETE ON core_chunk BEGIN "
    "INSERT INTO chunk_fts(chunk_fts, rowid, text) VALUES('delete', old.id, old.text); END",
    "CREATE TRIGGER chunk_au AFTER UPDATE ON core_chunk BEGIN "
    "INSERT INTO chunk_fts(chunk_fts, rowid, text) VALUES('delete', old.id, old.text); "
    "INSERT INTO chunk_fts(rowid, text) VALUES (new.id, new.text); END",
]


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunSQL(SQL, ["DROP TABLE chunk_fts"])]
