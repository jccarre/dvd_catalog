from django.contrib import admin

from .models import Genre, Language, Movie


@admin.register(Movie)
class MovieAdmin(admin.ModelAdmin):
    list_display = ("title", "year", "rating", "runtime", "location")
    list_filter = ("genres", "rating", "languages", "subtitles")
    search_fields = ("title", "original_title", "director", "barcode")
    filter_horizontal = ("genres", "languages", "subtitles")


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Language)
class LanguageAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
