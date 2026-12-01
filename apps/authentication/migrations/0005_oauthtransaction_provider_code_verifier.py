from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("authentication", "0004_oauthproviderconfig_oauthloginticket_and_more")]

    operations = [
        migrations.AddField(
            model_name="oauthtransaction",
            name="provider_code_verifier",
            field=models.CharField(default="", max_length=128),
            preserve_default=False,
        ),
    ]
