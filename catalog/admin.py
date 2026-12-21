from django.contrib import admin

from .models import Award, Genre, Language, Movie


@admin.register(Movie)
class MovieAdmin(admin.ModelAdmin):
    list_display = ("title", "year", "rating", "star_rating", "runtime", "location", "cote_etagere")
    list_filter = ("genres", "awards", "rating", "languages", "subtitles")
    search_fields = ("title", "original_title", "director", "barcode")
    filter_horizontal = ("genres", "languages", "subtitles", "awards")


@admin.register(Award)
class AwardAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Language)
class LanguageAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
