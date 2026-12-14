from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0003_award_movie_personal_rating_movie_awards"),
    ]

    operations = [
        migrations.RenameField(
            model_name="movie",
            old_name="personal_rating",
            new_name="star_rating",
        ),
    ]
