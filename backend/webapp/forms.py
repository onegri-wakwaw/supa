from django import forms
from django.contrib.auth.forms import AuthenticationForm


class SUPALoginForm(AuthenticationForm):
    """Email/password login with neutral errors and accessible widgets."""

    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={
            "autocomplete": "username", "class": "form-control", "autofocus": True
        }),
    )
    password = forms.CharField(
        label="Kata sandi",
        strip=False,
        widget=forms.PasswordInput(attrs={
            "autocomplete": "current-password", "class": "form-control"
        }),
    )
    error_messages = {
        "invalid_login": "Email atau kata sandi tidak sesuai.",
        "inactive": "Akun ini tidak aktif.",
    }


class TenantRegistrationForm(forms.Form):
    website = forms.CharField(required=False, widget=forms.HiddenInput())
    owner_name = forms.CharField(
        label="Nama pemilik",
        max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )
    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    business_name = forms.CharField(label="Nama usaha", max_length=180)
    business_type = forms.CharField(label="Jenis usaha", max_length=100)
    contact_phone = forms.CharField(
        label="Nomor telepon", max_length=40, required=False,
        widget=forms.TextInput(attrs={"autocomplete": "tel"}),
    )
    password = forms.CharField(
        label="Kata sandi",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password_confirm = forms.CharField(
        label="Ulangi kata sandi",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("password") != cleaned.get("password_confirm"):
            self.add_error("password_confirm", "Konfirmasi kata sandi tidak sama.")
        return cleaned
