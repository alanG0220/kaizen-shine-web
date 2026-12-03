"""Inicio de sesión del panel /admin/ con segundo factor (el mismo de la app)."""
from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm

from . import totp


class LoginAdminConSegundoFactor(AdminAuthenticationForm):
    codigo = forms.CharField(label="Código de verificación", required=False, max_length=12,
                             widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
                             help_text="El de 6 dígitos de su app de autenticación, o un código de respaldo.")

    def clean(self):
        datos = super().clean()
        usuario = self.get_user()
        if usuario is None:
            return datos
        if totp.activo(usuario):
            try:
                totp.verificar(usuario, self.cleaned_data.get("codigo"))
            except totp.ErrorSegundoFactor as e:
                raise forms.ValidationError(str(e), code="segundo_factor")
        elif totp.exigido(usuario):
            raise forms.ValidationError(
                "Active primero el segundo factor en la app (app.kaizengbsas.com → Seguridad) y vuelva a entrar aquí.",
                code="segundo_factor_inactivo")
        return datos
