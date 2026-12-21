import re

from django.core.validators import MaxValueValidator, MinLengthValidator
from django.db import models
from django.urls import reverse


def unique_slug(model, name, pk=None):
    """Slugify a name, adding a suffix if the slug already exists."""
    from django.utils.text import slugify

    base = slugify(name) or "tag"
    slug = base
    index = 2
    while model.objects.exclude(pk=pk).filter(slug=slug).exists():
        slug = f"{base}-{index}"
        index += 1
    return slug


class Genre(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=80, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(type(self), self.name, self.pk)
        super().save(*args, **kwargs)


class Award(models.Model):
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=120, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(type(self), self.name, self.pk)
        super().save(*args, **kwargs)


class Language(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=80, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(type(self), self.name, self.pk)
        super().save(*args, **kwargs)


class Movie(models.Model):
    class Rating(models.TextChoices):
        G = "G", "G"
        PG = "PG", "PG"
        PG13 = "PG-13", "PG-13"
        R = "R", "R"
        NC17 = "NC-17", "NC-17"
        TVMA = "TV-MA", "TV-MA"
        UNRATED = "NR", "Not rated"

    title = models.CharField(max_length=250)
    original_title = models.CharField(max_length=250, blank=True)
    year = models.PositiveIntegerField(null=True, blank=True)
    rating = models.CharField(
        max_length=8, choices=Rating.choices, blank=True, db_index=True
    )
    runtime = models.PositiveIntegerField(
        null=True, blank=True, help_text="Duration in minutes"
    )
    synopsis = models.TextField(blank=True)
    director = models.CharField(max_length=250, blank=True)
    genres = models.ManyToManyField(Genre, blank=True, related_name="movies")
    languages = models.ManyToManyField(
        Language, blank=True, related_name="spoken_in_movies"
    )
    awards = models.ManyToManyField(Award, blank=True, related_name="movies")
    star_rating = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Rating from 0 to 5 stars (filled from the IMDb rating on import)",
        validators=[MaxValueValidator(5)],
    )
    imdb_rating = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        help_text="Full IMDb rating, e.g. 7.3 for 7.3/10",
    )
    imdb_id = models.CharField(max_length=20, blank=True, help_text="e.g. tt2543164")
    title_fr = models.CharField(max_length=255, blank=True, help_text="French title")
    title_en = models.CharField(max_length=255, blank=True, help_text="English title")
    subtitles = models.ManyToManyField(
        Language, blank=True, related_name="subtitle_for_movies"
    )
    poster = models.ImageField(
        upload_to="posters/", blank=True, help_text="Photo of the DVD cover"
    )
    poster_url = models.URLField(blank=True)
    trailer_url = models.URLField(
        blank=True, help_text="YouTube URL of the trailer"
    )
    location = models.CharField(
        max_length=120, blank=True, help_text="Where the disc is stored"
    )
    barcode = models.CharField(
        max_length=40, blank=True, help_text="EAN/UPC printed on the case"
    )
    cote_etagere = models.CharField(
        max_length=6,
        blank=True,
        validators=[MinLengthValidator(3)],
        help_text="Shelf code (cote étagère), 3 to 6 characters",
    )
    source_url = models.URLField(
        blank=True,
        help_text="IMDb or TMDB page the data was imported from",
    )
    added_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title", "year"]

    def __str__(self):
        if self.year:
            return f"{self.title} ({self.year})"
        return self.title

    def get_absolute_url(self):
        return reverse("catalog:detail", args=[self.pk])

    @property
    def display_poster(self):
        return bool(self.poster or self.poster_url)

    @property
    def imdb_url(self):
        return f"https://www.imdb.com/title/{self.imdb_id}/" if self.imdb_id else ""

    @property
    def source_links(self):
        """[(label, url)] links to the online pages of the movie (IMDb, TMDB)."""
        links = []
        if self.imdb_id:
            links.append(("IMDb", f"https://www.imdb.com/title/{self.imdb_id}/"))
        if self.source_url and "imdb.com" not in self.source_url:
            if "themoviedb.org" in self.source_url:
                label = "TMDB"
            else:
                label = "Online page"
            links.append((label, self.source_url))
        return links

    @property
    def youtube_video_id(self):
        if not self.trailer_url:
            return None
        match = re.search(r"(?:youtu\.be/|[?&]v=|/embed/)([\w-]{11})", self.trailer_url)
        return match.group(1) if match else None

    @property
    def youtube_embed_url(self):
        video_id = self.youtube_video_id
        return f"https://www.youtube.com/embed/{video_id}" if video_id else None

    @property
    def youtube_search_url(self):
        from urllib.parse import quote

        query = quote(f"{self.title} {self.year or ''} bande annonce official trailer")
        return f"https://www.youtube.com/results?search_query={query}"
