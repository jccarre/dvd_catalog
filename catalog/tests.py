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
        make_movie(title="Five Stars Film", personal_rating=5)
        make_movie(title="Two Stars Film", personal_rating=2)

        response = self.client.get(reverse("catalog:list"), {"min_stars": "4"})
        self.assertContains(response, "Five Stars Film")
        self.assertNotContains(response, "Two Stars Film")

    def test_stars_shown_on_list_and_detail(self):
        movie = make_movie(title="Rated Film", year=2001, personal_rating=4)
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

        field = Movie._meta.get_field("personal_rating")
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


class ImportShelfTests(TestCase):
    def test_shelf_candidates_from_text_filters_noise(self):
        from catalog.management.commands.import_shelf import shelf_candidates_from_text

        text = "\n".join(
            [
                "THE PLACE BEYOND THE PINES",
                "DVD",
                "541 DVD",
                "10005215",
                "MADMAX FURY ROAD",
                " arte ",
            ]
        )
        candidates = shelf_candidates_from_text(text)
        self.assertIn("THE PLACE BEYOND THE PINES", candidates)
        self.assertIn("MADMAX FURY ROAD", candidates)
        self.assertNotIn("DVD", candidates)

    def test_import_multiple_movies_from_one_photo(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_shelf as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        from urllib.parse import parse_qs, urlparse

        def omdb_fetcher(url, timeout):
            query = parse_qs(urlparse(url).query)["t"][0]
            return (
                b'{"Response":"True","Title":"' + query.encode() + b'","Year":"2001",'
                b'"Rated":"PG","Runtime":"100 min","Genre":"Drama","Language":"French",'
                b'"Director":"Someone","Plot":"A plot.","Poster":""}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "shelf1.jpg").touch()

            with patch.object(
                module,
                "shelf_candidates",
                lambda p, limit=25: ["Shelf Movie A", "Shelf Movie B"],
            ), patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command("import_shelf", tmp, api_key="testkey", yes=True, no_poster=True)

        self.assertEqual(Movie.objects.filter(title__startswith="Shelf Movie").count(), 2)


TITLE_DB_ROWS = [
    ("tt0114369", "Se7en", "SE7EN", 1995, "movie", "imdb"),
    ("tt0133093", "The Matrix", "THE MATRIX", 1999, "movie", "imdb"),
    ("tt1392214", "Mad Max: Fury Road", "MAD MAX FURY ROAD", 2015, "movie", "imdb"),
    ("tt0211915", "Am\u00e9lie", "AMELIE", 2001, "movie", "imdb"),
    ("tt1817273", "The Place Beyond the Pines", "THE PLACE BEYOND THE PINES", 2012, "movie", "imdb"),
    ("tt0114746", "Hercules", "HERCULES", 1997, "movie", "imdb"),
    ("tt1267297", "Hercules", "HERCULES", 2014, "movie", "imdb"),
    ("tt9999999", "Pines Episode", "PINES EPISODE", 2015, "tvEpisode", "imdb"),
]


def make_title_db(path):
    import sqlite3

    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE titles ("
        "tconst TEXT PRIMARY KEY, title TEXT NOT NULL, "
        "normalized_title TEXT NOT NULL, year INTEGER, "
        "title_type TEXT NOT NULL, source TEXT NOT NULL)"
    )
    conn.execute("CREATE INDEX idx_titles_normalized ON titles(normalized_title)")
    conn.execute("CREATE INDEX idx_titles_year ON titles(year)")
    conn.executemany("INSERT INTO titles VALUES (?, ?, ?, ?, ?, ?)", TITLE_DB_ROWS)
    conn.commit()
    conn.close()
    return path


class TitleStoreTests(TestCase):
    def setUp(self):
        import tempfile

        from catalog.titlestore import TitleStore

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = make_title_db(os.path.join(self.tmp.name, "titles.sqlite"))
        self.store = TitleStore(self.path)

    def test_missing_file_raises(self):
        from catalog.titlestore import TitleStore

        with self.assertRaises(FileNotFoundError):
            TitleStore("/nonexistent/titles.sqlite")

    def test_exact_lookup(self):
        matches = self.store.lookup("THE PLACE BEYOND THE PINES")
        self.assertEqual(matches[0]["title"], "The Place Beyond the Pines")
        self.assertEqual(matches[0]["year"], 2012)
        self.assertGreaterEqual(matches[0]["score"], 0.99)

    def test_lookup_is_case_and_accent_insensitive(self):
        matches = self.store.lookup("am\u00e9lie")
        self.assertEqual(matches[0]["title"], "Am\u00e9lie")

    def test_fuzzy_lookup_survives_missing_space(self):
        matches = self.store.lookup("MADMAX FURY ROAD")
        self.assertEqual(matches[0]["title"], "Mad Max: Fury Road")
        self.assertGreaterEqual(matches[0]["score"], 0.99)

    def test_fuzzy_lookup_survives_extra_word(self):
        matches = self.store.lookup("MATRIX THE")
        self.assertEqual(matches[0]["title"], "The Matrix")

    def test_year_breaks_ties(self):
        matches = self.store.lookup("Hercules", year=2014)
        self.assertEqual(matches[0]["year"], 2014)

    def test_tv_episodes_are_skipped(self):
        self.assertEqual(self.store.lookup("PINES EPISODE"), [])

    def test_junk_returns_nothing(self):
        self.assertEqual(
            self.store.lookup("fe SHPO RUDWUD OUI 1U0S SND NGN UONTI91040"), []
        )

    def test_short_junk_returns_nothing(self):
        self.assertEqual(self.store.lookup("Caw"), [])


class ExpandCandidatesTests(TestCase):
    class FakeStore:
        def lookup(self, text):
            if "MADMAX" in text.upper():
                return [
                    {
                        "tconst": "tt1392214",
                        "title": "Mad Max: Fury Road",
                        "year": 2015,
                        "score": 0.97,
                    }
                ]
            return []

    def test_none_store_returns_raw_candidates(self):
        from catalog.imports import expand_candidates

        self.assertEqual(
            expand_candidates(["Raw Candidate"], None), ["Raw Candidate"]
        )

    def test_strong_match_replaces_candidate(self):
        from catalog.imports import expand_candidates

        expanded = expand_candidates(
            ["MADMAX FURY ROAD"], self.FakeStore(), per_candidate=1
        )
        self.assertEqual(expanded, ["Mad Max: Fury Road"])

    def test_unmatched_candidate_is_kept(self):
        from catalog.imports import expand_candidates

        expanded = expand_candidates(
            ["MADMAX FURY ROAD", "Totally Unknown Film"], self.FakeStore()
        )
        self.assertIn("Mad Max: Fury Road", expanded)
        self.assertIn("Totally Unknown Film", expanded)

    def test_store_error_falls_back_to_raw(self):
        from catalog.imports import expand_candidates

        class BrokenStore:
            def lookup(self, text):
                raise RuntimeError("boom")

        expanded = expand_candidates(["Raw Candidate"], BrokenStore())
        self.assertEqual(expanded, ["Raw Candidate"])


class ShelfWithTitleStoreTests(TestCase):
    def test_shelf_queries_go_through_local_title_db(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from django.core.management import call_command

        from catalog.management.commands import import_shelf as module
        from catalog.metadata import OmdbProvider
        from catalog.models import Movie

        queried = []

        def omdb_fetcher(url, timeout):
            from urllib.parse import parse_qs, urlparse

            query = parse_qs(urlparse(url).query)["t"][0]
            queried.append(query)
            return (
                b'{"Response":"True","Title":"' + query.encode() + b'","Year":"2015",'
                b'"Rated":"R","Runtime":"120 min","Genre":"Action","Language":"English",'
                b'"Director":"Someone","Plot":"A plot.","Poster":""}'
            )

        with tempfile.TemporaryDirectory() as tmp:
            db_path = make_title_db(os.path.join(tmp, "titles.sqlite"))
            (Path(tmp) / "shelf1.jpg").touch()

            with patch.object(
                module,
                "shelf_candidates",
                lambda p, limit=25: ["MADMAX FURY ROAD", "ZZZ QQQ MTV"],
            ), patch.object(
                module,
                "OmdbProvider",
                lambda key: OmdbProvider(key, fetcher=omdb_fetcher),
            ):
                call_command(
                    "import_shelf",
                    tmp,
                    api_key="testkey",
                    yes=True,
                    no_poster=True,
                    title_db=db_path,
                )

        self.assertIn("Mad Max: Fury Road", queried)
        self.assertTrue(Movie.objects.filter(title="Mad Max: Fury Road").exists())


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
