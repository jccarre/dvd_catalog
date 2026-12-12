from django.test import TestCase
from django.urls import reverse

from catalog.models import Genre, Language, Movie


def make_movie(title="Test Movie", year=2000, rating=Movie.Rating.PG, **kwargs):
    return Movie.objects.create(title=title, year=year, rating=rating, **kwargs)


class MovieListModelTests(TestCase):
    def test_list_shows_movies(self):
        make_movie()
        response = self.client.get(reverse("catalog:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Test Movie")

    def test_filter_by_genre(self):
        action = Genre.objects.create(name="Action")
        drama = Genre.objects.create(name="Drama")
        movie = make_movie(title="Action Flick")
        movie.genres.add(action)
        other = make_movie(title="Drama Flick")
        other.genres.add(drama)

        response = self.client.get(reverse("catalog:list"), {"genre": "action"})
        self.assertContains(response, "Action Flick")
        self.assertNotContains(response, "Drama Flick")

    def test_filter_by_rating(self):
        make_movie(title="Family Film", rating=Movie.Rating.PG)
        make_movie(title="Adult Film", rating=Movie.Rating.R)

        response = self.client.get(reverse("catalog:list"), {"rating": Movie.Rating.PG})
        self.assertContains(response, "Family Film")
        self.assertNotContains(response, "Adult Film")

    def test_filter_by_language(self):
        french = Language.objects.create(name="French")
        movie = make_movie(title="Film Français")
        movie.languages.add(french)
        make_movie(title="English Film")

        response = self.client.get(reverse("catalog:list"), {"language": "french"})
        self.assertContains(response, "Film Français")
        self.assertNotContains(response, "English Film")

    def test_search_matches_title(self):
        make_movie(title="Blade Runner")
        make_movie(title="Jaws")

        response = self.client.get(reverse("catalog:list"), {"q": "blade"})
        self.assertContains(response, "Blade Runner")
        self.assertNotContains(response, "Jaws")

    def test_combined_filters_match_nothing(self):
        make_movie(title="Lonely Movie")
        response = self.client.get(
            reverse("catalog:list"), {"q": "Lonely", "rating": Movie.Rating.R}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No movie matches")


class MovieDetailModelTests(TestCase):
    def test_detail_page(self):
        movie = make_movie(title="Detail Film", year=1999)
        movie.genres.add(Genre.objects.create(name="Sci-Fi"))
        response = self.client.get(movie.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Detail Film")
        self.assertContains(response, "1999")
        self.assertContains(response, "Sci-Fi")
