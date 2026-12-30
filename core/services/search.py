"""Keyword search over uploaded material (SQLite FTS5, BM25 ranking). Works for Hindi and English."""
import re
from django.db import connection
from core.models import Chunk

STOP = set("the a an of in on is are was were which what who whom following and or to for with by from "
           "as at be that this these those not correct incorrect statement statements one its it "
           "है हैं का की के में से को और या किस कौन निम्न निम्नलिखित".split())


def words(text):
    # Split on spaces/punctuation only, so Hindi vowel signs stay attached to their word.
    found = re.split(r"[\s!-/:-@\[-`{-~।॥“”‘’–—]+", text.lower())
    return [w for w in dict.fromkeys(found) if len(w) > 1 and w not in STOP]


def find(exams, query, limit=12, material=None):
    """exams: the exams whose material may be used (material marked for every exam is always used)."""
    ids = [e.pk for e in exams] or [0]
    terms = words(query)[:60]
    if not terms:
        return []
    match = " OR ".join('"%s"' % t for t in terms)
    with connection.cursor() as c:
        c.execute(
            "SELECT f.rowid FROM chunk_fts f "
            "JOIN core_chunk k ON k.id = f.rowid JOIN core_material m ON m.id = k.material_id "
            "WHERE chunk_fts MATCH %s AND (m.all_exams OR EXISTS (SELECT 1 FROM core_material_exams x "
            "WHERE x.material_id = m.id AND x.exam_id IN (" + ",".join(["%s"] * len(ids)) + "))) "
            "AND (%s IS NULL OR m.id = %s) "
            "ORDER BY bm25(chunk_fts) LIMIT %s",
            [match, *ids, material and material.id, material and material.id, limit])
        found = [r[0] for r in c.fetchall()]
    rows = Chunk.objects.select_related("material").in_bulk(found)
    return [rows[i] for i in found]
