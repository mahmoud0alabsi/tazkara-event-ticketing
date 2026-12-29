from django.contrib.auth.models import UserManager as DjangoUserManager


class UserManager(DjangoUserManager):
    """Manager for users identified by a case-insensitive email address."""

    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email):
        return (email or "").strip().lower()

    def get_by_natural_key(self, email):
        return self.get(email=self.normalize_email(email))

    async def aget_by_natural_key(self, email):
        return await self.aget(email=self.normalize_email(email))

    def _build_user(self, email, password, extra):
        email = self.normalize_email(email)
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=email, **extra)
        user.set_password(password)
        return user

    def _create_user(self, email, password, extra):
        user = self._build_user(email, password, extra)
        user.save(using=self._db)
        return user

    async def _acreate_user(self, email, password, extra):
        user = self._build_user(email, password, extra)
        await user.asave(using=self._db)
        return user

    @staticmethod
    def _superuser_fields(extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if extra["is_staff"] is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra["is_superuser"] is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return extra

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, extra)

    async def acreate_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return await self._acreate_user(email, password, extra)

    def create_superuser(self, email, password=None, **extra):
        return self._create_user(email, password, self._superuser_fields(extra))

    async def acreate_superuser(self, email, password=None, **extra):
        return await self._acreate_user(email, password, self._superuser_fields(extra))
