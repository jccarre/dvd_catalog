from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from catalog.models import Award, Genre, Language, Movie

MOVIES = [
    {
        "title": "The Matrix",
        "year": 1999,
        "rating": Movie.Rating.R,
        "runtime": 136,
        "director": "Lana Wachowski, Lilly Wachowski",
        "genres": ["Science Fiction", "Action"],
        "languages": ["English"],
        "subtitles": ["French", "Spanish"],
        "synopsis": "A computer hacker learns from mysterious rebels about the true nature of his reality and his role in the war against its controllers.",
        "awards": ["Oscar"],
        "personal_rating": 5,
        "location": "Shelf A - box 1",
        "barcode": "5051889530965",
    },
    {
        "title": "Inception",
        "year": 2010,
        "rating": Movie.Rating.PG13,
        "runtime": 148,
        "director": "Christopher Nolan",
        "genres": ["Science Fiction", "Thriller", "Action"],
        "languages": ["English"],
        "subtitles": ["French"],
        "synopsis": "A thief who steals corporate secrets through the use of dream-sharing technology is given the inverse task of planting an idea into the mind of a C.E.O.",
        "awards": ["Oscar"],
        "personal_rating": 4,
        "location": "Shelf A - box 1",
        "barcode": "7321950138398",
    },
    {
        "title": "Le Fabuleux Destin d'Amélie Poulain",
        "original_title": "Le Fabuleux Destin d'Amélie Poulain",
        "year": 2001,
        "rating": Movie.Rating.R,
        "runtime": 122,
        "director": "Jean-Pierre Jeunet",
        "genres": ["Comedy", "Romance"],
        "languages": ["French"],
        "subtitles": ["English", "Spanish"],
        "synopsis": "Amélie is an innocent and naive girl in Paris with her own sense of justice, who decides to help those around her and along the way, discovers love.",
        "location": "Shelf B - box 2",
        "barcode": "3606316274217",
    },
    {
        "title": "Spirited Away",
        "original_title": "千と千尋の神隠し",
        "year": 2001,
        "rating": Movie.Rating.PG,
        "runtime": 125,
        "director": "Hayao Miyazaki",
        "genres": ["Animation", "Fantasy", "Family"],
        "languages": ["Japanese", "French"],
        "subtitles": ["English", "French"],
        "synopsis": "During her family's move to the suburbs, a sullen 10-year-old girl wanders into a world ruled by gods, witches, and spirits, where humans are changed into beasts.",
        "awards": ["Palme d'Or", "César", "Oscar"],
        "personal_rating": 5,
        "location": "Shelf C - box 1",
        "barcode": "3545481001213",
    },
    {
        "title": "Parasite",
        "original_title": "기생충",
        "year": 2019,
        "rating": Movie.Rating.R,
        "runtime": 132,
        "director": "Bong Joon-ho",
        "genres": ["Thriller", "Drama", "Comedy"],
        "languages": ["Korean"],
        "subtitles": ["English", "French"],
        "synopsis": "Greed and class discrimination threaten the newly formed symbiotic relationship between the wealthy Park family and the destitute Kim clan.",
        "awards": ["Palme d'Or", "César", "Oscar", "BAFTA"],
        "personal_rating": 4,
        "location": "Shelf C - box 2",
        "barcode": "3700789257835",
    },
    {
        "title": "Back to the Future",
        "year": 1985,
        "rating": Movie.Rating.PG,
        "runtime": 116,
        "director": "Robert Zemeckis",
        "genres": ["Science Fiction", "Comedy", "Family"],
        "languages": ["English"],
        "subtitles": ["French", "Spanish"],
        "synopsis": "Marty McFly, a 17-year-old high school student, is accidentally sent 30 years into the past in a time-traveling DeLorean invented by his close friend Doc Brown.",
        "location": "Shelf A - box 2",
        "barcode": "7321950118858",
    },
    {
        "title": "The Grand Budapest Hotel",
        "year": 2014,
        "rating": Movie.Rating.R,
        "runtime": 99,
        "director": "Wes Anderson",
        "genres": ["Comedy", "Drama", "Adventure"],
        "languages": ["English"],
        "subtitles": ["French"],
        "synopsis": "The adventures of Gustave H, a legendary concierge at a famous European hotel, and Zero Moustafa, the lobby boy who becomes his most trusted friend.",
        "location": "Shelf B - box 1",
        "barcode": "5051889574839",
    },
    {
        "title": "Mad Max: Fury Road",
        "year": 2015,
        "rating": Movie.Rating.R,
        "runtime": 120,
        "director": "George Miller",
        "genres": ["Action", "Science Fiction", "Adventure"],
        "languages": ["English"],
        "subtitles": ["French", "Spanish"],
        "synopsis": "In a post-apocalyptic wasteland, a woman rebels against a tyrannical ruler in search for her homeland with the aid of a group of female prisoners, a psychotic worshiper, and a drifter named Max.",
        "location": "Shelf A - box 2",
        "barcode": "7321950148458",
    },
    {
        "title": "La Haine",
        "year": 1995,
        "rating": Movie.Rating.NC17,
        "runtime": 98,
        "director": "Mathieu Kassovitz",
        "genres": ["Drama", "Crime"],
        "languages": ["French"],
        "subtitles": ["English"],
        "synopsis": "After a chaotic night of rioting in a marginal suburb of Paris, three young friends, Vinz, Hubert and Saïd, wander the streets in the aftermath.",
        "location": "Shelf B - box 2",
        "barcode": "3384442048945",
    },
    {
        "title": "The Lord of the Rings: The Fellowship of the Ring",
        "year": 2001,
        "rating": Movie.Rating.PG13,
        "runtime": 178,
        "director": "Peter Jackson",
        "genres": ["Fantasy", "Adventure", "Drama"],
        "languages": ["English"],
        "subtitles": ["French", "Spanish"],
        "synopsis": "A young hobbit, Frodo, who has found the One Ring that belongs to the Dark Lord Sauron, begins his journey with eight companions to Mount Doom, the only place where it can be destroyed.",
        "location": "Shelf D - box 1",
        "barcode": "7321950116427",
    },
]


class Command(BaseCommand):
    help = "Load a small demo selection of movies for testing the site"

    def add_arguments(self, parser):
        parser.add_argument(
            "--admin-pass",
            default="changeme123",
            help="Password for the auto-created 'admin' superuser (default: changeme123)",
        )

    def handle(self, *args, **options):
        created_movies = 0
        for data in MOVIES:
            genres = [Genre.objects.get_or_create(name=g)[0] for g in data.pop("genres")]
            languages = [
                Language.objects.get_or_create(name=lang)[0]
                for lang in data.pop("languages")
            ]
            subtitles = [
                Language.objects.get_or_create(name=lang)[0]
                for lang in data.pop("subtitles")
            ]
            awards = [
                Award.objects.get_or_create(name=a)[0] for a in data.pop("awards", [])
            ]

            movie, created = Movie.objects.get_or_create(
                title=data["title"],
                year=data.get("year"),
                defaults=data,
            )
            if created:
                movie.genres.set(genres)
                movie.languages.set(languages)
                movie.subtitles.set(subtitles)
                movie.awards.set(awards)
                created_movies += 1

        User = get_user_model()
        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser("admin", "admin@example.com", options["admin_pass"])
            self.stdout.write(
                self.style.WARNING(
                    "Created superuser 'admin' with the password you provided. Change it in production."
                )
            )

        self.stdout.write(
            self.style.SUCCESS(f"Done: {created_movies} new movies, {Movie.objects.count()} total.")
        )
