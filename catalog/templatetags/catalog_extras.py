from django import template

register = template.Library()


@register.filter
def star_display(value):
    try:
        rating = int(value)
    except (TypeError, ValueError):
        return ""
    rating = max(0, min(rating, 5))
    return "★" * rating + "☆" * (5 - rating)
