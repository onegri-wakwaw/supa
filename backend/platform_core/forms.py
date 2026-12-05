from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from .models import User

class SUPAUserCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("email",)

class SUPAUserChangeForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User
        fields = "__all__"
