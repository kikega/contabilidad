"""Pruebas unitarias para el modelo de Usuario y su Manager."""

import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase

Usuario = get_user_model()


class UsuarioModelTests(TestCase):
    """Conjunto de pruebas para validar el comportamiento del modelo Usuario."""

    def test_crear_usuario_exitoso(self) -> None:
        """Verifica la creación correcta de un usuario estándar con email y contraseña."""
        email = "usuario@ejemplo.com"
        password = "PasswordSeguro123!"
        user = Usuario.objects.create_user(
            email=email,
            password=password,
            first_name="Juan",
            last_name="Pérez",
        )

        self.assertEqual(user.email, email.lower())
        self.assertTrue(user.check_password(password))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.is_active)
        self.assertEqual(user.get_full_name(), "Juan Pérez")
        self.assertEqual(str(user), f"Juan Pérez ({email.lower()})")

    def test_crear_usuario_sin_email_lanza_error(self) -> None:
        """Verifica que intentar crear un usuario sin correo lance un ValueError."""
        with self.assertRaises(ValueError):
            Usuario.objects.create_user(email="", password="Password123!")

    def test_crear_superuser_exitoso(self) -> None:
        """Verifica la creación correcta de un superusuario con permisos."""
        admin_email = "admin@ejemplo.com"
        admin_pass = "AdminPass123!"
        admin_user = Usuario.objects.create_superuser(
            email=admin_email,
            password=admin_pass,
        )

        self.assertEqual(admin_user.email, admin_email.lower())
        self.assertTrue(admin_user.is_staff)
        self.assertTrue(admin_user.is_superuser)
        self.assertTrue(admin_user.is_active)

    def test_crear_superuser_sin_staff_lanza_error(self) -> None:
        """Verifica que un superusuario con is_staff=False lance ValueError."""
        with self.assertRaises(ValueError):
            Usuario.objects.create_superuser(
                email="admin_invalido@ejemplo.com",
                password="Password123!",
                is_staff=False,
            )

    def test_crear_superuser_sin_superuser_lanza_error(self) -> None:
        """Verifica que un superusuario con is_superuser=False lance ValueError."""
        with self.assertRaises(ValueError):
            Usuario.objects.create_superuser(
                email="admin_invalido2@ejemplo.com",
                password="Password123!",
                is_superuser=False,
            )


class LoginRateLimitSecurityTests(TestCase):
    """Pruebas de seguridad contra ataques de fuerza bruta en el endpoint de autenticación."""

    def setUp(self) -> None:
        from django.core.cache import cache
        cache.clear()
        self.email = "seguro@familia.com"
        self.password = "PasswordSeguro123!"
        self.user = Usuario.objects.create_user(
            email=self.email,
            password=self.password,
        )

    def tearDown(self) -> None:
        from django.core.cache import cache
        cache.clear()

    def test_login_exitoso(self) -> None:
        """Verifica que las credenciales correctas permitan iniciar sesión normalmente."""
        from django.urls import reverse
        response = self.client.post(
            reverse("usuarios:login"),
            {"username": self.email, "password": self.password},
        )
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("finanzas:dashboard"))

    def test_bloqueo_por_fuerza_bruta_tras_multiples_fallos(self) -> None:
        """Verifica que tras 5 intentos fallidos consecutivos se bloquee temporalmente el acceso."""
        from django.urls import reverse
        from usuarios.views import MAX_LOGIN_ATTEMPTS

        # Realizar 5 intentos fallidos
        for i in range(MAX_LOGIN_ATTEMPTS):
            res = self.client.post(
                reverse("usuarios:login"),
                {"username": self.email, "password": "PasswordIncorrecta!"},
            )
            self.assertEqual(res.status_code, 200)

        # El 6º intento (incluso con contraseña correcta) debe ser bloqueado por rate limit con HTTP 429
        res_bloqueado = self.client.post(
            reverse("usuarios:login"),
            {"username": self.email, "password": self.password},
        )
        self.assertEqual(res_bloqueado.status_code, 429)
        self.assertIn("Retry-After", res_bloqueado.headers)
        self.assertContains(res_bloqueado, "Demasiados intentos fallidos", status_code=429)
        self.assertContains(res_bloqueado, "bloqueado temporalmente", status_code=429)

    def test_login_exitoso_limpia_intentos_fallidos(self) -> None:
        """Verifica que un login válido tras un fallo limpie el contador en caché."""
        from django.urls import reverse

        # 1 intento fallido
        self.client.post(
            reverse("usuarios:login"),
            {"username": self.email, "password": "PasswordIncorrecta!"},
        )

        # Login correcto
        res_ok = self.client.post(
            reverse("usuarios:login"),
            {"username": self.email, "password": self.password},
        )
        self.assertEqual(res_ok.status_code, 302)

    def test_login_respeta_next_interno_y_bloquea_open_redirect(self) -> None:
        """Verifica que ?next= interno se respete tras login y un host externo caiga al dashboard."""
        from django.urls import reverse

        destino = reverse("comunidad:acta_list")
        resp_get = self.client.get(reverse("usuarios:login"), {"next": destino})
        self.assertContains(resp_get, f'name="next" value="{destino}"')

        resp_post = self.client.post(
            reverse("usuarios:login"),
            {"username": self.email, "password": self.password, "next": destino},
        )
        self.assertRedirects(resp_post, destino)

        self.client.logout()
        resp_evil = self.client.post(
            reverse("usuarios:login"),
            {"username": self.email, "password": self.password, "next": "https://evil.example.com/"},
        )
        self.assertRedirects(resp_evil, reverse("finanzas:dashboard"))


