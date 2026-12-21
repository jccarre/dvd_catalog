import csv
import os

from django.test import TestCase
from django.urls import reverse

from catalog.models import Award, Genre, Language, Movie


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


class MetadataParsingTests(TestCase):
    def test_map_rating(self):
        from catalog.metadata import map_rating

        self.assertEqual(map_rating("PG-13"), "PG-13")
        self.assertEqual(map_rating("tv-ma"), "TV-MA")
        self.assertEqual(map_rating("N/A"), "NR")
        self.assertEqual(map_rating("Approved"), "NR")
        self.assertEqual(map_rating(""), "NR")

    def test_parse_runtime(self):
        from catalog.metadata import parse_runtime

        self.assertEqual(parse_runtime("136 min"), 136)
        self.assertIsNone(parse_runtime("N/A"))
        self.assertIsNone(parse_runtime(""))

    def test_normalize_omdb(self):
        from catalog.metadata import OmdbProvider

        data = OmdbProvider.normalize(
            {
                "Title": "Mad Max: Fury Road",
                "Year": "2015",
                "Rated": "R",
                "Runtime": "120 min",
                "Director": "George Miller",
                "Plot": "A chase movie.",
                "Genre": "Action, Adventure, Sci-Fi",
                "Language": "English, French",
                "Poster": "https://example.com/poster.jpg",
                "Response": "True",
            }
        )
        self.assertEqual(data["title"], "Mad Max: Fury Road")
        self.assertEqual(data["year"], 2015)
        self.assertEqual(data["rating"], "R")
        self.assertEqual(data["runtime"], 120)
        self.assertEqual(data["genres"], ["Action", "Adventure", "Sci-Fi"])
        self.assertEqual(data["languages"], ["English", "French"])

    def test_provider_search_builds_url_and_parses(self):
        from catalog.metadata import OmdbProvider

        captured = {}

        def fake_fetcher(url, timeout):
            captured["url"] = url
            return (
                b'{"Response":"True","Title":"Spirited Away","Year":"2001",'
                b'"Rated":"PG","Runtime":"125 min","Genre":"Animation, Fantasy",'
                b'"Language":"Japanese","Director":"Hayao Miyazaki","Plot":"Chihiro.",'
                b'"Poster":"https://example.com/p.jpg"}'
            )

        provider = OmdbProvider("testkey", fetcher=fake_fetcher)
        result = provider.search("Spirited Away", year=2001)
        self.assertIn("apikey=testkey", captured["url"])
        self.assertIn("y=2001", captured["url"])
        self.assertIn("type=movie", captured["url"])
        self.assertEqual(result["title"], "Spirited Away")
        self.assertEqual(result["languages"], ["Japanese"])

    def test_provider_search_no_match(self):
        from catalog.metadata import OmdbProvider

        provider = OmdbProvider("testkey", fetcher=lambda url, timeout: b'{"Response":"False"}')
        self.assertIsNone(provider.search("Unknown Movie"))


class CandidateExtractionTests(TestCase):
    def test_extract_candidates_filters_noise(self):
        from catalog.management.commands.import_photos import extract_candidates

        ocr_text = "\n".join(
            [
                "",
                "MAD MAX FURY ROAD",
                "DVD VIDEO",
                "2-DISC SPECIAL EDITION",
                "WIDESCREEN 2.40:1",
                "",
            ]
        )
        candidates = extract_candidates(ocr_text)
        self.assertIn("MAD MAX FURY ROAD", candidates)
        self.assertFalse(any("DVD" in c.upper() for c in candidates))
        self.assertFalse(any("EDITION" in c.upper() for c in candidates))

    def test_title_from_filename_with_year(self):
        from pathlib import Path

        from catalog.management.commands.import_photos import title_from_filename

        title, year = title_from_filename(Path("/photos/mad_max_fury_road_2015.jpg"))
        self.assertEqual((title, year), ("mad max fury road", 2015))

    def test_title_from_filename_plain(self):
        from pathlib import Path

        from catalog.management.commands.import_photos import title_from_filename

        title, year = title_from_filename(Path("/photos/01_Amelie.jpg"))
        self.assertEqual((title, year), ("Amelie", None))


class ImportPhotosCommandTests(TestCase):
    def _fake_provider_response(self):
        return (
            b'{"Response":"True","Title":"Test Movie","Year":"2001","Rated":"PG",'
            b'"Runtime":"100 min","Genre":"Drama","Language":"French",'
            b'"Director":"Someone","Plot":"A plot.","Poster":""}'
        )

    def test_import_from_filename_without_ocr(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_photos as import_photos_module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        def fake_fetcher(url, timeout):
            return self._fake_provider_response()

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "test_movie_2001.jpg").touch()

            with patch.object(
                import_photos_module,
                "OmdbProvider",
                lambda api_key: OmdbProvider(api_key, fetcher=fake_fetcher),
            ):
                call_command(
                    "import_photos", tmp, api_key="testkey", yes=True, no_poster=True
                )

        movie = Movie.objects.get(title="Test Movie")
        self.assertEqual(movie.year, 2001)
        self.assertEqual(movie.rating, "PG")
        self.assertEqual(movie.genres.first().name, "Drama")
        self.assertEqual(movie.languages.first().name, "French")

    def test_dry_run_saves_nothing(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_photos as import_photos_module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        def fake_fetcher(url, timeout):
            return self._fake_provider_response()

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "test_movie_2001.jpg").touch()

            with patch.object(
                import_photos_module,
                "OmdbProvider",
                lambda api_key: OmdbProvider(api_key, fetcher=fake_fetcher),
            ):
                call_command(
                    "import_photos",
                    tmp,
                    api_key="testkey",
                    yes=True,
                    no_poster=True,
                    dry_run=True,
                )
        self.assertEqual(Movie.objects.count(), 0)


class MultiPassOcrTests(TestCase):
    def test_merge_candidates_dedupes_and_caps(self):
        from catalog.management.commands.import_photos import merge_candidates

        merged = merge_candidates(
            [
                ["Mad Max", "Fury Road"],
                ["Fury Road", "Warner Bros"],
                ["Mad Max Fury Road"],
            ]
        )
        self.assertEqual(
            merged, ["Mad Max Fury Road", "Warner Bros", "Fury Road", "Mad Max"]
        )

    def test_merge_candidates_ranks_multi_word_first(self):
        from catalog.management.commands.import_photos import merge_candidates

        merged = merge_candidates([["Caw", "The Woodsman 2004"]])
        self.assertEqual(merged[0], "The Woodsman 2004")

    def test_merge_candidates_cap_at_five(self):
        from catalog.management.commands.import_photos import merge_candidates

        merged = merge_candidates([["a", "b", "c"], ["d", "e", "f"]])
        self.assertEqual(len(merged), 5)

    def test_preprocess_image_returns_variants(self):
        import io
        import tempfile
        from pathlib import Path

        from PIL import Image

        from catalog.management.commands.import_photos import preprocess_image

        image = Image.new("RGB", (500, 750), color=(30, 30, 60))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cover.jpg"
            image.save(path)
            variants = preprocess_image(path)
        self.assertEqual(len(variants), 5)
        self.assertGreaterEqual(variants[0].width, 1000)
        self.assertEqual(variants[2].size, (variants[0].height, variants[0].width))
        self.assertEqual(variants[3].size, (variants[0].height, variants[0].width))
        self.assertEqual(variants[4].size, (variants[0].width, variants[0].height))


