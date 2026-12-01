import os
import re
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create an RS256 signing key pair without printing private key material."

    def add_arguments(self, parser):
        parser.add_argument("--kid", required=True)
        parser.add_argument("--private-output", required=True)
        parser.add_argument("--public-directory", required=True)

    def handle(self, *args, **options):
        kid = options["kid"]
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", kid):
            raise CommandError("kid may contain only letters, digits, dot, underscore and hyphen.")

        private_path = Path(options["private_output"])
        public_dir = Path(options["public_directory"])
        public_path = public_dir / f"{kid}.pem"
        if private_path.exists() or public_path.exists():
            raise CommandError("Refusing to overwrite an existing signing key file.")

        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        private_bytes = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        public_bytes = key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        private_path.parent.mkdir(parents=True, exist_ok=True)
        public_dir.mkdir(parents=True, exist_ok=True)
        private_created = False
        public_created = False
        try:
            with private_path.open("xb") as private_file:
                private_created = True
                private_file.write(private_bytes)
            with public_path.open("xb") as public_file:
                public_created = True
                public_file.write(public_bytes)
            if os.name != "nt":
                private_path.chmod(0o600)
        except OSError as exc:
            if private_created:
                private_path.unlink(missing_ok=True)
            if public_created:
                public_path.unlink(missing_ok=True)
            raise CommandError(f"Could not safely write key files: {exc}") from exc

        self.stdout.write(f"Created private key at {private_path}")
        self.stdout.write(f"Created public key at {public_path}")
        self.stdout.write(
            "Configure IAM_JWT_ACTIVE_KID with this key id; keep the private key protected."
        )
