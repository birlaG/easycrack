import re
from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def hl(text):
    """**important** -> highlighter pen. Everything is escaped first."""
    return mark_safe(re.sub(r"\*\*(.+?)\*\*", r"<mark>\1</mark>", escape(text)))