class BarcodeTests(TestCase):
    def test_valid_codes_filters_formats_and_dupes(self):
        from catalog.barcodes import valid_codes

        results = [
            ("3606316274217", "EAN13"),
            ("3606316274217", "EAN13"),
            ("3606316274", "EAN8"),
            ("QR-CONTENT", "QRCode"),
            ("00732195", "UPCA"),
        ]
        self.assertEqual(
            valid_codes(results), ["3606316274217", "3606316274", "00732195"]
        )


class ProductTitleTests(TestCase):
    def test_clean_product_title(self):
        from catalog.metadata import clean_product_title

        self.assertEqual(clean_product_title("Mad Max: Fury Road (DVD)"), "Mad Max: Fury Road")
        self.assertEqual(clean_product_title("THE MATRIX - DVD"), "THE MATRIX")
        self.assertEqual(
            clean_product_title("Amélie (2001) (Édition Collector, 2 DVD)"), "Amélie"
        )
        self.assertEqual(
            clean_product_title("Star Wars: Episode IV - A New Hope (Blu-ray)"),
            "Star Wars: Episode IV - A New Hope",
        )
        self.assertEqual(clean_product_title(""), "")

    def test_upcitemdb_lookup(self):
        from catalog.metadata import UpcItemDbProvider

        captured = {}

        def fake_fetcher(url, timeout):
            captured["url"] = url
            return (
                b'{"code":"OK","total":1,"items":[{"title":"Mad Max: Fury Road (DVD)",'
                b'"brand":"Warner Home Video","category":"DVD Movies"}]}'
            )

        provider = UpcItemDbProvider(fetcher=fake_fetcher)
        result = provider.lookup("9321337118469")
        self.assertIn("upc=9321337118469", captured["url"])
        self.assertEqual(result["title"], "Mad Max: Fury Road")
        self.assertEqual(result["barcode"], "9321337118469")

    def test_upcitemdb_lookup_no_items(self):
        from catalog.metadata import UpcItemDbProvider

        provider = UpcItemDbProvider(fetcher=lambda url, timeout: b'{"code":"OK","total":0}')
        self.assertIsNone(provider.lookup("0000000000000"))


class ImportBarcodesCommandTests(TestCase):
    def _fake_omdb_response(self):
        return (
            b'{"Response":"True","Title":"Test Movie","Year":"2001","Rated":"PG",'
            b'"Runtime":"100 min","Genre":"Drama","Language":"French",'
            b'"Director":"Someone","Plot":"A plot.","Poster":""}'
        )

    def _fake_upc_response(self):
        return (
            b'{"code":"OK","total":1,"items":[{"title":"Test Movie (DVD)",'
            b'"brand":"Studio","category":"DVD"}]}'
        )

    def test_import_from_codes(self):
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_barcodes as module
        from catalog.metadata import OmdbProvider, UpcItemDbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return self._fake_omdb_response()

        def upc_fetcher(url, timeout):
            return self._fake_upc_response()

        with patch.object(
            module, "OmdbProvider", lambda key: OmdbProvider(key, fetcher=omdb_fetcher)
        ), patch.object(
            module, "UpcItemDbProvider", lambda: UpcItemDbProvider(fetcher=upc_fetcher)
        ):
            call_command(
                "import_barcodes",
                codes=["3606316274217"],
                api_key="testkey",
                yes=True,
                no_poster=True,
            )

        movie = Movie.objects.get(title="Test Movie")
        self.assertEqual(movie.barcode, "3606316274217")
        self.assertEqual(movie.rating, "PG")

    def test_dry_run_saves_nothing(self):
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_barcodes as module
        from catalog.metadata import OmdbProvider, UpcItemDbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return self._fake_omdb_response()

        def upc_fetcher(url, timeout):
            return self._fake_upc_response()

        with patch.object(
            module, "OmdbProvider", lambda key: OmdbProvider(key, fetcher=omdb_fetcher)
        ), patch.object(
            module, "UpcItemDbProvider", lambda: UpcItemDbProvider(fetcher=upc_fetcher)
        ):
            call_command(
                "import_barcodes",
                codes=["3606316274217"],
                api_key="testkey",
                yes=True,
                no_poster=True,
                dry_run=True,
            )
        self.assertEqual(Movie.objects.count(), 0)


class BarcodeDecodingTests(TestCase):
    def test_decode_generated_ean13(self):
        import tempfile
        from pathlib import Path

        import zxingcpp

        from catalog.barcodes import decode_barcodes

        image = zxingcpp.write_barcode(zxingcpp.BarcodeFormat.EAN13, "5053083049218")
        width, height = image.shape[1], image.shape[0]
        from PIL import Image as PILImage

        pil_image = PILImage.frombytes("L", (width, height), bytes(image))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ean13.png"
            pil_image.save(path)
            self.assertEqual(decode_barcodes(path), ["5053083049218"])


class ResellerJunkTests(TestCase):
    def test_cut_reseller_junk(self):
        from catalog.metadata import cut_reseller_junk

        self.assertEqual(
            cut_reseller_junk("Ex Machina Dvd Value Guaranteed From Ebay's Biggest Seller"),
            "Ex Machina Dvd ",
        )
        self.assertEqual(cut_reseller_junk("Clean Title (DVD)"), "Clean Title (DVD)")
        self.assertEqual(cut_reseller_junk(""), "")


