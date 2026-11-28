from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from accounts.models import Gender, User
from common.gender import GENDERED_TEXTS, gender_of, gendered

PASSWORD = "tidal-basalt-91"


def make_user(username: str = "ana", **extra) -> User:
    return User.objects.create_user(username, f"{username}@example.com", PASSWORD, **extra)


class GenderedTextTests(TestCase):
    def test_spanish_forms(self):
        with translation.override("es"):
            self.assertEqual(gendered("I'm ready", "m"), "Estoy listo")
            self.assertEqual(gendered("I'm ready", "f"), "Estoy lista")
            self.assertEqual(gendered("I'm ready", ""), "Todo listo")
            self.assertEqual(gendered("Welcome back, %(name)s!", "f") % {"name": "Ana"}, "¡Bienvenida de nuevo, Ana!")

    def test_english_and_chinese_ignore_gender(self):
        for lang in ("en", "zh-hans"):
            with translation.override(lang):
                for msgid in GENDERED_TEXTS:
                    self.assertEqual(gendered(msgid, "m"), gendered(msgid, ""), (lang, msgid))
                    self.assertEqual(gendered(msgid, "f"), gendered(msgid, ""), (lang, msgid))

    def test_every_spanish_text_has_three_forms(self):
        with translation.override("es"):
            for msgid in GENDERED_TEXTS:
                forms = [gendered(msgid, g) for g in ("", "m", "f")]
                self.assertTrue(all(f != msgid for f in forms), msgid)
                self.assertNotEqual(forms[1], forms[2], msgid)

    def test_gender_of(self):
        self.assertEqual(gender_of(make_user(gender=Gender.FEMININE)), "f")
        self.assertEqual(gender_of(make_user("bo")), "")
        self.assertEqual(gender_of(None), "")
        self.assertEqual(gender_of("x"), "")


class GenderProfileTests(TestCase):
    def test_signup_saves_gender_and_welcomes(self):
        response = self.client.post(
            reverse("accounts:signup"),
            {"username": "ana", "email": "ana@example.com", "display_name": "Ana", "preferred_language": "es",
             "gender": "f", "password1": PASSWORD, "password2": PASSWORD},
            HTTP_ACCEPT_LANGUAGE="es", follow=True,
        )
        self.assertEqual(User.objects.get(username="ana").gender, "f")
        self.assertContains(response, "¡Bienvenida a la isla, Ana!")
        self.assertContains(response, "¡Bienvenida de nuevo, Ana!")
        self.assertContains(response, 'data-gender="f"')

    def test_profile_changes_gender(self):
        user = make_user(preferred_language="es")
        self.client.force_login(user)
        self.client.post(reverse("accounts:profile"),
                         {"display_name": "Bo", "email": "ana@example.com", "preferred_language": "es", "gender": "m"})
        user.refresh_from_db()
        self.assertEqual(user.gender, "m")
        response = self.client.get(reverse("home"))
        self.assertContains(response, "¡Bienvenido de nuevo, Bo!")

    def test_neutral_by_default(self):
        self.client.force_login(make_user(preferred_language="es"))
        response = self.client.get(reverse("home"))
        self.assertContains(response, "¡Hola de nuevo, ana!")
        self.assertNotContains(response, "data-gender")

    def test_name_is_escaped(self):
        self.client.force_login(make_user(display_name="<b>x</b>"))
        response = self.client.get(reverse("home"))
        self.assertContains(response, "&lt;b&gt;x&lt;/b&gt;")
        self.assertNotContains(response, "Welcome back, <b>")

    def test_password_fields_get_the_toggle_script(self):
        response = self.client.get(reverse("accounts:login"), HTTP_ACCEPT_LANGUAGE="es")
        self.assertContains(response, "js/password-toggle.js")
        self.assertContains(response, 'data-show="Mostrar contraseña"')