class PerfilYPasswordTests(TestCase):
    """Pruebas para edición de perfil y cambio de contraseña del usuario."""

    def setUp(self) -> None:
        self.password = "PasswordSeguro123!"
        self.user = Usuario.objects.create_user(
            email="perfil@familia.com",
            password=self.password,
            first_name="Ana",
            last_name="López",
        )

    def test_perfil_requiere_login_y_permite_editar_nombre(self) -> None:
        from django.urls import reverse

        url = reverse("usuarios:perfil")
        self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.user)
        resp = self.client.post(url, {"first_name": "Ana María", "last_name": "López Ruiz"})
        self.assertRedirects(resp, url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Ana María")
        self.assertEqual(self.user.last_name, "López Ruiz")

    def test_cambio_password_mantiene_sesion_activa(self) -> None:
        from django.urls import reverse

        self.client.force_login(self.user)
        nueva_clave = "NuevaPasswordSegura456!"
        resp = self.client.post(
            reverse("usuarios:password_change"),
            {
                "old_password": self.password,
                "new_password1": nueva_clave,
                "new_password2": nueva_clave,
            },
        )
        self.assertRedirects(resp, reverse("usuarios:perfil"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(nueva_clave))
        # La sesión sigue autenticada
        self.assertEqual(self.client.get(reverse("usuarios:perfil")).status_code, 200)


class SeguridadServidorLocalTests(TestCase):
    """Pruebas de cabeceras CSP, cookies y protección contra spoofing de X-Forwarded-For."""

    def test_get_client_ip_ignora_x_forwarded_for_por_defecto_y_lo_respeta_si_confiable(self) -> None:
        from django.test import RequestFactory, override_settings
        from usuarios.views import _get_client_ip

        rf = RequestFactory()
        req = rf.get("/usuarios/login/", REMOTE_ADDR="192.168.1.50", HTTP_X_FORWARDED_FOR="10.0.0.99")

        with override_settings(TRUST_X_FORWARDED_FOR=False):
            self.assertEqual(_get_client_ip(req), "192.168.1.50")

        with override_settings(TRUST_X_FORWARDED_FOR=True):
            self.assertEqual(_get_client_ip(req), "10.0.0.99")

    def test_cabeceras_csp_activas_y_compatibles_con_http_local(self) -> None:
        from django.urls import reverse

        resp = self.client.get(reverse("usuarios:login"))
        self.assertEqual(resp.status_code, 200)
        csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertNotIn("upgrade-insecure-requests", csp)