class TrailerTests(TestCase):
    def test_youtube_embed_url(self):
        movie = make_movie(title="Trailer Film", year=2001)
        movie.trailer_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        self.assertEqual(
            movie.youtube_embed_url, "https://www.youtube.com/embed/dQw4w9WgXcQ"
        )
        movie.trailer_url = "https://youtu.be/dQw4w9WgXcQ"
        self.assertEqual(
            movie.youtube_embed_url, "https://www.youtube.com/embed/dQw4w9WgXcQ"
        )
        movie.trailer_url = "https://vimeo.com/12345"
        self.assertIsNone(movie.youtube_embed_url)

    def test_detail_embeds_youtube(self):
        movie = make_movie(title="Embed Film", year=2001)
        movie.trailer_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        movie.save()
        response = self.client.get(movie.get_absolute_url())
        self.assertContains(response, 'data-video-id="dQw4w9WgXcQ"')
        self.assertContains(response, "iframe_api")

    def test_youtube_video_id(self):
        movie = make_movie(title="Id Film", year=2001)
        movie.trailer_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        self.assertEqual(movie.youtube_video_id, "dQw4w9WgXcQ")
        movie.trailer_url = "https://vimeo.com/12345"
        self.assertIsNone(movie.youtube_video_id)

    def test_detail_falls_back_to_search_link(self):
        movie = make_movie(title="No Trailer Film", year=2001)
        response = self.client.get(movie.get_absolute_url())
        self.assertContains(response, "youtube.com/results?search_query=")

    def test_tmdb_trailer_lookup(self):
        from catalog.metadata import TmdbProvider

        calls = []

        def fetcher(url, timeout):
            calls.append(url)
            if "/search/movie" in url:
                return b'{"results":[{"id":42}]}'
            return b'{"results":[{"site":"YouTube","type":"Trailer","key":"abcDEF12345"}]}'

        provider = TmdbProvider("tmdbkey", fetcher=fetcher)
        url = provider.trailer("Test Movie", year=2001)
        self.assertEqual(url, "https://www.youtube.com/watch?v=abcDEF12345")
        self.assertIn("query=Test+Movie", calls[0])
        self.assertIn("year=2001", calls[0])
        self.assertIn("api_key=tmdbkey", calls[0])
        self.assertIn("/movie/42/videos", calls[1])

    def test_tmdb_trailer_no_result(self):
        from catalog.metadata import TmdbProvider

        provider = TmdbProvider("tmdbkey", fetcher=lambda url, timeout: b'{"results":[]}')
        self.assertIsNone(provider.trailer("Unknown"))

    def test_attach_trailer(self):
        from catalog.imports import attach_trailer
        from catalog.metadata import TmdbProvider

        def fetcher(url, timeout):
            if "/search/movie" in url:
                return b'{"results":[{"id":7}]}'
            return b'{"results":[{"site":"YouTube","type":"Trailer","key":"xyz12345678"}]}'

        data = {"title": "Test Movie", "year": 2001}
        attach_trailer(data, TmdbProvider("k", fetcher=fetcher))
        self.assertEqual(data["trailer_url"], "https://www.youtube.com/watch?v=xyz12345678")


