from django import forms

from catalog.models import Movie


class MovieForm(forms.ModelForm):
    """Public edit form — anyone can correct a movie's data."""

    class Meta:
        model = Movie
        fields = (
            "title",
            "original_title",
            "title_fr",
            "title_en",
            "year",
            "rating",
            "runtime",
            "star_rating",
            "director",
            "synopsis",
            "poster_url",
            "trailer_url",
            "location",
            "barcode",
            "cote_etagere",
            "genres",
            "languages",
            "subtitles",
            "awards",
        )
        widgets = {
            "genres": forms.CheckboxSelectMultiple,
            "languages": forms.CheckboxSelectMultiple,
            "subtitles": forms.CheckboxSelectMultiple,
            "awards": forms.CheckboxSelectMultiple,
        }
