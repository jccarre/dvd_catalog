from django.conf import settings
from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.generic.edit import UpdateView

from .forms import MovieForm
from .imports import ensure_trailer
from .models import Award, Genre, Language, Movie


def movie_list(request):
    movies = Movie.objects.prefetch_related("genres", "languages")

    query = request.GET.get("q", "").strip()
    if query:
        movies = movies.filter(
            Q(title__icontains=query)
            | Q(original_title__icontains=query)
            | Q(director__icontains=query)
        )

    genre_slug = request.GET.get("genre", "")
    if genre_slug:
        movies = movies.filter(genres__slug=genre_slug)

    rating = request.GET.get("rating", "")
    if rating:
        movies = movies.filter(rating=rating)

    language_slug = request.GET.get("language", "")
    if language_slug:
        movies = movies.filter(languages__slug=language_slug)

    award_slug = request.GET.get("award", "")
    if award_slug:
        movies = movies.filter(awards__slug=award_slug)

    min_stars = request.GET.get("min_stars", "")
    if min_stars:
        try:
            movies = movies.filter(star_rating__gte=int(min_stars))
        except ValueError:
            pass

    subtitle_slug = request.GET.get("subtitles", "")
    if subtitle_slug:
        movies = movies.filter(subtitles__slug=subtitle_slug)

    sort = request.GET.get("sort", "title")
    if sort == "year":
        movies = movies.order_by("year", "title")
    elif sort == "-year":
        movies = movies.order_by("-year", "title")
    elif sort == "-added":
        movies = movies.order_by("-added_at")
    else:
        movies = movies.order_by("title")

    active = {
        "q": query,
        "genre": genre_slug,
        "rating": rating,
        "language": language_slug,
        "subtitles": subtitle_slug,
        "award": award_slug,
        "min_stars": min_stars,
        "sort": sort,
    }
    filters_urlencode = request.GET.copy()
    filters_urlencode.pop("page", None)

    return render(
        request,
        "catalog/movie_list.html",
        {
            "movies": movies.distinct(),
            "genres": Genre.objects.all(),
            "languages": Language.objects.all(),
            "awards": Award.objects.all(),
            "ratings": Movie.Rating.choices,
            "active": active,
            "current_querystring": filters_urlencode.urlencode(),
        },
    )


def movie_detail(request, pk):
    movie = get_object_or_404(
        Movie.objects.prefetch_related("genres", "languages", "subtitles"), pk=pk
    )
    if not movie.trailer_url and settings.TMDB_API_KEY:
        ensure_trailer(movie, settings.TMDB_API_KEY)
    return render(request, "catalog/movie_detail.html", {"movie": movie})


class MovieEditView(UpdateView):
    """Public edit form: anyone (even logged out) can correct a movie."""

    model = Movie
    form_class = MovieForm
    template_name = "catalog/movie_edit.html"

    def get_success_url(self):
        return reverse("catalog:detail", args=[self.object.pk])