class BarcodeOcrFallbackTests(TestCase):
    def test_ean_miss_falls_back_to_ocr(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_barcodes as module
        from catalog.metadata import OmdbProvider, UpcItemDbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return (
                b'{"Response":"True","Title":"Test Movie","Year":"2001","Rated":"PG",'
                b'"Runtime":"100 min","Genre":"Drama","Language":"French",'
                b'"Director":"Someone","Plot":"A plot.","Poster":""}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "back1.jpg").touch()

            with patch.object(
                module, "decode_barcodes", lambda p: ["3333297867719"]
            ), patch.object(
                module,
                "UpcItemDbProvider",
                lambda: UpcItemDbProvider(
                    fetcher=lambda url, timeout: b'{"code":"OK","total":0}'
                ),
            ), patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ), patch(
                "catalog.management.commands.import_photos.ocr_candidates",
                lambda p: ["Test Movie"],
            ):
                call_command(
                    "import_barcodes", tmp, api_key="testkey", yes=True, no_poster=True
                )

        movie = Movie.objects.get(title="Test Movie")
        self.assertEqual(movie.barcode, "3333297867719")


class LoggingRegressionTests(TestCase):
    def test_save_movie_survives_poster_download_failure(self):
        import io
        import sys
        from unittest.mock import patch

        from django.core.management.base import OutputWrapper

        from catalog import imports as imports_module
        from catalog.imports import CommandLogger
        from catalog.models import Movie

        data = {
            "title": "Poster Fail Film",
            "year": 2001,
            "rating": "PG",
            "runtime": 90,
            "director": "Dir",
            "synopsis": "Plot",
            "genres": ["Drama"],
            "languages": ["French"],
            "poster_url": "https://example.com/p.jpg",
        }
        with patch.object(
            imports_module, "download_poster", side_effect=RuntimeError("boom")
        ):
            movie, created = imports_module.save_movie(
                data, download=True, log=CommandLogger(OutputWrapper(io.StringIO()))
            )
        self.assertTrue(created)
        self.assertEqual(Movie.objects.get(title="Poster Fail Film").rating, "PG")
        del sys

    def test_command_logger_with_plain_stdout(self):
        import io

        from catalog.imports import CommandLogger

        log = CommandLogger(io.StringIO())
        log.write("plain")
        log.warning("warn")
        log.error("err")

    def test_auto_accept_skips_risky_short_candidates(self):
        from catalog.imports import search_candidates

        queried = []

        class FakeProvider:
            def search(self, title, year=None, timeout=15):
                queried.append(title)
                return {
                    "title": title.title(),
                    "year": 2020,
                    "rating": "NR",
                    "runtime": None,
                    "director": "",
                    "synopsis": "",
                    "genres": ["Horror"],
                    "languages": ["English"],
                    "poster_url": "",
                }

        found = search_candidates(
            FakeProvider(), ["Caw", "The Woodsman"], auto_accept=True
        )
        self.assertNotIn("Caw", queried)
        self.assertEqual(found["title"], "The Woodsman")


class EnsureTrailerTests(TestCase):
    def test_ensure_trailer_fetches_and_persists(self):
        from unittest.mock import patch

        from catalog.imports import ensure_trailer
        from catalog.metadata import TmdbProvider
        from catalog.models import Movie

        def fetcher(url, timeout):
            if "/search/movie" in url:
                return b'{"results":[{"id":7}]}'
            return b'{"results":[{"site":"YouTube","type":"Trailer","key":"load1234567"}]}'

        movie = make_movie(title="Lazy Trailer Film", year=2001)
        with patch(
            "catalog.metadata.TmdbProvider",
            lambda key: TmdbProvider(key, fetcher=fetcher),
        ):
            embed = ensure_trailer(movie, "tmdbkey")

        self.assertEqual(embed, "https://www.youtube.com/embed/load1234567")
        movie.refresh_from_db()
        self.assertEqual(movie.trailer_url, "https://www.youtube.com/watch?v=load1234567")

    def test_ensure_trailer_no_result_keeps_fallback(self):
        from unittest.mock import patch

        from catalog.imports import ensure_trailer
        from catalog.metadata import TmdbProvider

        movie = make_movie(title="No Trailer Anywhere", year=2001)
        with patch(
            "catalog.metadata.TmdbProvider",
            lambda key: TmdbProvider(
                key, fetcher=lambda url, timeout: b'{"results":[]}'
            ),
        ):
            embed = ensure_trailer(movie, "tmdbkey")
        self.assertIsNone(embed)
        movie.refresh_from_db()
        self.assertEqual(movie.trailer_url, "")

    def test_ensure_trailer_already_set_is_noop(self):
        from catalog.imports import ensure_trailer

        movie = make_movie(title="Has Trailer", year=2001)
        movie.trailer_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        movie.save()
        embed = ensure_trailer(movie, "should-not-be-used")
        self.assertEqual(embed, "https://www.youtube.com/embed/dQw4w9WgXcQ")

    def test_detail_view_fetches_trailer_when_key_configured(self):
        from unittest.mock import patch

        from catalog.imports import ensure_trailer as ensure
        from catalog.models import Movie

        movie = make_movie(title="View Fetch Film", year=2001)
        with patch(
            "catalog.views.ensure_trailer",
            wraps=ensure,
        ) as spy, patch("catalog.views.settings") as fake_settings:
            fake_settings.TMDB_API_KEY = "tmdbkey"
            self.client.get(movie.get_absolute_url())
        self.assertTrue(spy.called)
        del Movie


class AwardAndRatingTests(TestCase):
    def test_filter_by_award(self):
        palme = Award.objects.create(name="Palme d'Or")
        oscar = Award.objects.create(name="Oscar")
        winner = make_movie(title="Palme Winner", year=2001)
        winner.awards.add(palme)
        other = make_movie(title="Oscar Winner", year=2002)
        other.awards.add(oscar)

        response = self.client.get(reverse("catalog:list"), {"award": "palme-dor"})
        self.assertContains(response, "Palme Winner")
        self.assertNotContains(response, "Oscar Winner")

    def test_filter_by_min_stars(self):
        make_movie(title="Five Stars Film", star_rating=5)
        make_movie(title="Two Stars Film", star_rating=2)

        response = self.client.get(reverse("catalog:list"), {"min_stars": "4"})
        self.assertContains(response, "Five Stars Film")
        self.assertNotContains(response, "Two Stars Film")

    def test_stars_shown_on_list_and_detail(self):
        movie = make_movie(title="Rated Film", year=2001, star_rating=4)
        response = self.client.get(reverse("catalog:list"))
        self.assertContains(response, "★★★★☆")
        response = self.client.get(movie.get_absolute_url())
        self.assertContains(response, "★★★★☆")

    def test_star_display_filter(self):
        from catalog.templatetags.catalog_extras import star_display

        self.assertEqual(star_display(5), "★★★★★")
        self.assertEqual(star_display(3), "★★★☆☆")
        self.assertEqual(star_display(0), "☆☆☆☆☆")
        self.assertEqual(star_display(None), "")
        self.assertEqual(star_display(9), "★★★★★")

    def test_award_max_value_validation(self):
        from django.core.exceptions import ValidationError
        from django.db import models as dj_models

        field = Movie._meta.get_field("star_rating")
        with self.assertRaises(ValidationError):
            field.clean(6, None)
        field.clean(5, None)
        del dj_models


class AwardsParsingTests(TestCase):
    def test_extract_awards(self):
        from catalog.metadata import extract_awards

        text = "Won 4 Oscars. Another 40 wins & 80 nominations."
        self.assertEqual(extract_awards(text), ["Oscar"])
        text = "Nominated for 1 Palme d'Or. 3 wins."
        self.assertEqual(extract_awards(text), ["Palme d'Or"])
        self.assertEqual(extract_awards(""), [])
        self.assertEqual(extract_awards("No awards here."), [])

    def test_save_movie_sets_awards(self):
        from catalog.imports import save_movie

        data = {
            "title": "Award Film",
            "year": 2001,
            "rating": "PG",
            "runtime": 100,
            "director": "D",
            "synopsis": "S",
            "genres": ["Drama"],
            "languages": ["French"],
            "awards": ["César", "Oscar"],
            "poster_url": "",
        }
        movie, created = save_movie(data, download=False)
        self.assertTrue(created)
        self.assertEqual(
            set(movie.awards.values_list("name", flat=True)), {"César", "Oscar"}
        )


class ImportCsvEnrichTests(TestCase):
    def _write_csv(self, path, content):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def test_title_and_year_only_enriched_from_omdb(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Award, Genre, Movie

        def omdb_fetcher(url, timeout):
            return (
                b'{"Response":"True","Title":"Enriched Movie","Year":"2001",'
                b'"Rated":"PG","Runtime":"105 min","Genre":"Drama,Crime",'
                b'"Language":"French","Director":"Enrich Director",'
                b'"Plot":"A rich plot.","Awards":"Won 1 Oscar.","Poster":""}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = self._write_csv(
                os.path.join(tmp, "movies.csv"), "title,year\nEnriched Movie,2001\n"
            )
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command("import_csv", csv_path, enrich=True, api_key="testkey")

        movie = Movie.objects.get(title="Enriched Movie")
        self.assertEqual(movie.year, 2001)
        self.assertEqual(movie.director, "Enrich Director")
        self.assertEqual(movie.runtime, 105)
        self.assertEqual(movie.rating, "PG")
        self.assertIn("Drama", movie.genres.values_list("name", flat=True))
        self.assertIn("Oscar", movie.awards.values_list("name", flat=True))

    def test_csv_values_are_never_overwritten(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return (
                b'{"Response":"True","Title":"Enriched Movie","Year":"2001",'
                b'"Rated":"R","Runtime":"200 min","Genre":"Action",'
                b'"Language":"English","Director":"Wrong Director",'
                b'"Plot":"Wrong plot.","Poster":""}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = self._write_csv(
                os.path.join(tmp, "movies.csv"),
                "title,year,director\nEnriched Movie,2001,Right Director\n",
            )
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command("import_csv", csv_path, enrich=True, api_key="testkey")

        movie = Movie.objects.get(title="Enriched Movie")
        self.assertEqual(movie.director, "Right Director")

    def test_enrich_requires_api_key(self):
        import os
        import tempfile
        from unittest.mock import patch

        from django.core.management import CommandError, call_command

        from catalog.management.commands import import_csv as module

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = self._write_csv(
                os.path.join(tmp, "movies.csv"), "title,year\nSome Movie,2001\n"
            )
            with patch.dict(os.environ, {"OMDB_API_KEY": ""}):
                with self.assertRaises(CommandError):
                    call_command("import_csv", csv_path, enrich=True)


class OmdbIdLookupTests(TestCase):
    def test_by_id_queries_the_i_endpoint(self):
        from catalog.metadata import OmdbProvider

        captured = {}

        def fake_fetcher(url, timeout):
            captured["url"] = url
            return (
                b'{"Response":"True","Title":"Arrival","Year":"2016","Rated":"PG-13",'
                b'"Runtime":"116 min","Genre":"Drama,Mystery","Language":"English",'
                b'"Director":"Denis Villeneuve","Plot":"A linguist.","Poster":"p.jpg",'
                b'"imdbID":"tt2543164"}'
            )

        provider = OmdbProvider("testkey", fetcher=fake_fetcher)
        result = provider.by_id("tt2543164")
        self.assertIn("i=tt2543164", captured["url"])
        self.assertEqual(result["title"], "Arrival")
        self.assertEqual(result["director"], "Denis Villeneuve")

    def test_search_falls_back_to_the_s_endpoint(self):
        from catalog.metadata import OmdbProvider

        def fake_fetcher(url, timeout):
            if "s=" in url:
                return (
                    b'{"Response":"True","Search":[{"Title":"Les Mis\\u00e9rables",'
                    b'"Year":"2019","imdbID":"tt10199590"}]}'
                )
            if "i=" in url:
                return (
                    b'{"Response":"True","Title":"Les Mis\u00e9rables","Year":"2019",'
                    b'"Rated":"R","Runtime":"103 min","Genre":"Drama","Language":"French",'
                    b'"Director":"Ladj Ly","Plot":"A plot.","Poster":"p.jpg"}'
                )
            return b'{"Response":"False","Error":"Movie not found!"}'

        provider = OmdbProvider("testkey", fetcher=fake_fetcher)
        result = provider.search("LES MISERABLES")
        self.assertEqual(result["title"], "Les Misérables")
        self.assertEqual(result["year"], 2019)

    def test_search_returns_none_when_both_endpoints_miss(self):
        from catalog.metadata import OmdbProvider

        provider = OmdbProvider(
            "testkey", fetcher=lambda url, timeout: b'{"Response":"False"}'
        )
        self.assertIsNone(provider.search("Unknown Movie"))


class MovieUrlTests(TestCase):
    def test_imdb_url(self):
        from catalog.metadata import movie_id_from_url

        self.assertEqual(
            movie_id_from_url("https://www.imdb.com/title/tt2543164/?ref_=fn_tt_tt"),
            ("imdb", "tt2543164"),
        )

    def test_localized_imdb_urls(self):
        from catalog.metadata import movie_id_from_url

        self.assertEqual(
            movie_id_from_url("https://www.imdb.com/fr/title/tt6340604/"),
            ("imdb", "tt6340604"),
        )
        self.assertEqual(
            movie_id_from_url("https://www.imdb.com/de-de/title/tt0133093/?ref_=nv_sr_1"),
            ("imdb", "tt0133093"),
        )

    def test_tmdb_url(self):
        from catalog.metadata import movie_id_from_url

        self.assertEqual(
            movie_id_from_url("https://www.themoviedb.org/movie/329865-arrival"),
            ("tmdb", "329865"),
        )

    def test_bare_imdb_id(self):
        from catalog.metadata import movie_id_from_url

        self.assertEqual(movie_id_from_url("tt0133093"), ("imdb", "tt0133093"))

    def test_other_urls_return_none(self):
        from catalog.metadata import movie_id_from_url

        self.assertIsNone(movie_id_from_url("https://en.wikipedia.org/wiki/Arrival"))
        self.assertIsNone(movie_id_from_url(""))


class TmdbDetailsTests(TestCase):
    def test_details_normalizes_tmdb_movie(self):
        from catalog.metadata import TmdbProvider

        def fake_fetcher(url, timeout):
            if "/videos" in url:
                return (
                    b'{"results":[{"site":"YouTube","type":"Trailer","key":"abc123",'
                    b'"name":"Trailer"}]}'
                )
            return (
                b'{"title":"Arrival","original_title":"Arrival",'
                b'"release_date":"2016-11-09","runtime":116,'
                b'"overview":"Un linguiste.","genres":[{"name":"Drama"}],'
                b'"spoken_languages":[{"english_name":"English"}],'
                b'"poster_path":"/x.jpg",'
                b'"credits":{"crew":[{"job":"Director","name":"Denis Villeneuve"}]}}'
            )

        provider = TmdbProvider("testkey", fetcher=fake_fetcher)
        found = provider.details("329865")
        self.assertEqual(found["title"], "Arrival")
        self.assertEqual(found["year"], 2016)
        self.assertEqual(found["director"], "Denis Villeneuve")
        self.assertEqual(found["runtime"], 116)
        self.assertEqual(found["genres"], ["Drama"])
        self.assertEqual(found["languages"], ["English"])
        self.assertEqual(
            found["poster_url"], "https://image.tmdb.org/t/p/w500/x.jpg"
        )
        self.assertEqual(found["trailer_url"], "https://www.youtube.com/watch?v=abc123")


class ImportCsvUrlTests(TestCase):
    def _write_csv(self, path, content):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def test_movie_url_imports_by_imdb_id(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        requested = []

        def omdb_fetcher(url, timeout):
            if "i=tt2543164" in url:
                requested.append("tt2543164")
                return (
                    b'{"Response":"True","Title":"Arrival","Year":"2016",'
                    b'"Rated":"PG-13","Runtime":"116 min","Genre":"Drama,Mystery",'
                    b'"Language":"English","Director":"Denis Villeneuve",'
                    b'"Plot":"A linguist.","Poster":"p.jpg"}'
                )
            requested.append("title-search")
            return b'{"Response":"False"}'

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = self._write_csv(
                os.path.join(tmp, "movies.csv"),
                "title,movie_url\nArrival,https://www.imdb.com/title/tt2543164/\n",
            )
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command("import_csv", csv_path, enrich=True, api_key="testkey")

        self.assertEqual(requested, ["tt2543164"])
        movie = Movie.objects.get(title="Arrival")
        self.assertEqual(movie.year, 2016)
        self.assertEqual(movie.director, "Denis Villeneuve")

    def test_movie_url_fills_year_when_missing(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return (
                b'{"Response":"True","Title":"Arrival","Year":"2016",'
                b'"Rated":"PG-13","Runtime":"116 min","Genre":"Drama",'
                b'"Language":"English","Director":"Denis Villeneuve",'
                b'"Plot":"A linguist.","Poster":"p.jpg"}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = self._write_csv(
                os.path.join(tmp, "movies.csv"),
                "title,movie_url\nArrival,tt2543164\n",
            )
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command("import_csv", csv_path, enrich=True, api_key="testkey")

        movie = Movie.objects.get(title="Arrival")
        self.assertEqual(movie.year, 2016)


class ImdbRatingTests(TestCase):
    def test_parse_imdb_rating(self):
        from catalog.metadata import parse_imdb_rating

        self.assertEqual(parse_imdb_rating("8.1"), 8.1)
        self.assertEqual(parse_imdb_rating("8.1/10"), 8.1)
        self.assertIsNone(parse_imdb_rating("N/A"))
        self.assertIsNone(parse_imdb_rating(None))

    def test_stars_from_imdb(self):
        from catalog.metadata import stars_from_imdb

        self.assertEqual(stars_from_imdb(8.1), 4)
        self.assertEqual(stars_from_imdb(9.3), 5)
        self.assertEqual(stars_from_imdb(6.4), 3)
        self.assertIsNone(stars_from_imdb(None))

    def test_normalize_exposes_imdb_rating(self):
        from catalog.metadata import OmdbProvider

        data = {
            "Response": "True",
            "Title": "Arrival",
            "Year": "2016",
            "Rated": "PG-13",
            "imdbRating": "7.9",
            "Ratings": [
                {"Source": "Internet Movie Database", "Value": "7.9/10"},
                {"Source": "Rotten Tomatoes", "Value": "94%"},
            ],
        }
        found = OmdbProvider.normalize(data)
        self.assertEqual(found["imdb_rating"], 7.9)

    def test_normalize_falls_back_to_ratings_list(self):
        from catalog.metadata import OmdbProvider

        data = {
            "Response": "True",
            "Title": "Arrival",
            "imdbRating": "N/A",
            "Ratings": [{"Source": "Internet Movie Database", "Value": "7.9/10"}],
        }
        self.assertEqual(OmdbProvider.normalize(data)["imdb_rating"], 7.9)

    def test_save_movie_sets_star_rating_from_imdb(self):
        from catalog.imports import save_movie

        save_movie(
            {
                "title": "Rated Movie",
                "year": 2016,
                "rating": "PG-13",
                "runtime": 116,
                "director": "D.",
                "synopsis": "S.",
                "genres": [],
                "languages": [],
                "poster_url": "",
                "imdb_rating": 7.9,
            },
            download=False,
        )
        movie = Movie.objects.get(title="Rated Movie")
        self.assertEqual(movie.star_rating, 4)


class ImportCsvStarRatingTests(TestCase):
    def _write_csv(self, path, content):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def test_url_only_row_creates_movie_with_fetched_title(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return (
                b'{"Response":"True","Title":"Arrival","Year":"2016","Rated":"PG-13",'
                b'"Runtime":"116 min","Genre":"Drama,Mystery","Language":"English",'
                b'"Director":"Denis Villeneuve","Plot":"A linguist.","Poster":"p.jpg",'
                b'"imdbRating":"7.9"}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = self._write_csv(
                os.path.join(tmp, "movies.csv"),
                "movie_url\nhttps://www.imdb.com/title/tt2543164/\n",
            )
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command("import_csv", csv_path, api_key="testkey")

        movie = Movie.objects.get(title="Arrival")
        self.assertEqual(movie.year, 2016)
        self.assertEqual(movie.director, "Denis Villeneuve")
        self.assertEqual(movie.star_rating, 4)

    def test_star_rating_filled_from_omdb_but_not_overwritten(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return (
                b'{"Response":"True","Title":"Arrival","Year":"2016","Rated":"PG-13",'
                b'"Runtime":"116 min","Genre":"Drama","Language":"English",'
                b'"Director":"Denis Villeneuve","Plot":"A linguist.","Poster":"p.jpg",'
                b'"imdbRating":"7.9"}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = self._write_csv(
                os.path.join(tmp, "movies.csv"),
                "title,star_rating\nArrival,5\n",
            )
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command("import_csv", csv_path, enrich=True, api_key="testkey")

            movie = Movie.objects.get(title="Arrival")
            self.assertEqual(movie.star_rating, 5)  # CSV value wins

            csv_path = self._write_csv(
                os.path.join(tmp, "movies2.csv"),
                "title\nArrival Two\n",
            )
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command("import_csv", csv_path, enrich=True, api_key="testkey")

            movie = Movie.objects.get(title="Arrival Two")
            self.assertEqual(movie.star_rating, 4)  # filled from the IMDb rating


class FillTrailersCommandTests(TestCase):
    def _make_movies(self):
        return [
            make_movie(title="No Trailer Movie", year=2016),
            make_movie(title="Has Trailer Movie", year=2016, trailer_url="https://www.youtube.com/watch?v=already"),
        ]

    def test_requires_api_key(self):
        import os
        from unittest.mock import patch

        from django.core.management import CommandError, call_command

        from catalog.management.commands import fill_trailers as module

        self._make_movies()
        with patch.dict(os.environ, {"TMDB_API_KEY": ""}):
            with self.assertRaises(CommandError):
                call_command("fill_trailers")

    def test_fills_missing_trailers_only(self):
        import os
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import fill_trailers as module
        from catalog.metadata import TmdbProvider
        from catalog.models import Movie

        self._make_movies()
        searched = []

        def fake_trailer(self, title, year=None):
            searched.append(title)
            return "https://www.youtube.com/watch?v=abc123"

        with patch.dict(os.environ, {"TMDB_API_KEY": ""}):
            with patch.object(
                TmdbProvider, "trailer", fake_trailer
            ):
                call_command("fill_trailers", api_key="testkey")

        self.assertEqual(searched, ["No Trailer Movie"])
        movie = Movie.objects.get(title="No Trailer Movie")
        self.assertEqual(movie.trailer_url, "https://www.youtube.com/watch?v=abc123")
        other = Movie.objects.get(title="Has Trailer Movie")
        self.assertEqual(other.trailer_url, "https://www.youtube.com/watch?v=already")

    def test_dry_run_saves_nothing(self):
        import os
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import fill_trailers as module
        from catalog.metadata import TmdbProvider
        from catalog.models import Movie

        self._make_movies()

        def fake_trailer(self, title, year=None):
            return "https://www.youtube.com/watch?v=abc123"

        with patch.dict(os.environ, {"TMDB_API_KEY": ""}):
            with patch.object(TmdbProvider, "trailer", fake_trailer):
                call_command("fill_trailers", api_key="testkey", dry_run=True)

        movie = Movie.objects.get(title="No Trailer Movie")
        self.assertEqual(movie.trailer_url, "")


class MovieEditViewTests(TestCase):
    def test_edit_page_shows_form_and_is_public(self):
        movie = make_movie()
        # default test client is NOT logged in
        response = self.client.get(reverse("catalog:edit", args=[movie.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Edit")

    def test_edit_saves_changes_and_redirects(self):
        movie = make_movie()
        response = self.client.post(
            reverse("catalog:edit", args=[movie.pk]),
            {
                "title": "Renamed Movie",
                "year": "1999",
                "rating": "PG",
                "runtime": "136",
                "director": "The Wachowskis",
                "synopsis": "A new synopsis.",
                "star_rating": "5",
                "location": "Shelf C",
            },
        )
        self.assertRedirects(response, reverse("catalog:detail", args=[movie.pk]))
        movie.refresh_from_db()
        self.assertEqual(movie.title, "Renamed Movie")
        self.assertEqual(movie.director, "The Wachowskis")
        self.assertEqual(movie.star_rating, 5)
        self.assertEqual(movie.location, "Shelf C")

    def test_detail_page_has_edit_button(self):
        movie = make_movie()
        response = self.client.get(reverse("catalog:detail", args=[movie.pk]))
        self.assertContains(response, reverse("catalog:edit", args=[movie.pk]))


class ImdbFullRatingTests(TestCase):
    def test_save_movie_stores_full_imdb_rating(self):
        from catalog.imports import save_movie

        save_movie(
            {
                "title": "Rated Movie",
                "year": 2016,
                "rating": "PG-13",
                "runtime": 116,
                "director": "D.",
                "synopsis": "S.",
                "genres": [],
                "languages": [],
                "poster_url": "",
                "imdb_rating": 7.3,
                "imdb_id": "tt2543164",
            },
            download=False,
        )
        movie = Movie.objects.get(title="Rated Movie")
        self.assertEqual(str(movie.imdb_rating), "7.3")
        self.assertEqual(movie.imdb_id, "tt2543164")

    def test_detail_shows_full_rating(self):
        movie = make_movie(title="Full Rating Film", imdb_rating=7.3)
        response = self.client.get(reverse("catalog:detail", args=[movie.pk]))
        self.assertContains(response, "7.3/10")


class CsvExportTests(TestCase):
    def _write_csv(self, path, content):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def test_export_csv_after_import(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return (
                b'{"Response":"True","Title":"Arrival","Year":"2016","Rated":"PG-13",'
                b'"Runtime":"116 min","Genre":"Drama","Language":"English",'
                b'"Director":"Denis Villeneuve","Plot":"A linguist.","Poster":"p.jpg",'
                b'"imdbRating":"7.9","imdbID":"tt2543164"}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            csv_in = self._write_csv(
                os.path.join(tmp, "in.csv"),
                "title,year\nLes Mis\u00e9rables,2019\n",
            )
            export_path = os.path.join(tmp, "out.csv")
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command(
                    "import_csv", csv_in, enrich=True, api_key="testkey",
                    export=export_path,
                )

            with open(export_path, encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))

        self.assertEqual(len(rows), 1)
        row = rows[0]
        # Typed title differs from the IMDb title, so it is kept as French.
        self.assertEqual(row["title_fr"], "Les Misérables")
        # The leading article "Les" is skipped: Misérables -> "Mis".
        self.assertEqual(row["title_fr3"], "Mis")
        self.assertEqual(row["title_en"], "Arrival")
        self.assertEqual(row["title_en3"], "Arr")
        self.assertEqual(row["year"], "2019")  # the CSV year wins over the fetched one
        self.assertEqual(row["imdb_url"], "https://www.imdb.com/title/tt2543164/")
        self.assertEqual(row["poster_url"], "p.jpg")

        movie = Movie.objects.get(title="Les Misérables")
        self.assertEqual(movie.title_en, "Arrival")
        self.assertEqual(str(movie.imdb_rating), "7.9")

    def test_export_uses_tmdb_french_title_when_available(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider, TmdbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return (
                b'{"Response":"True","Title":"Arrival","Year":"2016","Rated":"PG-13",'
                b'"Runtime":"116 min","Genre":"Drama","Language":"English",'
                b'"Director":"Denis Villeneuve","Plot":"A linguist.","Poster":"p.jpg",'
                b'"imdbRating":"7.9","imdbID":"tt2543164"}'
            )

        def tmdb_fetcher(url, timeout):
            if "/find/" in url:
                return b'{"movie_results":[{"id":329865}]}'
            if "/videos" in url:
                return b'{"results":[]}'
            if "language=en-US" in url:
                return b'{"title":"Arrival"}'
            return b'{"title":"Premier Contact"}'

        with tempfile.TemporaryDirectory() as tmp:
            csv_in = self._write_csv(
                os.path.join(tmp, "in.csv"),
                "movie_url\nhttps://www.imdb.com/title/tt2543164/\n",
            )
            export_path = os.path.join(tmp, "out.csv")
            with patch.object(
                module, "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ), patch.object(
                module, "TmdbProvider",
                lambda key: TmdbProvider(key, fetcher=tmdb_fetcher),
            ):
                call_command(
                    "import_csv", csv_in, api_key="testkey", tmdb_key="tmdbkey",
                    export=export_path,
                )

            with open(export_path, encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
        row = rows[0]
        self.assertEqual(row["title_fr"], "Premier Contact")
        self.assertEqual(row["title_fr3"], "Pre")
        self.assertEqual(row["title_en"], "Arrival")
        self.assertEqual(row["title_en3"], "Arr")

        movie = Movie.objects.get(title="Arrival")
        self.assertEqual(movie.title_fr, "Premier Contact")


class GenreSlugCollisionTests(TestCase):
    """Issue #4: TMDB returns French genre names ("Science-Fiction") whose
    slug collides with the English "Science Fiction" created by OMDb."""

    def _seed_english_genre(self):
        return Genre.objects.create(name="Science Fiction")  # slug: science-fiction

    def test_details_returns_english_genres(self):
        from catalog.metadata import TmdbProvider

        def tmdb_fetcher(url, timeout):
            if "language=en-US" in url:
                return (
                    b'{"title":"The Adjustment Bureau","genres":'
                    b'[{"name":"Science Fiction"},{"name":"Thriller"}]}'
                )
            return (
                b'{"title":"L\'Agence","release_date":"2011-02-14","runtime":106,'
                b'"overview":"Un film.","genres":[{"name":"Science-Fiction"},'
                b'{"name":"Thriller"}],"spoken_languages":[],"poster_path":"",'
                b'"credits":{"crew":[]}}'
            )

        provider = TmdbProvider("testkey", fetcher=tmdb_fetcher)
        found = provider.details("38050")
        self.assertEqual(found["genres"], ["Science Fiction", "Thriller"])

    def test_get_or_create_tag_reuses_same_slug(self):
        from catalog.imports import get_or_create_tag

        genre = self._seed_english_genre()
        result = get_or_create_tag(Genre, "Science-Fiction")
        self.assertEqual(result.pk, genre.pk)
        self.assertEqual(Genre.objects.count(), 1)

    def test_save_movie_with_colliding_genre_does_not_crash(self):
        from catalog.imports import save_movie

        self._seed_english_genre()
        save_movie(
            {
                "title": "L'Agence",
                "year": 2011,
                "rating": "PG-13",
                "runtime": 106,
                "director": "George Nolfi",
                "synopsis": "S.",
                "genres": ["Science-Fiction", "Thriller"],
                "languages": [],
                "poster_url": "",
            },
            download=False,
        )
        movie = Movie.objects.get(title="L'Agence")
        self.assertEqual(
            set(movie.genres.values_list("name", flat=True)),
            {"Science Fiction", "Thriller"},
        )
        self.assertEqual(Genre.objects.count(), 2)  # no duplicate created

    def test_unique_slug_adds_suffix_when_needed(self):
        from catalog.models import unique_slug

        self._seed_english_genre()
        other = Genre.objects.create(name="Sci Fi")  # slug sci-fi, no clash
        self.assertEqual(other.slug, "sci-fi")
        # A name that slugifies identically gets a suffixed slug, not a crash.
        clash = Genre(name="Science  Fiction!")  # slug would be science-fiction
        clash.slug = unique_slug(Genre, clash.name)
        clash.save()
        self.assertEqual(clash.slug, "science-fiction-2")


class CsvExportNoMatchTests(TestCase):
    def _write_csv(self, path, content):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def test_unmatched_title_is_assumed_french(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider

        def omdb_fetcher(url, timeout):
            return b'{"Response":"False","Error":"Movie not found!"}'

        with tempfile.TemporaryDirectory() as tmp:
            csv_in = self._write_csv(
                os.path.join(tmp, "in.csv"), "title,year\nLa Fin de la Pauvret\u00e9,2024\n"
            )
            export_path = os.path.join(tmp, "out.csv")
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command(
                    "import_csv", csv_in, enrich=True, api_key="testkey",
                    export=export_path,
                )

            with open(export_path, encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))

        row = rows[0]
        self.assertEqual(row["title_fr"], "La Fin de la Pauvreté")
        # The leading article "La" is skipped: Fin de la Pauvreté -> "Fin".
        self.assertEqual(row["title_fr3"], "Fin")
        self.assertEqual(row["year"], "2024")
        self.assertEqual(row["title_en"], "")


class MeaningfulPrefixTests(TestCase):
    """Export keys skip leading articles (the, a, le, la, les, un, une, des, l')."""

    def test_skips_french_articles(self):
        from catalog.management.commands.import_csv import meaningful_prefix

        self.assertEqual(meaningful_prefix("Les Misérables"), "Mis")
        self.assertEqual(meaningful_prefix("La Fin de la Pauvreté"), "Fin")
        self.assertEqual(meaningful_prefix("Le Fabuleux Destin d'Amélie"), "Fab")
        self.assertEqual(meaningful_prefix("Une vie meilleure"), "Vie")
        self.assertEqual(meaningful_prefix("Des hommes et des dieux"), "Hom")
        self.assertEqual(meaningful_prefix("Un héros très discret"), "Hér")

    def test_skips_english_articles(self):
        from catalog.management.commands.import_csv import meaningful_prefix

        self.assertEqual(meaningful_prefix("The Matrix"), "Mat")
        self.assertEqual(meaningful_prefix("A Beautiful Mind"), "Bea")
        self.assertEqual(meaningful_prefix("An American in Paris"), "Ame")

    def test_handles_french_elision(self):
        from catalog.management.commands.import_csv import meaningful_prefix

        self.assertEqual(meaningful_prefix("L'agence"), "Age")
        self.assertEqual(meaningful_prefix("L’Armée des ombres"), "Arm")

    def test_titles_without_article_unchanged(self):
        from catalog.management.commands.import_csv import meaningful_prefix

        self.assertEqual(meaningful_prefix("Arrival"), "Arr")
        self.assertEqual(meaningful_prefix(""), "")
        # "La" alone is a title, not a leading article.
        self.assertEqual(meaningful_prefix("La"), "La")
        # An article in the middle is kept.
        self.assertEqual(meaningful_prefix("La Boum"), "Bou")


class CoteEtagereTests(TestCase):
    def test_csv_import_stores_cote_etagere(self):
        import tempfile
        from django.core.management import call_command

        from catalog.models import Movie

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "in.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("title,year,cote_etagere\nArrival,2016,A12\n")
            call_command("import_csv", path)

        movie = Movie.objects.get(title="Arrival")
        self.assertEqual(movie.cote_etagere, "A12")

    def test_cote_etagere_validation(self):
        from django.core.exceptions import ValidationError

        from catalog.models import Movie

        movie = make_movie(cote_etagere="B45")
        movie.full_clean()  # 3 chars: OK

        movie = make_movie(title="Too Short", cote_etagere="B4")
        with self.assertRaises(ValidationError):
            movie.full_clean()

        movie = make_movie(title="Too Long", cote_etagere="BCDEFGH")
        with self.assertRaises(ValidationError):
            movie.full_clean()

        movie = make_movie(title="Blank OK", cote_etagere="")
        movie.full_clean()  # optional: blank is allowed

    def test_detail_page_shows_cote_etagere(self):
        movie = make_movie(cote_etagere="A12")
        response = self.client.get(reverse("catalog:detail", args=[movie.pk]))
        self.assertContains(response, "Cote étagère")
        self.assertContains(response, "A12")

    def test_edit_form_has_cote_etagere(self):
        movie = make_movie(cote_etagere="A12")
        response = self.client.get(reverse("catalog:edit", args=[movie.pk]))
        self.assertContains(response, "cote_etagere")


class SourceLinkTests(TestCase):
    def test_detail_shows_imdb_link(self):
        movie = make_movie(imdb_id="tt2543164")
        response = self.client.get(reverse("catalog:detail", args=[movie.pk]))
        self.assertContains(response, "https://www.imdb.com/title/tt2543164/")

    def test_detail_shows_tmdb_link_when_no_imdb_id(self):
        movie = make_movie(source_url="https://www.themoviedb.org/movie/38050")
        response = self.client.get(reverse("catalog:detail", args=[movie.pk]))
        self.assertContains(response, "TMDB")
        self.assertContains(response, "https://www.themoviedb.org/movie/38050")

    def test_imdb_source_url_not_duplicated(self):
        movie = make_movie(
            imdb_id="tt2543164",
            source_url="https://www.imdb.com/fr/title/tt2543164/",
        )
        response = self.client.get(reverse("catalog:detail", args=[movie.pk]))
        self.assertContains(response, "https://www.imdb.com/title/tt2543164/")
        self.assertNotContains(response, "https://www.imdb.com/fr/title/")

    def test_csv_movie_url_is_stored_as_source_url(self):
        import tempfile
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_csv as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        def omdb_fetcher(url, timeout):
            return (
                b'{"Response":"True","Title":"Arrival","Year":"2016",'
                b'"imdbID":"tt2543164"}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "in.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("movie_url\nhttps://www.imdb.com/fr/title/tt2543164/\n")
            with patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command("import_csv", path, api_key="testkey")

        movie = Movie.objects.get(title="Arrival")
        self.assertEqual(movie.source_url, "https://www.imdb.com/fr/title/tt2543164/")
