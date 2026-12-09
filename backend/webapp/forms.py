from django import forms
from django.contrib.auth.forms import AuthenticationForm


class SUPALoginForm(AuthenticationForm):
    """Email/password login with neutral error messages and accessible widgets."""

    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(
            attrs={"autocomplete": "username", "class": "input", "autofocus": True}
        ),
    )
    password = forms.CharField(
        label="Kata sandi",
        strip=False,
        widget=forms.PasswordInput(
            attrs={"autocomplete": "current-password", "class": "input"}
        ),
    )
    error_messages = {
        "invalid_login": "Email atau kata sandi tidak sesuai.",
        "inactive": "Akun ini tidak aktif.",
    }